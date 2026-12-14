"""Synthetic admission-planner tests without PostgreSQL or network access."""
import json
import stat

import pytest

from offline.player_admission import REGISTRY_URL, main, plan
from offline.player_candidates import digest
from offline.player_identities import fingerprint
from test_offline_player_stats import GSIS, game, player
from test_player_candidates import Setup, digest_payload

EXISTING = '00-0030002'
MISSING = '00-0030003'
AMBIGUOUS = '00-0030004'
DUPLICATE = '00-0030005'
PARTIAL = '00-0030006'
UNLISTED = '00-0030007'
REGISTRY_DUPLICATE = '00-0030008'
FIRST_UUID = 'ab153197-5007-4df8-a9fc-3c3b281bb5d0'
SECOND_UUID = '8a553197-5007-4df8-a9fc-3c3b281bb5d2'


def mapping(key, uid=FIRST_UUID):
    return {'namespace': 'gsis', 'external_id': key, 'player_id': uid}


def project(setup, *mappings):
    setup.raw.update(version=2, player_identity_state='projected', player_mappings=list(mappings),
                     accepted_player_baseline_state='projected', accepted_player_baseline=[])
    setup.raw['snapshot_sha256'] = digest_payload(setup.raw)
    setup.ids.write_text(json.dumps(setup.raw))


def allowlist(root, *keys):
    path = root / 'allowlist.json'
    path.write_text(json.dumps(keys))
    return path


def run(setup, selected, **changes):
    pins = dict(manifest_sha256=digest(setup.manifest.read_bytes()),
                identity_sha256=digest(setup.ids.read_bytes()), seasons=[2026])
    return plan([setup.stats], setup.schedule, setup.players, setup.manifest,
                identity_path=setup.ids, allowlist_path=selected, **(pins | changes))


def test_classifies_exact_allowlist_and_keeps_one_identity_across_seasons(tmp_path):
    trade_game = '2025_02_BUF_ARI'
    setup = Setup(tmp_path, rows=[
        player(), player(season='2025', team='BUF', opponent_team='ARI', week='2',
                         game_id=trade_game, player_display_name='Updated Name'),
        player(player_id=EXISTING), player(player_id=''), player(player_id=AMBIGUOUS),
        player(player_id=DUPLICATE), player(player_id=DUPLICATE, team='BUF', opponent_team='ARI'),
        player(player_id=PARTIAL, rushing_yards=''), player(player_id=UNLISTED),
        player(player_id=REGISTRY_DUPLICATE),
    ])
    first = setup.raw['games'][0]
    setup.raw['games'].append({**first, 'id': SECOND_UUID, 'source_game_id': trade_game,
                               'season': 2025, 'week': 2})
    setup.raw['seasons'].append(2025)
    project(setup, mapping(EXISTING), mapping(AMBIGUOUS), mapping(AMBIGUOUS, SECOND_UUID))
    setup.f.csv('schedule.csv', [game(), game(game_id=trade_game, season='2025', week='2')], 'schedule')
    keys = [GSIS, EXISTING, AMBIGUOUS, DUPLICATE, PARTIAL, UNLISTED, REGISTRY_DUPLICATE,
            REGISTRY_DUPLICATE, '']
    setup.f.csv('players.csv', [{'gsis_id': key, 'pfr_id': ''} for key in keys], 'players')
    setup.save_manifest()
    selected = allowlist(tmp_path, PARTIAL, REGISTRY_DUPLICATE, AMBIGUOUS, MISSING, EXISTING, GSIS, DUPLICATE)

    report = run(setup, selected, seasons=[2026, 2025])
    assert report == run(setup, selected, seasons=[2025, 2026])
    assert report['review_sha256'] == fingerprint({k: v for k, v in report.items() if k != 'review_sha256'})
    assert report['proposed_gsis_ids'] == [GSIS]
    cohort = {row['gsis_id']: row for row in report['cohort']}
    assert list(cohort) == sorted(cohort)
    assert cohort[GSIS]['mapping_state'] == 'expected_absent'
    assert cohort[GSIS]['existing_canonical_player_ids'] == []
    assert {(row['season'], row['team_id']) for row in cohort[GSIS]['weekly_evidence']} == {
        (2026, first['away_team_id']), (2025, first['home_team_id'])}
    assert cohort[GSIS]['registry_evidence'][0]['source_sha256'] == digest(setup.players.read_bytes())
    assert cohort[EXISTING]['classification'] == 'conflicting_or_ambiguous'
    assert 'multiple_gsis_keys_for_canonical_player' in cohort[EXISTING]['reasons']
    assert 'ambiguous_canonical_gsis_mapping' in cohort[AMBIGUOUS]['reasons']
    assert 'duplicate_player_game' in cohort[DUPLICATE]['reasons']
    assert 'ambiguous_registry_gsis' in cohort[REGISTRY_DUPLICATE]['reasons']
    assert len(cohort[REGISTRY_DUPLICATE]['registry_evidence']) == 2
    assert cohort[MISSING]['classification'] == 'missing_or_unidentified'
    assert cohort[PARTIAL]['classification'] == 'quarantined'
    assert any('missing_weekly_gsis' in row['reasons'] for row in report['weekly_quarantine'])
    assert len(report['registry_quarantine']) == 1
    assert report['eligible_weekly_keys_outside_allowlist'] == 1


