"""Synthetic files only; no database, network, migrations or ingestion."""
import csv
import hashlib
import json
from pathlib import Path

import pytest

from offline.player_stats import METRICS, validate, markdown, main

GSIS='00-0030001'
GAME='2026_01_ARI_BUF'


class Files:
    def __init__(self, root):
        self.root=root
        self.manifest={'version':1,'files':{}}

    def csv(self, name, rows, kind, fields=None):
        path=self.root/name
        with path.open('w',newline='') as handle:
            writer=csv.DictWriter(handle,fieldnames=fields or list(rows[0]));writer.writeheader();writer.writerows(rows)
        self.receipt(path,kind)
        return path

    def receipt(self,path,kind):
        data=path.read_bytes()
        self.manifest['files'][path.name]={'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),
          'kind':kind,'url':'https://github.com/nflverse/nflverse-data/releases/download/test/'+path.name,
          'license_status':'documented','license_url':'https://creativecommons.org/licenses/by/4.0/',
          'usage_scope':'research_only','attribution':'Synthetic fixture only'}

    def run(self, stats=None, schedule=None, snaps=True, **kwargs):
        stats=self.csv('stats.csv',stats or [player()], 'stats_player')
        schedule=self.csv('schedule.csv',schedule or [game()], 'schedule')
        registry=self.csv('players.csv',[{'gsis_id':GSIS,'pfr_id':'TestPl00'}], 'players')
        snap=self.csv('snaps.csv',[snaprow()], 'snap_counts') if snaps else None
        self.paths=(stats,schedule,registry,snap)
        return validate([stats],schedule,self.manifest,players_path=registry,snaps_paths=[snap] if snap else [],**kwargs)


def player(**changes):
    base = dict(player_id=GSIS,player_name='T.Player',player_display_name='Test Player',game_id=GAME,
      season='2026',season_type='REG',week='1',team='ARI',opponent_team='BUF',
      **{field:changes.pop(field,'0') for field in METRICS})
    return {**base,**changes}


def game(**changes):
    return dict({'game_id':GAME,'season':'2026','week':'1','game_type':'REG',
      'home_team':'BUF','away_team':'ARI','home_score':'20','away_score':'14'},**changes) if not changes else {**game(),**changes}


def snaprow(**changes):
    return {**dict(game_id=GAME,season='2026',week='1',game_type='REG',team='ARI',opponent='BUF',
      pfr_player_id='TestPl00',offense_snaps='12',defense_snaps='0',st_snaps='0'),**changes}


def test_valid_record_zero_and_signed_yards(tmp_path):
    f=Files(tmp_path);report=f.run(stats=[player(rushing_yards='-2')])
    assert report['status']=='valid' and report['exit_code']==0
    assert report['counts']['valid_identified_player_game_records']==1
    assert report['counts']['confirmed_participation_with_statistics']==1
    assert report['statistics_profiles']['receiving_yards']['zero']==1
    assert report['statistics_profiles']['rushing_yards']['negative']==1


def test_unknown_participation_without_files(tmp_path):
    report=Files(tmp_path).run(snaps=False)
    assert report['status']=='incomplete' and report['exit_code']==1
    assert report['counts']['unknown_participation']==1
    assert report['issues']['participation_files_not_provided']==1


def test_actions_prove_offense_without_inventing_zeros(tmp_path):
    report=Files(tmp_path).run(stats=[player(targets='1')],snaps=False)
    assert report['counts']['confirmed_participation_with_statistics']==1
    assert report['statistics_profiles']['receptions']['zero']==1
    assert report['counts']['unknown_participation']==0


def test_unidentified_quarantine(tmp_path):
    report=Files(tmp_path).run(stats=[player(player_id='')])
    assert report['status']=='incomplete'
    assert report['counts']['unidentified_records']==1
    assert report['counts']['valid_identified_player_game_records']==0
    assert report['counts']['confirmed_participation_without_statistics']==1
    assert report['examples']['unidentified_player'][0]['line']==2


def test_all_duplicates_excluded_not_first_row_wins(tmp_path):
    report=Files(tmp_path).run(stats=[player(),player(receiving_yards='9',receptions='1',targets='1')])
    assert report['status']=='blocked' and report['exit_code']==2
    assert report['counts']['duplicate_or_ambiguous_records']==2
    assert report['counts']['valid_identified_player_game_records']==0


