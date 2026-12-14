"""Read-only export of canonical schedule, player identities and accepted pointers."""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from sqlalchemy import select, text

from app.core.config import Settings
from app.db.session import make_engine
from app.models import Game, Team, TeamAlias
from app.models.player_stats import METRICS

BASELINE_COLUMNS = (
    'player_id', 'game_id', 'revision_id', 'generation', 'team_id',
    'definition_version', 'content_sha256', *METRICS, 'source_artifact_id',
    'source_sha256', 'origin_status', 'documented_source_url', 'source_revision',
    'license_url', 'attribution', 'source_record_sha256', 'source_line', 'context_valid',
)


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def serial(value):
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        if value.utcoffset() is None:
            raise ValueError('timezone_required')
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, dict):
        return {key:serial(item) for key,item in value.items()}
    return value


def snapshot(teams, aliases, games, seasons, *, player_mappings=None, accepted=None):
    payload = {'version':1, 'kind':'canonical_player_research_identities',
        'seasons':sorted(set(seasons)),
        'teams':sorted([serial(dict(r)) for r in teams], key=lambda r:r['id']),
        'aliases':sorted([serial(dict(r)) for r in aliases], key=lambda r:(r['provider'],r['source_team_code'])),
        'games':sorted([serial(dict(r)) for r in games], key=lambda r:(r['provider'],r['source_game_id'])),
        'player_identity_state':'not_implemented', 'player_mappings':[],
        'accepted_player_baseline_state':'not_implemented',
        'origin':{'kind':'postgres_read_only','role':'nfl_api','isolation':'REPEATABLE READ',
                  'transaction_read_only':True}}
    if player_mappings is not None and accepted is not None:
        payload.update(version=2, player_identity_state='projected',
                       accepted_player_baseline_state='projected',
                       player_mappings=sorted(
                           (serial(dict(row)) for row in player_mappings),
                           key=lambda row: (row['player_id'], row['namespace'] or '', row['external_id'] or ''),
                       ),
                       accepted_player_baseline=sorted(
                           (serial(dict(row)) for row in accepted),
                           key=lambda row: (row['player_id'], row['game_id']),
                       ))
    return {**payload, 'snapshot_sha256':fingerprint(payload)}


def read_snapshot(connection, seasons):
    """Caller owns an explicit PostgreSQL REPEATABLE READ / READ ONLY transaction."""
    if connection.dialect.name != 'postgresql':
        raise ValueError('postgresql_required')
    if connection.scalar(text('SHOW transaction_read_only')) != 'on':
        raise ValueError('read_only_transaction_required')
    if connection.scalar(text('SHOW transaction_isolation')) != 'repeatable read':
        raise ValueError('repeatable_read_required')
    if connection.scalar(text('SELECT current_user = session_user AND current_user = \'nfl_api\'')) is not True:
        raise ValueError('api_role_required')
    return projected_snapshot(connection, seasons)


def projected_snapshot(connection, seasons):
    """Read canonical content for the exporter or a lock-guarded baseline comparison."""
    player_schema, identities_view, accepted_view = connection.execute(text("""
        SELECT to_regclass('public.players'), to_regclass('public.player_identity_export_v1'),
               to_regclass('public.player_accepted_export_v1')
    """)).one()
    if any((player_schema, identities_view, accepted_view)) and not all(
            (player_schema, identities_view, accepted_view)):
        raise ValueError('player_export_projections_required')
    teams = connection.execute(select(Team.id,Team.code,Team.name)).mappings().all()
    aliases = connection.execute(select(TeamAlias.provider,TeamAlias.source_team_code,TeamAlias.team_id)).mappings().all()
    games = connection.execute(select(Game.id,Game.provider,Game.source_game_id,Game.season,Game.season_type,
        Game.week,Game.home_team_id,Game.away_team_id,Game.scheduled_kickoff_utc,Game.status,
        Game.source_artifact_id,Game.source_record_sha256,Game.external_ids).where(Game.season.in_(seasons))).mappings().all()
    if not player_schema:
        return snapshot(teams, aliases, games, seasons)
    mappings = connection.execute(text("""
        SELECT player_id, namespace, external_id FROM public.player_identity_export_v1
    """)).mappings().all()
    columns = ', '.join(f'p.{column}' for column in BASELINE_COLUMNS)
    accepted = connection.execute(text(f"""
        SELECT {columns} FROM public.player_accepted_export_v1 p
        JOIN public.games g ON g.id = p.game_id WHERE g.season = ANY(:seasons)
    """), {"seasons": list(seasons)}).mappings().all()
    return snapshot(teams, aliases, games, seasons, player_mappings=mappings, accepted=accepted)


def export(settings, seasons):
    if settings.db_purpose != 'runtime' or settings.db_user != 'nfl_api':
        raise ValueError('restricted_api_configuration_required')
    engine = make_engine(settings)
    try:
        with engine.connect().execution_options(isolation_level='REPEATABLE READ') as connection:
            with connection.begin():
                connection.exec_driver_sql('SET TRANSACTION READ ONLY')
                connection.exec_driver_sql("SET LOCAL statement_timeout = '15s'")
                return read_snapshot(connection,seasons)
    finally:
        engine.dispose()


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--season',action='append',required=True,type=int)
    parser.add_argument('--output',required=True,help='New JSON path, or - for stdout')
    args=parser.parse_args(argv)
    if any(not 1000<=year<=9999 for year in args.season):
        parser.error('Four-digit seasons required')
    if args.output!='-' and Path(args.output).exists():
        parser.error('Refusing to overwrite an export')
    try:
        result=export(Settings(),args.season)
        content=json.dumps(result,indent=2,sort_keys=True)+'\n'
        if args.output=='-':
            print(content,end='')
        else:
            with Path(args.output).open('x') as handle:
                handle.write(content)
        return 0
    except Exception:
        # Connection strings, credentials and driver parameters must not reach reports/logs.
        parser.exit(2,'Read-only identity export failed; check API-role connectivity and SELECT permissions. No grants or migrations were attempted.\n')


if __name__=='__main__':
    raise SystemExit(main())
