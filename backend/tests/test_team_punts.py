"""Punt validation and archive backfill tests using synthetic source rows."""
import json
from functools import partial
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError

from app.models import Game, TeamGameStatRevision
from app.models.team_stats import TeamGamePuntRevision
from app.repositories.team_stats import TeamStatsRepository
from app.schemas.team_stats import GameLogFilters
from ingestion.team_stats import __main__ as audit_cli
from ingestion.team_stats.candidate import StatsRejected, archive_candidate, load_candidate
from ingestion.team_stats.punt_backfill import apply_punt_backfill, plan_punt_backfill
from ingestion.team_stats.storage import apply_import, apply_rollback, inspect, plan_import, plan_rollback
from test_ingestion import source_rows
from test_team_stats import run, sample
from test_team_stats_ingestion import db_candidate, make_files


@pytest.fixture
def db_session(restricted_db_session):
    return restricted_db_session


@pytest.mark.parametrize('token', ['-1', '1.0', '1e1', '2147483648', 'x', ' 2'])
def test_invalid_punt_count_fails_audit(sample, token):
    sample[1][0]['pt_att'] = token
    assert dict(code='invalid_punt_attempts', line=2, field='pt_att') in run(sample)['errors']


def test_zero_blank_and_required_header(sample):
    sample[1][1]['pt_att'] = ''
    report = run(sample)
    assert not report['errors']
    assert [team['punt_attempts'] for team in report['matched_games'][0]['teams']] == [0, None]
    assert report['coverage']['REG']['punt_attempts_known_rows'] == 1
    assert report['coverage']['REG']['punt_attempts_unavailable_rows'] == 1
    for row in sample[1]:
        del row['pt_att']
    assert run(sample)['errors'] == [dict(code='missing_punt_attempts_header', line=None, field='pt_att')]


def legacy_files(root, rows, identities, monkeypatch, change=None):
    with monkeypatch.context() as patch:
        patch.setattr(audit_cli, 'AUDIT_VERSION', 1)
        patch.setattr(audit_cli, 'audit', partial(audit_cli.audit, version=1))
        return make_files(root, rows, identities, change)


def test_legacy_audit_without_header_is_replayable(source_rows, tmp_path, monkeypatch):
    def remove_punts(year, rows):
        for row in rows:
            del row['pt_att']

    files = legacy_files(tmp_path, source_rows, None, monkeypatch, remove_punts)
    candidate = load_candidate(**files)
    assert len(candidate.pairs) == 842
    assert all('punt_attempts' not in team for pair in candidate.pairs for team in pair['teams'])


def test_new_review_rejects_tampered_punt_evidence(source_rows, tmp_path):
    files = make_files(tmp_path, source_rows)
    report = json.loads(files['audit_path'].read_text())
    report['seasons']['2024']['matched_games'][0]['teams'][0]['punt_attempts'] = 5
    files['audit_path'].write_text(json.dumps(report))
    with pytest.raises(StatsRejected, match='audit_revalidation_mismatch'):
        load_candidate(**files)