def test_existing_player_and_changed_export_require_new_review(tmp_path):
    setup = Setup(tmp_path)
    selected = allowlist(tmp_path, GSIS)
    project(setup)
    before = run(setup, selected)
    project(setup, mapping(GSIS))
    with pytest.raises(ValueError, match='identity_export_hash_changed'):
        run(setup, selected, identity_sha256=before['identity_export_sha256'])
    after = run(setup, selected)
    assert after['review_sha256'] != before['review_sha256']
    assert after['proposed_gsis_ids'] == []
    assert after['cohort'][0]['classification'] == 'already_admitted'
    assert after['cohort'][0]['existing_canonical_player_ids'] == [FIRST_UUID]
    project(setup, mapping(GSIS), mapping(GSIS))
    assert 'duplicate_canonical_gsis_mapping' in run(setup, selected)['cohort'][0]['reasons']


def test_changed_manifest_source_rights_and_legacy_export_fail_closed(tmp_path):
    setup = Setup(tmp_path)
    selected = allowlist(tmp_path, GSIS)
    with pytest.raises(ValueError, match='version_2'):
        run(setup, selected)
    project(setup)
    before = run(setup, selected)
    setup.f.manifest['files'][setup.players.name]['license_status'] = 'unresolved'
    setup.save_manifest()
    with pytest.raises(ValueError, match='manifest_hash_changed'):
        run(setup, selected, manifest_sha256=before['manifest_sha256'])
    report = run(setup, selected)
    assert report['status'] == 'blocked'
    assert not report['proposed_gsis_ids']
    assert 'source_rights_unresolved' in report['blockers']
    setup.stats.write_text(setup.stats.read_text() + '\n')
    report = run(setup, selected)
    assert 'unreadable_or_unverified_source' in report['blockers']


def test_conflicting_canonical_game_and_duplicate_allowlist(tmp_path):
    setup = Setup(tmp_path)
    setup.raw['games'][0]['week'] = 2
    project(setup)
    selected = allowlist(tmp_path, GSIS)
    assert run(setup, selected)['cohort'][0]['reasons'] == [
        'canonical_game_context_mismatch', 'no_complete_canonical_weekly_record']
    selected = allowlist(tmp_path, GSIS, GSIS)
    with pytest.raises(ValueError, match='unique_exact_gsis'):
        run(setup, selected)


