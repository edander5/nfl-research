import csv
import gzip
import io
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.availability import team_view
from app.core.config import Settings
from app.db.session import get_session
from app.main import create_app
from app.repositories.schedule import ScheduleRepository
from ingestion.availability import current_season, parse_depth, parse_weekly

DEPTH = dict(dt='2026-12-17T17:01:04Z', team='AAA', player_name='Synthetic Starter',
             gsis_id='00-9999999', espn_id='9901', pos_grp_id='21', pos_grp='3WR 1TE',
             pos_id='5', pos_name='Wide Receiver', pos_abb='WR', pos_slot='1', pos_rank='1')

INJURY = dict(season='2026', game_type='REG', week='15', team='AAA', gsis_id='00-9999999',
              full_name='Synthetic Starter', position='WR', report_status='Questionable',
              practice_status='Limited Participation in Practice', report_primary_injury='Knee',
              report_secondary_injury='', practice_primary_injury='Knee', practice_secondary_injury='')


def csv_bytes(rows):
    file = io.StringIO()
    writer = csv.DictWriter(file, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return file.getvalue().encode()


def test_latest_depth_retains_slots_and_deduplicates_exact_repeats():
    old = dict(DEPTH, dt='2026-12-16T17:01:04Z', pos_grp='Discarded old formation')
    backup = dict(DEPTH, pos_rank='2', player_name='Synthetic Backup', espn_id='9902', gsis_id='NA')
    another_slot = dict(DEPTH, pos_slot='2', player_name='')
    observed, by_team = parse_depth(gzip.compress(csv_bytes([old, DEPTH, DEPTH, backup, another_slot])))
    assert observed.day == 17
    assert [(row['slot'], row['rank'], row['gsis_id']) for row in by_team['AAA']] == [
        (1, 1, '00-9999999'), (1, 2, None), (2, 1, '00-9999999'),
    ]
    assert by_team['AAA'][2]['name'] == 'Player name unavailable'
    with pytest.raises(ValueError, match='conflicting_nflverse_rows'):
        parse_depth(gzip.compress(csv_bytes([DEPTH, dict(DEPTH, player_name='Different player')])))


def test_player_status_is_week_specific_and_backup_retains_unknown():
    day_before = dict(INJURY, week='14', report_status='Out')
    unavailable_backup = dict(INJURY, gsis_id='00-9999998', full_name='Unavailable backup', report_status='Out')
    injuries = parse_weekly(csv_bytes([day_before, INJURY, INJURY, unavailable_backup]), 2026, 'injury')
    backups = [
        dict(DEPTH, pos_rank='2', player_name='Unavailable backup', espn_id='9902', gsis_id='00-9999998'),
        dict(DEPTH, pos_rank='3', player_name='Potential backup', espn_id='9903', gsis_id='00-9999997'),
    ]
    _, charts = parse_depth(gzip.compress(csv_bytes([DEPTH, *backups, dict(DEPTH, pos_slot='2')])))
    result = team_view(SimpleNamespace(team_id=uuid4(), injuries=injuries['AAA'],
                                       roster={'REG:15': {'00-9999997': 'ACT'}}, depth=charts['AAA']), 'REG:15')
    assert result.starter_summary.questionable == 1
    assert result.starter_summary.unavailable == 0
    starter, unavailable, replacement = result.slots[0].players
    assert starter.injuries == ['Knee']
    assert starter.practice_status == 'Limited Participation in Practice'
    assert unavailable.unavailable and not unavailable.potential_replacement
    assert replacement.potential_replacement
    assert replacement.designation == 'Unknown'
    assert replacement.roster_status == 'ACT'


@pytest.mark.parametrize(('code', 'on_ir'), [
    ('R01', True), ('R48', True), ('R04', False), ('R05', False), ('R40', False), ('', False),
])
def test_only_injured_reserve_roster_subtypes_set_ir(code, on_ir):
    roster = parse_weekly(csv_bytes([
        dict(season='2026', game_type='REG', week='15', team='AAA', gsis_id='00-9999999',
             status='RES', status_description_abbr=code),
        dict(season='2026', game_type='REG', week='14', team='AAA', gsis_id='00-9999999',
             status='RES', status_description_abbr='R01'),
    ]), 2026, 'roster')
    _, charts = parse_depth(gzip.compress(csv_bytes([DEPTH])))
    injuries = parse_weekly(csv_bytes([dict(INJURY, report_status='')]), 2026, 'injury')
    data = SimpleNamespace(team_id=uuid4(), injuries=injuries['AAA'], roster=roster['AAA'], depth=charts['AAA'])
    player = team_view(data, 'REG:15').slots[0].players[0]
    assert player.injured_reserve is on_ir
    assert player.designation == 'Unknown'
    assert player.practice_status == 'Limited Participation in Practice'
    assert player.roster_status == 'RES'
    assert player.unavailable

    data.roster = {'REG:15': {'00-9999999': 'RES'}}
    legacy_player = team_view(data, 'REG:15').slots[0].players[0]
    assert legacy_player.roster_status == 'RES'
    assert legacy_player.unavailable
    assert not legacy_player.injured_reserve


def test_availability_http_states_without_historical_reconstruction(monkeypatch):
    now = datetime.now(timezone.utc)
    game_id = uuid4()
    kickoff = now - timedelta(minutes=1)
    game = SimpleNamespace(scheduled_kickoff_utc=kickoff, status='UNKNOWN', season=2026,
                           home_team_id=uuid4(), away_team_id=uuid4())
    monkeypatch.setattr(ScheduleRepository, 'game', lambda _self, key: game if key == game_id else None)
    app = create_app(Settings(db_host='localhost', db_name='synthetic', db_user='nfl_api',
                              db_password='synthetic-password'))
    app.dependency_overrides[get_session] = lambda: SimpleNamespace(execute=lambda _: SimpleNamespace(all=lambda: []))
    path = f'/api/games/{game_id}/availability'
    with TestClient(app) as client:
        assert client.get(path).json()['state'] == 'past_game'
        game.scheduled_kickoff_utc = None
        assert client.get(path).json()['state'] == 'unknown_kickoff'
        game.scheduled_kickoff_utc = now + timedelta(minutes=1)
        assert client.get(path).json()['state'] == 'no_snapshot'
        assert client.get(f'/api/games/{uuid4()}/availability').status_code == 404
        assert client.get(path + '?week=14').status_code == 422


def test_current_season_includes_following_january():
    assert current_season(datetime(2027, 1, 6, tzinfo=timezone.utc)) == 2026
    assert current_season(datetime(2027, 9, 6, tzinfo=timezone.utc)) == 2027


def test_snapshot_publish_is_atomic_and_idempotent(db_session, synthetic_game):
    from sqlalchemy import func, select

    from app.models import AvailabilitySnapshot, Game, SourceArtifact, Team, TeamAlias, TeamAvailability
    from ingestion.availability import publish

    season = 2026
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    template = synthetic_game()
    source = SourceArtifact(provider='nflverse', artifact_path='fixture-schedule.csv', sha256='1' * 64, byte_size=1)
    teams = [Team(code=f'Z{chr(65 + i // 26)}{chr(65 + i % 26)}', name=f'Synthetic Team {i}') for i in range(32)]
    db_session.add_all([source, *teams])
    db_session.flush()
    db_session.add_all([TeamAlias(provider='nflverse', source_team_code=team.code, team_id=team.id) for team in teams])
    db_session.add_all([Game(
        provider='nflverse', source_game_id=f'fixture-availability-{i}', season=season, season_type='REG',
        game_type='REG', week=15, home_team_id=home.id, away_team_id=away.id,
        source_home_team=home.code, source_away_team=away.code, source_artifact_id=source.id,
        source_record_sha256=template.source_record_sha256,
    ) for i, (home, away) in enumerate(zip(teams[::2], teams[1::2]))])
    db_session.flush()

    depth = {team.code: [dict(unit=unit) for unit in ('offense', 'defense', 'special_teams')] for team in teams}
    legacy_roster = {team.code: {'REG:15': {'00-9999999': 'RES'}} for team in teams}
    roster = {team.code: {'REG:15': {'00-9999999': {'status': 'RES', 'status_description_abbr': 'R01'}}}
              for team in teams}

    def artifacts(depth_digest='a', injury_digest='c', injury_date=now):
        return {
            kind: SourceArtifact(provider='nflverse', artifact_path=f'{kind}.csv', sha256=digest * 64,
                                 byte_size=1, provider_published_at=date)
            for kind, digest, date in (
                ('depth', depth_digest, now + timedelta(minutes=1) if depth_digest != 'a' else now),
                ('roster', 'b', now), ('injury', injury_digest, injury_date),
            )
        }

    assert publish(db_session, season, now, depth, legacy_roster, {}, artifacts())
    db_session.expire_all()
    accepted = db_session.get(AvailabilitySnapshot, season)
    artifact_ids = (accepted.depth_artifact_id, accepted.roster_artifact_id, accepted.injury_artifact_id)
    assert publish(db_session, season, now, depth, roster, {}, artifacts())
    db_session.expire_all()
    accepted = db_session.get(AvailabilitySnapshot, season)
    assert (accepted.depth_artifact_id, accepted.roster_artifact_id, accepted.injury_artifact_id) == artifact_ids
    assert db_session.get(TeamAvailability, (season, teams[0].id)).roster == roster[teams[0].code]
    prior = (accepted.depth_artifact_id, accepted.injury_artifact_id, accepted.updated_at)
    assert not publish(db_session, season, now, depth, roster, {}, artifacts())
    with pytest.raises(ValueError, match='older_or_conflicting_injury_release'), db_session.begin_nested():
        publish(db_session, season, now, depth, roster, {}, artifacts('d', 'e', now - timedelta(hours=1)))

    db_session.expire_all()
    accepted = db_session.get(AvailabilitySnapshot, season)
    assert (accepted.depth_artifact_id, accepted.injury_artifact_id, accepted.updated_at) == prior
    assert db_session.scalar(select(func.count()).select_from(TeamAvailability)) == 32
    assert not db_session.scalar(select(func.count()).select_from(SourceArtifact).where(SourceArtifact.sha256 == 'd' * 64))