@pytest.mark.database
def test_backfill_uses_original_revisions_and_rollback_restores_count(db_candidate, tmp_path, monkeypatch):
    session, _, _, _, rows, identities = db_candidate
    game = session.scalar(select(Game).where(Game.season == 2024, Game.week == 2).order_by(Game.source_game_id))

    def blank(year, records):
        for record in records:
            if year == 2024 and record['game_id'] == game.source_game_id and record['team'] == game.source_away_team:
                record['pt_att'] = ''

    paths = legacy_files(tmp_path/'legacy', rows, identities, monkeypatch, blank)
    legacy = load_candidate(**paths)
    archives = archive_candidate(legacy, tmp_path/'legacy-archive')
    original_plan = plan_import(inspect(session), legacy)
    apply_import(session, legacy, archives, original_plan['review_token'])
    repo = TeamStatsRepository(session)
    before = repo.game(game.id)
    assert [row['punt_attempts'] for row in before] == [None, None]
    assert session.scalar(select(func.count()).select_from(TeamGamePuntRevision)) == 0

    same = load_candidate(**make_files(tmp_path/'replay', rows, identities, blank))
    assert not plan_import(inspect(session), same)['changes']

    def corrected_count(year, records):
        blank(year, records)
        for record in records:
            if year == 2024 and record['game_id'] == game.source_game_id and record['team'] == game.source_home_team:
                record['pt_att'] = '4'

    correction = load_candidate(**make_files(tmp_path/'corrected', rows, identities, corrected_count))
    correction_archives = archive_candidate(correction, tmp_path/'corrected-archive')
    plan = plan_import(inspect(session), correction)
    assert plan['corrected_pairs'] == 1
    assert [field for side in plan['changes'][0]['raw_changes'] for field in side['fields']] == [
        dict(field='pt_att', before='0', after='4')
    ]
    result = apply_import(session, correction, correction_archives, plan['review_token'])
    assert [row['punt_attempts'] for row in repo.game(game.id)] == [4, None]

    plan = plan_punt_backfill(session)
    assert not plan['blockers']
    assert (len(plan['inserts']), len(plan['gaps']), len(plan['already_present'])) == (1683, 2, 1)
    assert plan['coverage']['2024']['REG']['unavailable'] == 2
    assert any(row['pair_id'] == str(before[0]['accepted_pair_id']) and row['punt_attempts'] == 0
               for row in plan['inserts'])
    with pytest.raises(StatsRejected, match='review_required_or_stale'):
        apply_punt_backfill(session, 'wrong')

    # Seed a disagreement through the ingest ACL, then roll it back with the savepoint.
    savepoint = session.begin_nested()
    entry = plan['inserts'][0]
    session.add(TeamGamePuntRevision(pair_id=UUID(entry['pair_id']), team_id=UUID(entry['team_id']), punt_attempts=9))
    session.flush()
    try:
        assert [row['code'] for row in plan_punt_backfill(session)['blockers']] == ['punt_count_conflict']
        with pytest.raises(StatsRejected, match='blocked_punt_backfill'):
            apply_punt_backfill(session, plan['review_token'])
        assert session.scalar(select(func.count()).select_from(TeamGamePuntRevision)) == 2
    finally:
        savepoint.rollback()

    archive = Path(archives['2024.csv'])
    original = archive.read_bytes()
    archive.write_bytes(original + b'\n')
    try:
        blocked = plan_punt_backfill(session)
        assert blocked['blockers'] and {row['code'] for row in blocked['blockers']} == {'stored_archive_mismatch'}
        with pytest.raises(StatsRejected, match='blocked_punt_backfill'):
            apply_punt_backfill(session, plan['review_token'])
    finally:
        archive.write_bytes(original)

    assert apply_punt_backfill(session, plan['review_token'])['outcome'] == 'backfilled'
    replay = apply_punt_backfill(session, None)
    assert replay['outcome'] == 'unchanged' and len(replay['plan']['already_present']) == 1684
    punts, revision = TeamGamePuntRevision, TeamGameStatRevision
    raw_counts = session.execute(select(punts.punt_attempts, revision.raw_source_record).join(
        revision, (revision.pair_id == punts.pair_id) & (revision.team_id == punts.team_id)
    )).all()
    assert len(raw_counts) == 1684 and all(count == int(raw['pt_att']) for count, raw in raw_counts)
    with pytest.raises(DBAPIError) as exc, session.begin_nested():
        session.execute(punts.__table__.update().values(punt_attempts=9))
    assert exc.value.orig.sqlstate == '42501'
    rollback = plan_rollback(session, inspect(session), result['batch_id'])
    apply_rollback(session, result['batch_id'], rollback['review_token'])
    assert [row['punt_attempts'] for row in repo.game(game.id)] == [0, None]
    filters = GameLogFilters(season=2024, season_type='REG', week=2)
    assert repo.logs(game.home_team_id, filters)[1][0]['punt_attempts'] == 0
