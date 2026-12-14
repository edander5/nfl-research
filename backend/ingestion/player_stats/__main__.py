"""Prepare and apply reviewed player statistics on explicitly supported PostgreSQL targets."""
import argparse
import json
import os
import subprocess
import sys
from contextlib import nullcontext
from functools import partial
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import SQLAlchemyError

from ingestion.player_stats.approval import authorize
from ingestion.player_stats.planning import DATABASE, TARGETS, build, require, target
from ingestion.player_stats.storage import apply, database_guard
from offline import player_identity_development as development
from offline.player_identity_apply import private_json
from offline.player_identity_runner import compose_transport


def check_development(host):
    endpoint = target(host, 5432, development.DATABASE)
    url = URL.create('postgresql+psycopg', 'nfl_api', os.environ['NFL_PLAYER_STATS_DEV_API_PASSWORD'],
                     endpoint['host'], endpoint['port'], development.DATABASE)
    with compose_transport(endpoint) as connect_args:
        engine = create_engine(url, hide_parameters=True, connect_args=connect_args)
        try:
            with engine.begin() as connection:
                connection.exec_driver_sql('SET TRANSACTION READ ONLY')
                connection.exec_driver_sql("SET LOCAL statement_timeout = '15s'")
                database_guard(connection, endpoint, endpoint['verifier'])
        finally:
            engine.dispose()


def input_args(parser):
    parser.add_argument('--stats', type=Path, action='append', required=True)
    for name in ('schedule', 'manifest', 'identities'):
        parser.add_argument(f'--{name}', type=Path, required=True)


    evidence = parser.add_mutually_exclusive_group(required=True)
    evidence.add_argument('--players', type=Path)
    evidence.add_argument('--weekly-only', action='store_true')
    parser.add_argument('--allowlist', type=Path)
    parser.add_argument('--allowlist-sha256')


def approval_args(parser):
    for name in ('review', 'approval', 'source-use', 'journal'):
        parser.add_argument(f'--{name}', type=Path, required=True)
    parser.add_argument('--approval-sha256', required=True)
    parser.add_argument('--provisioning', type=Path)


def builder(args, plan):
    return partial(build, args.stats, args.schedule, args.players, args.manifest, plan['manifest_sha256'],
                   args.identities, plan['identity_export_sha256'], plan['seasons'], plan['target'],
                   allowlist_path=args.allowlist, allowlist_sha256=args.allowlist_sha256,
                   weekly_only=args.weekly_only)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    prepare = commands.add_parser('prepare')
    input_args(prepare)
    prepare.add_argument('--target', choices=TARGETS, default=DATABASE)
    prepare.add_argument('--host', required=True)
    prepare.add_argument('--port', type=int, required=True)
    prepare.add_argument('--season', type=int, action='append', required=True)
    prepare.add_argument('--manifest-sha256', required=True)
    prepare.add_argument('--identity-sha256', required=True)
    prepare.add_argument('--output', type=Path, required=True)
    token_command = commands.add_parser('token')
    approval_args(token_command)
    token_command.add_argument('--target', choices=TARGETS, default=DATABASE)
    apply_command = commands.add_parser('apply')
    input_args(apply_command)
    approval_args(apply_command)
    apply_command.add_argument('--target', choices=TARGETS, default=DATABASE)
    apply_command.add_argument('--compose-transport', action='store_true')
    commands.add_parser('verify-dev').add_argument('--host', required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'verify-dev':
            check_development(args.host)
            print('Verified development PostgreSQL endpoint as nfl_api in a read-only transaction.')
            return 0
        if args.command == 'prepare':
            inputs = {
                'manifest_sha256': args.manifest_sha256, 'identity_export_sha256': args.identity_sha256,
                'seasons': args.season, 'target': target(args.host, args.port, args.target),
            }
            plan, _ = builder(args, inputs)()
            private_json(args.output, plan)
            print(plan['review_sha256'])
            return 1 if plan['blockers'] else 0
        plan = json.loads(args.review.read_bytes())
        journal = args.journal
        require(not journal.exists(), 'journal_exists_reconcile_before_retry')
        authority = (plan, args.approval, args.approval_sha256, args.source_use, journal, args.provisioning)
        # Pin the decision before using any endpoint or credential.
        expected = authorize(*authority, database=args.target)
        if args.command == 'token':
            print(expected)
            return 0
        require(args.allowlist_sha256 == plan.get('allowlist_sha256')
                and (args.allowlist is None) == (args.allowlist_sha256 is None)
                and args.weekly_only == (plan.get('identity_evidence_mode') == 'weekly_only'),
                'cohort_replay_arguments_mismatch')
        is_dev = args.target == development.DATABASE
        require(args.compose_transport == is_dev, 'compose_transport_required_for_development_only')
        endpoint = plan['target']
        prefix = 'NFL_PLAYER_STATS_DEV' if is_dev else 'NFL_PLAYER_STATS_TEST'
        url = make_url(os.environ[f'{prefix}_WRITER_URL'])
        require(url.drivername == 'postgresql+psycopg' and not url.query and
                (url.database, url.username, url.host, url.port) ==
                (args.target, endpoint['writer'], endpoint['host'], endpoint['port']), 'writer_url_target_mismatch')
        api_password = os.environ[f'{prefix}_API_PASSWORD']
        require(not is_dev or url.password and api_password and url.password != api_password,
                'independent_development_credentials_required')
        api_url = url.set(username='nfl_api', password=api_password)
        transport = compose_transport(endpoint) if is_dev else nullcontext({'connect_timeout': 5})
        with transport as connect_args:
            writer = create_engine(url, hide_parameters=True, connect_args=connect_args)
            api = create_engine(api_url, hide_parameters=True, connect_args=connect_args)
            try:
                result = apply(writer, api, builder(args, plan), plan, args.approval, args.approval_sha256,
                               args.source_use, sys.stdin.readline(128).rstrip('\r\n'), journal,
                               database=args.target, provisioning_path=args.provisioning)
            finally:
                writer.dispose()
                api.dispose()
        print(f"Verified {result['outcome']} in {args.target}.")
        return 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError, SQLAlchemyError, subprocess.SubprocessError):
        parser.exit(2, 'Player statistics operation rejected or unverified. Inspect any pending journal before retrying.\n')


if __name__ == '__main__':
    raise SystemExit(main())
