"""Read-only canonical schedule export; no player schema or accepted-player writes."""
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


def snapshot(teams, aliases, games, seasons):
    payload = {'version':1, 'kind':'canonical_player_research_identities',
        'seasons':sorted(set(seasons)),
        'teams':sorted([serial(dict(r)) for r in teams], key=lambda r:r['id']),
        'aliases':sorted([serial(dict(r)) for r in aliases], key=lambda r:(r['provider'],r['source_team_code'])),
        'games':sorted([serial(dict(r)) for r in games], key=lambda r:(r['provider'],r['source_game_id'])),
        'player_identity_state':'not_implemented', 'player_mappings':[],
        'accepted_player_baseline_state':'not_implemented',
        'origin':{'kind':'postgres_read_only','role':'nfl_api','isolation':'REPEATABLE READ',
                  'transaction_read_only':True}}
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
    # Refuse to pretend a newly installed player schema is still absent/understood.
    existing = connection.execute(text("SELECT to_regclass('public.players'), to_regclass('public.player_provider_ids'), to_regclass('public.player_game_stat_revisions')")).one()
    if any(existing):
        raise ValueError('player_schema_adapter_review_required')
    teams = connection.execute(select(Team.id,Team.code,Team.name)).mappings().all()
    aliases = connection.execute(select(TeamAlias.provider,TeamAlias.source_team_code,TeamAlias.team_id)).mappings().all()
    games = connection.execute(select(Game.id,Game.provider,Game.source_game_id,Game.season,Game.season_type,
        Game.week,Game.home_team_id,Game.away_team_id,Game.scheduled_kickoff_utc,Game.status,
        Game.source_artifact_id,Game.source_record_sha256,Game.external_ids).where(Game.season.in_(seasons))).mappings().all()
    return snapshot(teams,aliases,games,seasons)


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
