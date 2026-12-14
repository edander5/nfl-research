"""Synthetic prepare/export tests; no PostgreSQL provisioning or accepted-data writes."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy.dialects.postgresql import dialect

from offline.player_candidates import prepare, digest, load_identities, main
from offline.player_identities import snapshot, read_snapshot, export
from test_offline_player_stats import Files, player, game, GSIS, GAME


def identity(games=None,aliases=None):
    team,opponent,game_id=map(str,(uuid4(),uuid4(),uuid4()))
    default_games=[dict(id=game_id,provider='nflverse',source_game_id=GAME,season=2026,season_type='REG',week=1,
        home_team_id=opponent,away_team_id=team,scheduled_kickoff_utc='2026-09-01T17:00:00+00:00',
        status='UNKNOWN',source_artifact_id=str(uuid4()),source_record_sha256='a'*64,external_ids={'espn':'123'})]
    return snapshot([dict(id=team,code='ARI',name='Arizona'),dict(id=opponent,code='BUF',name='Buffalo')],
        aliases or [dict(provider='nflverse',source_team_code='ARI',team_id=team),dict(provider='nflverse',source_team_code='BUF',team_id=opponent)],games or default_games,[2026])


class Setup:
    def __init__(self,root,rows=None,identities=None):
        self.f=Files(root);self.f.run(stats=rows or [player(targets='1')],snaps=False)
        self.stats,self.schedule,self.players,_=self.f.paths
        self.manifest=root/'manifest.json';self.ids=root/'identities.json'
        self.raw=identities or identity();self.ids.write_text(json.dumps(self.raw));self.save_manifest()

    def save_manifest(self):self.manifest.write_text(json.dumps(self.f.manifest))

    def run(self,**kwargs):
        return prepare([self.stats],self.schedule,self.manifest,self.ids,digest(self.ids.read_bytes()),players_path=self.players,**kwargs)[0]


def test_exact_game_provisional_player_and_determinism(tmp_path):
    s=Setup(tmp_path);first=s.run();second=s.run()
    assert first==second and first['candidate_id']==second['candidate_id']
    assert first['counts']['ready_recorded_statistics']==1 and not first['quarantined_records']
    row=first['recorded_statistics_candidates'][0]
    assert row['game_id']==s.raw['games'][0]['id'] and row['player_key']=='nflverse:gsis:'+GSIS
    assert row['canonical_player_id'] is None and row['game_status']=='UNKNOWN'
    assert row['statistics']['receiving_yards']==0 and not row['historical_pregame_snapshot_verified']
    assert first['proposed_changes'][0]['action']=='provisional_insert_accepted_baseline_unknown'
    assert first['not_approved'] and first['not_imported']


def test_missing_and_ambiguous_canonical_games_quarantined(tmp_path):
    s=Setup(tmp_path)
    s.raw['games']=[];s.raw['snapshot_sha256']=digest_payload(s.raw);s.ids.write_text(json.dumps(s.raw))
    result=s.run();assert result['counts']['ready_recorded_statistics']==0
    assert 'missing_canonical_game' in result['quarantined_records'][0]['reasons']
    raw=identity();raw['games'].append(dict(raw['games'][0]));raw['snapshot_sha256']=digest_payload(raw)
    s.ids.write_text(json.dumps(raw));result=s.run()
    assert 'ambiguous_canonical_game' in result['quarantined_records'][0]['reasons']


def digest_payload(value):
    from offline.player_identities import fingerprint
    return fingerprint({k:v for k,v in value.items() if k!='snapshot_sha256'})


def test_canonical_alias_normalization(tmp_path):
    raw=identity();team=raw['games'][0]['away_team_id']
    raw['aliases'].append(dict(provider='nflverse',source_team_code='AZ',team_id=team));raw['snapshot_sha256']=digest_payload(raw)
    s=Setup(tmp_path,rows=[{**player(targets='1'),'team':'AZ'}],identities=raw)
    # Raw schedule remains canonical ARI; normalization uses the reviewed provider alias.
    result=s.run()
    assert result['counts']['ready_recorded_statistics']==1
    assert result['recorded_statistics_candidates'][0]['team_id']==team


def test_unknown_player_collision_and_unidentified_rows(tmp_path):
    s=Setup(tmp_path,rows=[player(player_id=''),player(player_id='00-0039999'),player(),player()])
    result=s.run()
    assert result['counts']['ready_recorded_statistics']==0
    assert len(result['quarantined_records'])==4
    assert result['validation']['counts']['unidentified_records']==1
    assert result['validation']['counts']['duplicate_or_ambiguous_records']==2
    assert result['status']=='blocked'


def test_registry_collision_blocks_and_quarantines(tmp_path):
    s=Setup(tmp_path)
    s.f.csv('players.csv',[{'gsis_id':GSIS,'pfr_id':'Test00'},{'gsis_id':GSIS,'pfr_id':'Test00'}],'players');s.save_manifest()
    result=s.run()
    assert result['status']=='blocked' and len(result['quarantined_records'])==1


def test_trade_team_changes_do_not_create_different_player_keys(tmp_path):
    raw=identity();first=raw['games'][0];second={**first,'id':str(uuid4()),'source_game_id':'2026_02_BUF_ARI','week':2,
        'home_team_id':first['away_team_id'],'away_team_id':first['home_team_id']}
    raw['games'].append(second);raw['snapshot_sha256']=digest_payload(raw)
    s=Setup(tmp_path,rows=[player(targets='1'),{**player(targets='1'),'team':'BUF','opponent_team':'ARI','week':'2','game_id':second['source_game_id']}],identities=raw)
    s.f.csv('schedule.csv',[game(),game(game_id=second['source_game_id'],week='2',home_team='ARI',away_team='BUF')],'schedule');s.save_manifest()
    result=s.run();assert result['counts']['ready_recorded_statistics']==2
    rows=result['recorded_statistics_candidates']
    assert len({r['player_key'] for r in rows})==1 and len({r['team_id'] for r in rows})==2


def test_prior_candidate_unchanged_corrections_and_deletions(tmp_path):
    s=Setup(tmp_path);before=s.run();baseline=tmp_path/'baseline.json';baseline.write_text(json.dumps(before));pin=digest(baseline.read_bytes())
    result=s.run(baseline_path=baseline,baseline_sha256=pin)
    assert result['proposed_changes'][0]['action']=='unchanged_relative_to_prior_candidate'
    s.f.csv('stats.csv',[player(targets='2')],'stats_player');s.save_manifest()
    changed=s.run(baseline_path=baseline,baseline_sha256=pin)
    change=changed['proposed_changes'][0]
    assert change['action']=='potential_correction_relative_to_prior_candidate'
    assert change['changed_statistics']=={'targets':{'before':1,'after':2}}
    assert change['source_revision_changed']
    s.f.csv('stats.csv',[player(player_id='')],'stats_player');s.save_manifest()
    missing=s.run(baseline_path=baseline,baseline_sha256=pin)
    assert missing['missing_prior_records'][0]['action']=='missing_from_current_candidate_no_deletion_proposed'


def test_changed_identity_source_and_baseline_hashes_fail_closed(tmp_path):
    s=Setup(tmp_path)
    with pytest.raises(ValueError,match='identity_export_hash_changed'):
        prepare([s.stats],s.schedule,s.manifest,s.ids,'0'*64,players_path=s.players)
    s.stats.write_text(s.stats.read_text().replace('T.Player','Different'))
    result=s.run();assert result['status']=='blocked' and result['counts']['ready_recorded_statistics']==0
    assert result['input_rejections']
    baseline=tmp_path/'old.json';baseline.write_text('{}')
    with pytest.raises(ValueError,match='baseline_hash'):
        s.run(baseline_path=baseline,baseline_sha256='0'*64)


def test_malformed_metadata_is_quarantined_not_a_guess(tmp_path):
    s=Setup(tmp_path,rows=[{**player(),'week':'bad'}])
    result=s.run();assert result['status']=='blocked'
    assert len(result['quarantined_records'])==1 and result['counts']['ready_recorded_statistics']==0


def test_artifacts_reproducible_and_cannot_overwrite(tmp_path):
    s=Setup(tmp_path);out=tmp_path/'candidate'
    args=['--stats',str(s.stats),'--schedule',str(s.schedule),'--manifest',str(s.manifest),'--players',str(s.players),
          '--identities',str(s.ids),'--identity-sha256',digest(s.ids.read_bytes()),'--output-dir',str(out)]
    assert main(args)==1
    candidate=json.loads((out/'candidate.json').read_text())
    assert candidate==s.run() and (out/'review.md').exists()
    for r in candidate['input_archives']:
        assert digest((out/r['archive']).read_bytes())==r['sha256']
    with pytest.raises(SystemExit):main(args)


def test_export_selects_only_and_refuses_writable_connection():
    connection=Mock();connection.dialect=dialect()
    connection.scalar.side_effect=['on','repeatable read',True]
    connection.execute.side_effect=[Mock(one=lambda:(None,None,None)),Mock(mappings=lambda:Mock(all=lambda:[])),
                                   Mock(mappings=lambda:Mock(all=lambda:[])),Mock(mappings=lambda:Mock(all=lambda:[]))]
    result=read_snapshot(connection,[2026])
    assert result['origin']['transaction_read_only'] and not result['games']
    for call in connection.execute.call_args_list:
        assert str(call.args[0]).lstrip().upper().startswith('SELECT')
    for flag in ('off','on'):
        connection.scalar.side_effect=[flag,'read committed',True]
        with pytest.raises(ValueError):read_snapshot(connection,[2026])


def test_export_rejects_admin_without_connecting():
    for purpose,user in [('migration','nfl_api'),('runtime','postgres'),('runtime','nfl_ingest')]:
        with pytest.raises(ValueError,match='restricted_api_configuration_required'):
            export(SimpleNamespace(db_purpose=purpose,db_user=user),[2026])


def test_canonical_context_mismatch_is_quarantined(tmp_path):
    raw=identity();raw['games'][0]['week']=2;raw['snapshot_sha256']=digest_payload(raw)
    result=Setup(tmp_path,identities=raw).run()
    assert result['counts']['ready_recorded_statistics']==0
    assert 'canonical_game_context_mismatch' in result['quarantined_records'][0]['reasons']


def test_baseline_cannot_hide_canonical_game_id_changes(tmp_path):
    s=Setup(tmp_path);baseline=tmp_path/'before.json';baseline.write_text(json.dumps(s.run()));pin=digest(baseline.read_bytes())
    s.raw['games'][0]['id']=str(uuid4());s.raw['snapshot_sha256']=digest_payload(s.raw);s.ids.write_text(json.dumps(s.raw))
    with pytest.raises(ValueError,match='canonical_game_identity_changed'):
        s.run(baseline_path=baseline,baseline_sha256=pin)


def test_validation_receipts_must_match_archived_bytes(tmp_path,monkeypatch):
    import offline.player_candidates as module
    s=Setup(tmp_path);original=module.validate
    def changed_receipt(*args,**kwargs):
        report=original(*args,**kwargs)
        report['sources'][0]['sha256']='0'*64
        return report
    monkeypatch.setattr(module,'validate',changed_receipt)
    with pytest.raises(ValueError,match='validator_source_archive_mismatch'):s.run()


def test_inputs_changed_during_validation_fail_closed(tmp_path,monkeypatch):
    import offline.player_candidates as module
    s=Setup(tmp_path);original=module.validate
    def change_file(*args,**kwargs):
        report=original(*args,**kwargs);s.stats.write_text(s.stats.read_text()+'\n');return report
    monkeypatch.setattr(module,'validate',change_file)
    with pytest.raises(ValueError,match='input_changed_during_prepare'):s.run()


@pytest.mark.parametrize("matches,reason", [(0, "missing_canonical_player"), (2, "ambiguous_canonical_player")])
def test_projected_identity_requires_one_exact_mapping(tmp_path, matches, reason):
    raw = identity()
    raw.update(version=2, player_identity_state="projected", accepted_player_baseline_state="projected",
               accepted_player_baseline=[], player_mappings=[
                   dict(player_id=str(uuid4()), namespace="gsis", external_id=GSIS)
                   for _ in range(matches)
               ])
    raw["snapshot_sha256"] = digest_payload(raw)
    result = Setup(tmp_path, identities=raw).run()
    assert result["proposed_changes"] == []
    assert result["quarantined_records"][0]["reasons"] == [reason]