def test_ambiguous_schedule_records(tmp_path):
    report=Files(tmp_path).run(schedule=[game(),game()])
    assert report['status']=='blocked'
    assert report['counts']['duplicate_or_ambiguous_records']==1
    assert report['issues']['ambiguous_schedule_game']==1


@pytest.mark.parametrize('value',['-1','1.5','NaNfish','Infinity','2147483648'])
def test_invalid_count_is_blocked(tmp_path,value):
    report=Files(tmp_path).run(stats=[player(targets=value)])
    assert report['status']=='blocked'
    assert report['counts']['invalid_statistics_records']==1
    assert report['statistics_profiles']['targets']['invalid']==1


def test_missing_metric_is_not_zero(tmp_path):
    report=Files(tmp_path).run(stats=[player(receiving_yards='NA')])
    assert report['status']=='incomplete'
    assert report['counts']['missing_or_invalid_statistics']==1
    assert report['statistics_profiles']['receiving_yards']['zero']==0
    assert report['statistics_profiles']['receiving_yards']['missing']==1


def test_positive_snap_without_statistics_never_creates_metric(tmp_path):
    f=Files(tmp_path);report=f.run(stats=[player(player_id='00-0039999')])
    assert report['counts']['confirmed_participation_without_statistics']==1
    assert report['statistics_profiles']['rushing_yards']['known']==0
    assert 'rushing_yards' not in report['examples']['participation_without_statistics'][0]
    assert report['issues']['unresolved_player_identity']==1


def test_zero_snaps_are_unknown_not_dnp(tmp_path):
    f=Files(tmp_path);f.run();stats,schedule,registry,_=f.paths
    snap=f.csv('zero.csv',[snaprow(offense_snaps='0')],'snap_counts')
    report=validate([stats],schedule,f.manifest,players_path=registry,snaps_paths=[snap])
    assert report['counts']['unknown_participation']==1
    assert report['counts']['reported_nonappearances']==0


def test_missing_participation_file_is_blocked(tmp_path):
    f=Files(tmp_path);f.run();stats,schedule,registry,_=f.paths
    report=validate([stats],schedule,f.manifest,players_path=registry,snaps_paths=[tmp_path/'missing.csv'])
    assert report['status']=='blocked' and report['counts']['unknown_participation']==1


def test_incomplete_season_and_unmatched_player_context(tmp_path):
    future=game(game_id='2026_02_ARI_BUF',week='2',home_score='',away_score='')
    report=Files(tmp_path).run(schedule=[game(),future])
    assert report['status']=='incomplete'
    assert report['coverage'][0]['scheduled_games_without_reported_scores']==1
    f=Files(tmp_path);report=f.run(stats=[player(game_id='2026_01_ARI_KC')])
    assert report['counts']['unmatched_schedule_records']==1
    assert report['counts']['valid_identified_player_game_records']==0


@pytest.mark.parametrize('changes',[{'team':'LA'},{'opponent_team':'LA'},{'week':'2'},{'season_type':'POST'},{'player_id':'bad'}])
def test_wrong_game_identity_or_scope_blocks(tmp_path,changes):
    report=Files(tmp_path).run(stats=[{**player(),**changes}])
    assert report['status']=='blocked'


def test_manifest_integrity_and_licensing_required(tmp_path):
    f=Files(tmp_path);f.run();stats,schedule,registry,snap=f.paths
    f.manifest['files'][stats.name]['sha256']='0'*64
    assert validate([stats],schedule,f.manifest,players_path=registry)['status']=='blocked'
    f.receipt(stats,'stats_player');f.manifest['files'][snap.name]['license_status']='unresolved';f.manifest['files'][snap.name]['license_url']=None
    report=validate([stats],schedule,f.manifest,players_path=registry,snaps_paths=[snap])
    assert report['status']=='incomplete' and report['issues']['license_unresolved']==1
    del f.manifest['files'][snap.name]['license_status']
    assert validate([stats],schedule,f.manifest,players_path=registry,snaps_paths=[snap])['status']=='blocked'