def test_cli_writes_private_review_and_refuses_overwrite(tmp_path):
    setup = Setup(tmp_path)
    project(setup)
    selected = allowlist(tmp_path, GSIS)
    report = run(setup, selected)
    output = tmp_path / 'review'
    args = ['--stats', str(setup.stats), '--schedule', str(setup.schedule), '--players', str(setup.players),
            '--manifest', str(setup.manifest), '--manifest-sha256', report['manifest_sha256'],
            '--identities', str(setup.ids), '--identity-sha256', report['identity_export_sha256'],
            '--allowlist', str(selected), '--season', '2026', '--output-dir', str(output)]
    assert main(args) == 0
    assert stat.S_IMODE(output.stat().st_mode) == 0o700
    assert json.loads((output / 'plan.json').read_text()) == report
    assert report['review_sha256'] in (output / 'review.md').read_text()
    assert all(stat.S_IMODE(path.stat().st_mode) == 0o600 for path in output.iterdir())
    with pytest.raises(SystemExit, match='2'):
        main(args)


def test_clean_weekly_record_does_not_override_duplicate_game(tmp_path):
    next_game = '2026_02_ARI_BUF'
    setup = Setup(tmp_path, rows=[player(), player(), player(game_id=next_game, week='2')])
    setup.raw['games'].append({**setup.raw['games'][0], 'id': SECOND_UUID,
                               'source_game_id': next_game, 'week': 2})
    setup.f.csv('schedule.csv', [game(), game(game_id=next_game, week='2')], 'schedule')
    setup.save_manifest()
    project(setup)
    report = run(setup, allowlist(tmp_path, GSIS))
    assert not report['proposed_gsis_ids']
    entry = report['cohort'][0]
    assert entry['classification'] == 'conflicting_or_ambiguous'
    assert len(entry['weekly_evidence']) == 1
    assert [row['source_line'] for row in report['weekly_quarantine']] == [2, 3]


def test_minimal_extract_binds_reviewed_source_and_rejects_extra_fields(tmp_path):
    setup = Setup(tmp_path)
    project(setup, mapping(GSIS))
    selected = allowlist(tmp_path, GSIS)
    original_pin = 'a' * 64
    row = {'gsis_id': GSIS, 'display_name': 'Synthetic Player',
           'original_source_line': '17', 'original_record_sha256': 'b' * 64}

    def write_extract(rows):
        setup.f.csv(setup.players.name, rows, 'players_gsis_extract')
        receipt = setup.f.manifest['files'][setup.players.name]
        receipt.update(url=REGISTRY_URL, allowlist_sha256=digest(selected.read_bytes()),
                       original_registry={'url': REGISTRY_URL, 'sha256': original_pin, 'bytes': 250},
                       rights_review={'scope': 'private_extract_creation_and_retention',
                                      'reference': 'synthetic evidence'})
        setup.save_manifest()
        return receipt

    write_extract([row])
    report = run(setup, selected, registry_source_sha256=original_pin)
    assert report == run(setup, selected, registry_source_sha256=original_pin)
    assert report['cohort'][0]['classification'] == 'already_admitted'
    evidence = report['cohort'][0]['registry_evidence'][0]
    assert evidence['display_name'] == row['display_name']
    assert evidence['original_source_line'] == 17
    assert evidence['original_record_sha256'] == row['original_record_sha256']
    assert evidence['original_source_sha256'] == original_pin
    args = ['--stats', str(setup.stats), '--schedule', str(setup.schedule), '--players', str(setup.players),
            '--manifest', str(setup.manifest), '--manifest-sha256', report['manifest_sha256'],
            '--identities', str(setup.ids), '--identity-sha256', report['identity_export_sha256'],
            '--allowlist', str(selected), '--season', '2026', '--registry-source-sha256', original_pin]
    first, second = tmp_path / 'first', tmp_path / 'second'
    assert main([*args, '--output-dir', str(first)]) == 0
    assert main([*args, '--output-dir', str(second)]) == 0
    for name in ('plan.json', 'review.md'):
        assert (first / name).read_bytes() == (second / name).read_bytes()

    with pytest.raises(ValueError, match='original_registry_receipt_mismatch'):
        run(setup, selected, registry_source_sha256='c' * 64)

    project(setup)
    assert run(setup, selected, registry_source_sha256=original_pin)['proposed_gsis_ids'] == [GSIS]
    write_extract([row, {**row, 'original_source_line': '18'}])
    duplicate = run(setup, selected, registry_source_sha256=original_pin)['cohort'][0]
    assert duplicate['classification'] == 'conflicting_or_ambiguous'
    assert 'ambiguous_registry_gsis' in duplicate['reasons']

    write_extract([row, {**row, 'original_source_line': '18', 'display_name': 'Conflicting Label'}])
    conflict = run(setup, selected, registry_source_sha256=original_pin)
    assert conflict['cohort'][0]['classification'] == 'conflicting_or_ambiguous'
    assert 'conflicting_registry_display_labels' in conflict['cohort'][0]['reasons']

    write_extract([{**row, 'original_record_sha256': 'invalid'}])
    with pytest.raises(ValueError, match='invalid_registry_extract_row'):
        run(setup, selected, registry_source_sha256=original_pin)

    write_extract([{**row, 'pfr_id': 'unrelated'}])
    blocked = run(setup, selected, registry_source_sha256=original_pin)
    assert blocked['status'] == 'blocked'
    assert not blocked['cohort'][0]['registry_evidence']

    receipt = write_extract([row])
    receipt['license_status'] = 'unresolved'
    setup.save_manifest()
    with pytest.raises(ValueError, match='rights_review_required'):
        run(setup, selected, registry_source_sha256=original_pin)


