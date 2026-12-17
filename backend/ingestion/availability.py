"""Refresh current-season matchup context from the public nflverse releases."""
import csv
import gzip
import hashlib
import io
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.session import make_engine
from app.models import AvailabilitySnapshot, Game, SourceArtifact, TeamAlias, TeamAvailability
from ingestion.team_stats.source import MAX_BYTES, AcquisitionError, fetch, release_metadata

REPO = 'https://github.com/nflverse/nflverse-data'
METADATA = 'https://api.github.com/repos/nflverse/nflverse-data/releases/tags'
LICENSE = 'https://creativecommons.org/licenses/by/4.0/'
GSIS = re.compile(r'00-[0-9]{7}')
DEPTH_LIMIT = 160 * 1024 * 1024
UNITS = {'offense', 'defense', 'special_teams'}


def current_season(now):
    eastern = now.astimezone(ZoneInfo('America/New_York'))
    return eastern.year - (eastern.month < 3)


def sources(season):
    return {
        'depth': ('depth_charts', f'depth_charts_{season}.csv.gz', 'ESPN via nflverse'),
        'roster': ('weekly_rosters', f'roster_weekly_{season}.csv', 'NFL Shield via nflverse'),
        'injury': ('injuries', f'injuries_{season}.csv', 'NFL injury reports via nflverse'),
    }


def capture(season, get=fetch):
    payloads, artifacts = {}, {}
    for kind, (tag, filename, attribution) in sources(season).items():
        url = f'{REPO}/releases/download/{tag}/{filename}'
        metadata, error = release_metadata(f'{METADATA}/{tag}', url, get)
        if error or not metadata:
            raise AcquisitionError(f'{kind}_metadata_{error or "missing"}')
        data = get(url, limit=MAX_BYTES)
        digest = hashlib.sha256(data).hexdigest()
        publisher = metadata['digest']
        if len(data) != metadata['size'] or publisher != f'sha256:{digest}':
            raise AcquisitionError(f'{kind}_publisher_digest_or_size_mismatch')
        retrieved = datetime.now(timezone.utc)
        payloads[kind] = data
        artifacts[kind] = SourceArtifact(
            provider='nflverse', artifact_path=filename, sha256=digest, byte_size=len(data),
            documented_source_url=url, declared_source_url=url, source_revision=str(metadata['id']),
            publisher_sha256=digest, provider_published_at=datetime.fromisoformat(metadata['updated_at'].replace('Z', '+00:00')),
            retrieved_at=retrieved, origin_verified_at=retrieved, origin_status='VERIFIED',
            verification_method='github_release_asset_sha256', license_url=LICENSE, attribution=attribution,
        )
    return payloads, artifacts


def csv_rows(data, required):
    with io.TextIOWrapper(io.BytesIO(data), encoding='utf-8-sig', newline='') as handle:
        reader = csv.DictReader(handle, strict=True)
        fields = reader.fieldnames or []
        if len(fields) != len(set(fields)) or not required <= set(fields):
            raise ValueError('unexpected_nflverse_columns')
        for row in reader:
            if None in row or None in row.values():
                raise ValueError('malformed_nflverse_row')
            yield row


def optional(value):
    value = value.strip()
    return value if value and value != 'NA' else None


def gsis_id(value):
    return value if GSIS.fullmatch(value) else None


def unit_for(formation):
    if formation == 'Special Teams':
        return 'special_teams'
    if formation.startswith('Base ') and formation.endswith(' D'):
        return 'defense'
    if re.fullmatch(r'[0-9]+WR [0-9]+TE', formation):
        return 'offense'
    raise ValueError('unknown_depth_chart_formation')


def add_unique(index, key, item):
    prior = index.setdefault(key, item)
    if prior != item:
        raise ValueError('conflicting_nflverse_rows')


def parse_depth(data):
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as compressed:
        expanded = compressed.read(DEPTH_LIMIT + 1)
    if len(expanded) > DEPTH_LIMIT:
        raise ValueError('depth_chart_too_large')
    observed_at = None
    latest_rows = []
    required = {'dt', 'team', 'player_name', 'gsis_id', 'espn_id', 'pos_grp_id', 'pos_grp',
                'pos_id', 'pos_name', 'pos_abb', 'pos_slot', 'pos_rank'}
    times = {}
    for row in csv_rows(expanded, required):
        stamp = row['dt']
        if stamp not in times:
            timestamp = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
            if timestamp.utcoffset() is None:
                raise ValueError('depth_chart_timestamp_missing_timezone')
            times[stamp] = timestamp
        if observed_at is None or times[stamp] > observed_at:
            observed_at = times[stamp]
            latest_rows.clear()
        if times[stamp] == observed_at:
            latest_rows.append(row)
    latest = defaultdict(dict)
    for row in latest_rows:
        rank, slot = int(row['pos_rank']), int(row['pos_slot'])
        if rank < 1 or slot < 1 or not row['espn_id'].isdigit():
            raise ValueError('invalid_latest_depth_row')
        key = (row['pos_grp_id'], row['pos_id'], slot, rank)
        add_unique(latest[row['team']], key, dict(
            formation=row['pos_grp'], formation_id=row['pos_grp_id'],
            unit=unit_for(row['pos_grp']), position=row['pos_abb'], position_name=row['pos_name'],
            position_id=row['pos_id'], slot=slot, rank=rank, name=optional(row['player_name']) or 'Player name unavailable',
            gsis_id=gsis_id(row['gsis_id']), espn_id=row['espn_id'],
        ))
    if not latest:
        raise ValueError('empty_depth_charts')
    return observed_at, {team: [rows[key] for key in sorted(rows)] for team, rows in latest.items()}