def test_reports_are_deterministic_and_never_overwrite_inputs(tmp_path):
    f=Files(tmp_path);first=f.run();stats,schedule,registry,snap=f.paths
    second=validate([stats],schedule,f.manifest,players_path=registry,snaps_paths=[snap])
    assert first==second and markdown(first)==markdown(second)
    manifest=tmp_path/'manifest.json';manifest.write_text(json.dumps(f.manifest))
    args=['--stats',str(stats),'--schedule',str(schedule),'--players',str(registry),'--snaps',str(snap),'--manifest',str(manifest),'--json-report',str(tmp_path/'result.json'),'--markdown-report',str(tmp_path/'result.md')]
    before=stats.read_bytes();assert main(args)==0
    assert json.loads((tmp_path/'result.json').read_text())==first
    assert (tmp_path/'result.md').read_text()==markdown(first)
    with pytest.raises(SystemExit):main(args)
    args[-3]=str(stats)
    with pytest.raises(SystemExit):main(args)
    assert stats.read_bytes()==before


def test_future_season_is_not_hardcoded(tmp_path):
    f=Files(tmp_path)
    stats=f.csv('future.csv',[{**player(), 'season':'2031','game_id':'2031_01_ARI_BUF','targets':'1'}],'stats_player')
    schedule=f.csv('schedule.csv',[game(season='2031',game_id='2031_01_ARI_BUF')],'schedule')
    report=validate([stats],schedule,f.manifest,seasons=[2031])
    assert report['counts']['valid_identified_player_game_records']==1
    assert not report['status']=='blocked'


def test_explicit_nonappearance_and_conflicting_positive_evidence(tmp_path):
    f=Files(tmp_path);f.run();stats,schedule,registry,snap=f.paths
    participation=f.csv('participation.csv',[dict(game_id=GAME,season='2026',week='1',season_type='REG',team='ARI',gsis_id=GSIS,status='DNP_REPORTED',source_evidence='Synthetic game report row 1')],'participation')
    report=validate([stats],schedule,f.manifest,players_path=registry,participation_paths=[participation])
    assert report['counts']['reported_nonappearances']==1
    assert report['counts']['unknown_participation']==0
    conflict=validate([stats],schedule,f.manifest,players_path=registry,participation_paths=[participation],snaps_paths=[snap])
    assert conflict['status']=='blocked' and conflict['counts']['participation_conflicts']==1


def test_registry_legacy_ids_and_postseason_snap_rounds(tmp_path):
    f=Files(tmp_path)
    stats=f.csv('post.csv',[{**player(), 'season_type':'POST','week':'19','game_id':'2026_19_ARI_BUF'}],'stats_player')
    schedule=f.csv('schedule.csv',[game(week='19',game_type='WC',game_id='2026_19_ARI_BUF')],'schedule')
    registry=f.csv('players.csv',[{'gsis_id':GSIS,'pfr_id':'TestPl00'},{'gsis_id':'ABB498348','pfr_id':'OldPl00'}],'players')
    snap=f.csv('post_snaps.csv',[snaprow(week='19',game_type='WC',game_id='2026_19_ARI_BUF')],'snap_counts')
    report=validate([stats],schedule,f.manifest,players_path=registry,snaps_paths=[snap])
    assert report['status']=='valid'
    assert report['coverage'][0]['season_type']=='POST'
    assert report['counts']['confirmed_participation_with_statistics']==1


def test_required_columns_duplicate_headers_and_invalid_stage(tmp_path):
    f=Files(tmp_path);f.run();stats,schedule,registry,snap=f.paths
    stats.write_text('player_id,player_id\nwrong,wrong\n');f.receipt(stats,'stats_player')
    report=validate([stats],schedule,f.manifest,players_path=registry)
    assert report['status']=='blocked'
    assert report['issues']['unreadable_or_unverified_source']==1
    f.run(stats=[{**player(),'season_type':'COMBINED'}])
    assert f.run(stats=[{**player(),'season_type':'COMBINED'}])['status']=='blocked'