def test_weekly_only_requires_repeated_consistent_canonical_evidence(tmp_path):
    next_game = '2026_02_BUF_ARI'
    first = player(position='WR', position_group='WR')
    second = player(game_id=next_game, week='2', team='BUF', opponent_team='ARI',
                    position='WR', position_group='WR')
    setup = Setup(tmp_path, rows=[first, second])
    setup.raw['games'].append({**setup.raw['games'][0], 'id': SECOND_UUID,
                               'source_game_id': next_game, 'week': 2})
    setup.f.csv(setup.schedule.name, [game(), game(game_id=next_game, week='2')], 'schedule')
    project(setup)
    selected = allowlist(tmp_path, GSIS, MISSING)

    def review(rows, *, license_status='documented'):
        setup.f.csv(setup.stats.name, rows, 'stats_player')
        setup.f.manifest['files'][setup.stats.name]['license_status'] = license_status
        setup.save_manifest()
        return plan([setup.stats], setup.schedule, None, setup.manifest,
                    digest(setup.manifest.read_bytes()), setup.ids, digest(setup.ids.read_bytes()),
                    selected, seasons=[2026], weekly_only=True)

    report = review([first, second])
    assert report == review([first, second])
    assert report['identity_evidence_mode'] == 'weekly_only'
    assert report['counts'] == {'new_eligible_for_review': 1, 'missing_or_unidentified': 1}
    assert len({row['team_id'] for row in report['cohort'][0]['weekly_evidence']}) == 2
    assert 'weekly_only_admission_policy_requires_approval' in report['blockers']
    assert not report['cohort'][0]['registry_evidence']

    assert 'insufficient_distinct_canonical_games' in review([first])['cohort'][0]['reasons']
    conflict = review([first, {**second, 'player_display_name': 'Another Player'}])
    assert conflict['cohort'][0]['classification'] == 'conflicting_or_ambiguous'
    assert 'inconsistent_weekly_player_display_name' in conflict['cohort'][0]['reasons']
    assert 'duplicate_player_game' in review([first, second, second])['cohort'][0]['reasons']
    incomplete = review([first, second, {**second, 'player_id': EXISTING, 'position': ''}])
    assert incomplete['proposed_gsis_ids'] == [GSIS]
    assert 'missing_or_invalid_weekly_identity_metadata' in review(
        [first, {**second, 'position': ''}])['cohort'][0]['reasons']

    blocked = review([first, second], license_status='unresolved')
    assert blocked['status'] == 'blocked'
    assert not blocked['proposed_gsis_ids']