def parse_weekly(data, season, kind):
    required = {'season', 'game_type', 'week', 'team', 'gsis_id'}
    injury = {'full_name', 'position', 'report_status', 'practice_status', 'report_primary_injury',
              'report_secondary_injury', 'practice_primary_injury', 'practice_secondary_injury'}
    required |= injury if kind == 'injury' else {'status'}
    result = defaultdict(lambda: defaultdict(dict))
    for row in csv_rows(data, required):
        if row['season'] != str(season):
            raise ValueError('wrong_nflverse_season')
        game_type, week = row['game_type'], int(row['week'])
        if game_type == 'PRE':
            continue
        if game_type not in {'REG', 'POST', 'WC', 'DIV', 'CON', 'SB'} or not 1 <= week <= 22:
            raise ValueError('invalid_nflverse_week')
        stage = 'REG' if game_type == 'REG' else 'POST'
        if (stage == 'REG' and week > 18) or (stage == 'POST' and week < 19):
            raise ValueError('invalid_nflverse_stage_week')
        key = gsis_id(row['gsis_id'])
        if key is None:
            continue
        if kind == 'injury':
            item = {field: optional(row[field]) for field in injury}
        else:
            item = {field: optional(row.get(field, '')) for field in ('status', 'status_description_abbr')}
        add_unique(result[row['team']][f'{stage}:{week}'], key, item)
    return result


def publish(session, season, observed_at, depth, roster, injuries, artifacts):
    # Serialize writers only. Readers see either the old or the new complete snapshot.
    session.execute(text('SELECT pg_advisory_xact_lock(202426, 7)'))
    aliases = dict(session.execute(select(TeamAlias.source_team_code, TeamAlias.team_id)
                                   .where(TeamAlias.provider == 'nflverse')).tuples().all())
    games = session.execute(select(Game.home_team_id, Game.away_team_id)
                            .where(Game.provider == 'nflverse', Game.season == season)).all()
    expected = {team for game in games for team in game}
    incoming = {aliases.get(team) for team in depth}
    if (len(expected) != 32 or incoming != expected or len(depth) != len(expected)
            or any({row['unit'] for row in rows} != UNITS for rows in depth.values())
            or not set(depth) <= roster.keys() or (set(roster) | set(injuries)) - aliases.keys()):
        raise ValueError('incomplete_or_unmapped_nflverse_teams')

    snapshot = session.get(AvailabilitySnapshot, season)
    if snapshot and observed_at < snapshot.depth_observed_at:
        raise ValueError('older_depth_chart_snapshot')
    artifact_ids = {}
    for kind, artifact in artifacts.items():
        field = f'{kind}_artifact_id'
        prior = session.get(SourceArtifact, getattr(snapshot, field)) if snapshot else None
        if prior and artifact.sha256 == prior.sha256:
            artifact_ids[field] = prior.id
            continue
        if prior and artifact.provider_published_at <= prior.provider_published_at:
            raise ValueError(f'older_or_conflicting_{kind}_release')
        session.add(artifact)
        session.flush()
        artifact_ids[field] = artifact.id

    if snapshot and all(getattr(snapshot, field) == key for field, key in artifact_ids.items()):
        # Rebuild the roster projection once from the verified asset when its
        # stored rows predate the specific reserve codes.
        saved_rosters = session.scalars(select(TeamAvailability.roster).where(TeamAvailability.season == season))
        if not any(not isinstance(player, dict) for team in saved_rosters
                   for week in team.values() for player in week.values()):
            return False
    values = dict(season=season, depth_observed_at=observed_at, updated_at=datetime.now(timezone.utc), **artifact_ids)
    snapshot_insert = insert(AvailabilitySnapshot).values(**values)
    session.execute(snapshot_insert.on_conflict_do_update(
        index_elements=['season'], set_={key: value for key, value in values.items() if key != 'season'},
    ))
    rows = [dict(season=season, team_id=aliases[team], depth=chart,
                 roster=roster[team], injuries=injuries.get(team, {})) for team, chart in sorted(depth.items())]
    team_insert = insert(TeamAvailability).values(rows)
    session.execute(team_insert.on_conflict_do_update(
        index_elements=['season', 'team_id'],
        set_={key: team_insert.excluded[key] for key in ('depth', 'roster', 'injuries')},
    ))
    return True


def refresh(engine, season, get=fetch):
    payloads, artifacts = capture(season, get)
    observed_at, depth = parse_depth(payloads['depth'])
    roster = parse_weekly(payloads['roster'], season, 'roster')
    injuries = parse_weekly(payloads['injury'], season, 'injury')
    with Session(engine) as session, session.begin():
        return publish(session, season, observed_at, depth, roster, injuries, artifacts)


def main():
    engine = None
    season = current_season(datetime.now(timezone.utc))
    try:
        settings = Settings()
        if (settings.db_user, settings.db_purpose) != ('nfl_ingest', 'runtime'):
            raise ValueError('restricted_ingest_role_required')
        engine = make_engine(settings)
        changed = refresh(engine, season)
    except (ValueError, SQLAlchemyError, OSError, EOFError, csv.Error) as exc:
        reason = str(exc) if type(exc) in (ValueError, AcquisitionError) and re.fullmatch(r'[a-z0-9_]+', str(exc)) else type(exc).__name__
        print(f'Depth charts and injuries refresh failed ({reason}). Previous data retained.', file=sys.stderr)
        return 2
    finally:
        if engine:
            engine.dispose()
    print(f'{season} nflverse depth charts, weekly rosters and injuries {"updated" if changed else "already current"}.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