def test_ambiguous_player_registry_and_snap_mappings(tmp_path):
    f=Files(tmp_path);f.run();stats,schedule,_,snap=f.paths
    registry=f.csv('duplicate_registry.csv',[{'gsis_id':GSIS,'pfr_id':'TestPl00'},{'gsis_id':GSIS,'pfr_id':'TestPl00'}],'players')
    report=validate([stats],schedule,f.manifest,players_path=registry,snaps_paths=[snap])
    assert report['status']=='blocked'
    assert report['counts']['duplicate_or_ambiguous_records']==1


def test_explicit_aliases_and_no_name_fallback(tmp_path):
    f=Files(tmp_path)
    stats=f.csv('stats.csv',[{**player(),'team':'LAR'}],'stats_player')
    schedule=f.csv('schedule.csv',[game(away_team='LA')],'schedule')
    registry=f.csv('players.csv',[{'gsis_id':GSIS,'pfr_id':'TestPl00'}],'players')
    mapping=tmp_path/'aliases.json';mapping.write_text(json.dumps({'version':1,'provider':'nflverse','aliases':[{'source_team_code':'LAR','canonical_team_code':'LA'}]}));f.receipt(mapping,'team_map')
    result=validate([stats],schedule,f.manifest,players_path=registry,team_map_path=mapping)
    assert result['counts']['valid_identified_player_game_records']==1
    assert not result['status']=='blocked'
    no_mapping=validate([stats],schedule,f.manifest,players_path=registry)
    assert no_mapping['status']=='blocked'


def test_partial_participation_coverage_and_player_week_not_a_unique_key(tmp_path):
    f=Files(tmp_path)
    stats=f.csv('stats.csv',[player(targets='1'),{**player(targets='1'),'game_id':'2026_01_ARI_KC','opponent_team':'KC'}],'stats_player')
    schedule=f.csv('schedule.csv',[game(),game(game_id='2026_01_ARI_KC',home_team='KC')],'schedule')
    registry=f.csv('players.csv',[{'gsis_id':GSIS,'pfr_id':'TestPl00'}],'players')
    snaps=f.csv('snaps.csv',[snaprow()],'snap_counts')
    result=validate([stats],schedule,f.manifest,players_path=registry,snaps_paths=[snaps])
    assert result['counts']['valid_identified_player_game_records']==2
    assert result['counts']['duplicate_or_ambiguous_records']==0
    assert result['status']=='incomplete' and result['issues']['statistics_games_without_participation_evidence']==1


def test_explicit_st_only_conflicts_with_offensive_snap_evidence(tmp_path):
    f=Files(tmp_path);f.run(stats=[player(targets='1')]);stats,schedule,registry,_=f.paths
    participation=f.csv('part.csv',[dict(game_id=GAME,season='2026',week='1',season_type='REG',team='ARI',gsis_id=GSIS,status='ST_ONLY_CONFIRMED',source_evidence='Synthetic evidence')],'participation')
    result=validate([stats],schedule,f.manifest,players_path=registry,participation_paths=[participation],snaps_paths=[f.paths[3]])
    assert result['status']=='blocked' and result['counts']['participation_conflicts']==1


def test_duplicate_participation_is_not_trusted(tmp_path):
    f=Files(tmp_path);f.run();stats,schedule,registry,_=f.paths
    snaps=f.csv('duplicate_snaps.csv',[snaprow(),snaprow()],'snap_counts')
    result=validate([stats],schedule,f.manifest,players_path=registry,snaps_paths=[snaps])
    assert result['status']=='blocked' and result['counts']['unknown_participation']==1


def test_stat_action_on_special_teams_proves_appearance_not_offensive_unit(tmp_path):
    f=Files(tmp_path);f.run(stats=[player(attempts='1')]);stats,schedule,registry,_=f.paths
    snaps=f.csv('special_teams.csv',[snaprow(offense_snaps='0',st_snaps='10')],'snap_counts')
    result=validate([stats],schedule,f.manifest,players_path=registry,snaps_paths=[snaps])
    assert result['status']=='valid' and result['counts']['confirmed_participation_with_statistics']==1
    assert result['participation_states']['ST_ONLY_CONFIRMED']==1
    assert result['participation_states'].get('OFFENSE_CONFIRMED',0)==0
