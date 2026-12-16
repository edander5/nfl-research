"""Apply reviewed registry-backed or weekly-only GSIS identities on explicitly supported PostgreSQL targets."""
import argparse
import hmac
import json
import os
import subprocess
import sys
from contextlib import nullcontext
from functools import partial
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from offline import player_identity_development as development
from offline.player_admission import GSIS_ID, WEEKLY_IDENTITY_FIELDS, fingerprint, pinned_json, plan
from offline.player_identities import projected_snapshot, read_snapshot
from offline.player_identity_runner import compose_transport

DATABASE = 'nfl_research_test'
WRITER = 'nfl_identity_test_writer'
OPERATION = 'player_identity_admission'
WRITE_VERSION = 2
WEEKLY_RIGHTS_FIELDS = sorted(('player_id', *WEEKLY_IDENTITY_FIELDS, 'season', 'season_type',
                              'week', 'game_id', 'team', 'opponent_team'))


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def approval_token(approval_sha256, review_sha256, write_proposal_sha256, *, database=DATABASE):
    return fingerprint({'operation': OPERATION, 'database': database,
                        'approval_sha256': approval_sha256, 'review_sha256': review_sha256,
                        'write_proposal_sha256': write_proposal_sha256})


def provenance_type(report):
    weekly = report.get('identity_evidence_mode') == 'weekly_only'
    registry = 'registry_extract' in report
    require(weekly != registry, 'explicit_admission_provenance_required')
    return 'weekly' if weekly else 'registry'


def write_proposal(report, *, database=DATABASE, writer=WRITER):
    """Describe the UUID-only write contract for a pinned review and target."""
    weekly_sha256 = sorted(source['sha256'] for source in report['sources']
                           if source['kind'] == 'stats_player')
    schedule_sha256, = (source['sha256'] for source in report['sources'] if source['kind'] == 'schedule')
    return {
        'version': WRITE_VERSION, 'operation': OPERATION, 'database': database, 'writer_role': writer,
        'schema_revision': '0004_player_identity_sources',
        'cohort_size': len(report['cohort']), 'seasons': report['seasons'],
        **{key: report[key] for key in ('review_sha256', 'manifest_sha256', 'allowlist_sha256',
                                        'identity_export_sha256', 'canonical_snapshot_sha256')},
        'identity_evidence_mode': report.get('identity_evidence_mode', 'registry_extract'),
        'weekly_source_sha256': weekly_sha256[0] if len(weekly_sha256) == 1 else weekly_sha256,
        'schedule_source_sha256': schedule_sha256,
        'evidence_contract': 'preserve_original_review_and_replay',
        'player_insert_columns': ['id'],
        'durable_source_identity_fields': ['player_id'],
        'journal_contains_source_labels_or_positions': False,
    }


def authorize(approval, report, *, database=DATABASE):
    require(approval.get('version') == WRITE_VERSION and approval.get('operation') == OPERATION
            and approval.get('database') == database
            and approval.get('review_sha256') == report.get('review_sha256'), 'approval_scope_mismatch')
    if database == development.DATABASE:
        proposal_sha256 = fingerprint(write_proposal(report, database=database, writer=development.WRITER))
        require(approval.get('write_proposal_sha256') == proposal_sha256, 'write_proposal_mismatch')
        return proposal_sha256
    for field in ('policy', 'source_rights'):
        decision = approval.get(field)
        require(isinstance(decision, dict) and decision.get('approved') is True
                and isinstance(decision.get('reference'), str) and decision['reference'].strip(),
                f'{field}_approval_required')
    weekly = provenance_type(report) == 'weekly'
    policy_scope = 'weekly_only_identity_admission' if weekly else 'registry_extract_identity_admission'
    rights_scope = ('private_weekly_identity_admission_and_retention' if weekly
                    else 'private_identity_admission_and_retention')
    require(approval['policy'].get('scope') == policy_scope, 'policy_scope_mismatch')
    rights = approval['source_rights']
    require(rights.get('scope') == rights_scope and rights.get('manifest_sha256') == report['manifest_sha256'],
            'source_rights_scope_mismatch')
    if weekly:
        fields = rights.get('fields')
        require(isinstance(fields, list) and all(isinstance(field, str) for field in fields)
                and sorted(fields) == WEEKLY_RIGHTS_FIELDS, 'weekly_field_rights_required')
    proposal_sha256 = fingerprint(write_proposal(report))
    require(approval.get('write_proposal_sha256') == proposal_sha256, 'write_proposal_mismatch')
    return proposal_sha256


def admission_evidence(report, entry, source_type, sources):
    if source_type == 'registry':
        evidence, = entry['registry_evidence']
        receipt = sources[evidence['source_file']]
        require(receipt['kind'] == 'players_gsis_extract', 'registry_source_receipt_required')
        original = report['registry_extract']['original_registry']
        return ({**receipt, **original}, evidence['original_source_line'],
                evidence['original_record_sha256'])
    # The planner sorts by source filename and record ordinal and binds every
    # corroborating row. Use its first row as the foreign-key provenance anchor.
    evidence = entry['weekly_evidence'][0]
    receipt = sources[evidence['source_file']]
    require(receipt['kind'] == 'stats_player' and receipt['sha256'] == evidence['source_sha256'],
            'weekly_source_receipt_required')
    return receipt, evidence['source_line'], evidence['source_record_sha256']


def private_json(path, value):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as handle:
        json.dump(value, handle, sort_keys=True, indent=2)
        handle.write('\n')
        handle.flush()
        os.fsync(handle.fileno())
    for directory in (path.parent, path.parent.parent):
        descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def verify(api_engine, seasons, expected, *, target=None):
    with api_engine.connect().execution_options(isolation_level='REPEATABLE READ') as connection:
        with connection.begin():
            connection.exec_driver_sql('SET TRANSACTION READ ONLY')
            connection.exec_driver_sql("SET LOCAL statement_timeout = '15s'")
            if target is None:
                require(connection.scalar(text('SELECT current_database()')) == DATABASE, 'database_guard')
            else:
                development.verify_api(connection, target)
            actual = read_snapshot(connection, seasons)
            require(actual == expected, 'post_commit_baseline_mismatch')
            return actual['snapshot_sha256']


def apply(writer_engine, api_engine, rebuild_plan, reviewed, approval_path, approval_sha256, token, journal,
          *, database=DATABASE):
    """Rebuild the plan under the shared lock and commit a single identity transaction."""
    require(not journal.exists(), 'journal_exists_reconcile_before_retry')
    require(database in (DATABASE, development.DATABASE), 'unsupported_database_target')
    review_sha256 = checked_review_digest(reviewed)
    approval_bytes = approval_path.read_bytes()
    approval = pinned_json(approval_bytes, approval_sha256, 'approval')
    proposal_sha256 = authorize(approval, reviewed, database=database)
    expected_token = approval_token(approval_sha256, review_sha256, proposal_sha256, database=database)
    require(isinstance(token, str) and hmac.compare_digest(token.encode(), expected_token.encode()),
            'approval_token_mismatch')
    require(reviewed.get('status') == 'review_only', 'unblocked_review_required')
    target = None
    writer = WRITER
    if database == development.DATABASE:
        target, _ = development.authorize(
            approval, reviewed, proposal_sha256, approval_path, journal, WEEKLY_RIGHTS_FIELDS)
        development.verify_compose(target)
        writer = development.WRITER
        with api_engine.begin() as connection:
            connection.exec_driver_sql('SET TRANSACTION READ ONLY')
            connection.exec_driver_sql("SET LOCAL statement_timeout = '15s'")
            development.verify_api(connection, target)

    def check_authority():
        require(approval_path.read_bytes() == approval_bytes, 'approval_changed')
        if target is not None:
            development.authorize(approval, reviewed, proposal_sha256, approval_path, journal, WEEKLY_RIGHTS_FIELDS)

    return apply_identity_review(
        writer_engine, api_engine, rebuild_plan, reviewed, check_authority, journal,
        database=database, writer=writer, target=target, proposal_sha256=proposal_sha256,
        approval_sha256=approval_sha256, evidence={'approval_records': approval['records']} if target else {},
    )


def apply_identity_review(writer_engine, api_engine, rebuild_plan, reviewed, check_authority, journal,
                          *, database, writer, target, proposal_sha256, approval_sha256, evidence, writer_guard=None):
    """Shared UUID-only admission transaction for a previously authorized review."""
    require(not journal.exists(), 'journal_exists_reconcile_before_retry')
    review_sha256 = checked_review_digest(reviewed)
    source_type = provenance_type(reviewed)
    with writer_engine.connect().execution_options(isolation_level='READ COMMITTED') as connection:
        with connection.begin():
            require(connection.dialect.name == 'postgresql', 'postgresql_required')
            require(connection.scalar(text("""
                SELECT current_database() = :database AND current_user = :writer
                   AND session_user = :writer
                   AND NOT EXISTS (SELECT FROM pg_roles WHERE rolname = current_user
                       AND (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls))
                   AND NOT EXISTS (SELECT FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.member
                       WHERE r.rolname = current_user)
            """), {'database': database, 'writer': writer}) is True, 'isolated_writer_required')
            if target is not None:
                development.verify_server(connection, target)
            if writer_guard is not None:
                writer_guard(connection)
            connection.exec_driver_sql("SET LOCAL search_path = pg_catalog, public")
            connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
            connection.exec_driver_sql("SET LOCAL statement_timeout = '15s'")
            connection.execute(text('SELECT pg_advisory_xact_lock(202426, 1)'))
            live = projected_snapshot(connection, reviewed['seasons'])
            require(live['snapshot_sha256'] == reviewed['canonical_snapshot_sha256'], 'stale_canonical_baseline')
            report = rebuild_plan()
            require(report == reviewed, 'review_changed')
            check_authority()
            entries = report['cohort']
            require(entries and all(entry['classification'] == 'new_eligible_for_review'
                    and entry['mapping_state'] == 'expected_absent' and not entry['quarantined']
                    and GSIS_ID.fullmatch(entry['gsis_id'])
                    and (bool(entry['weekly_evidence']) if source_type == 'weekly'
                         else len(entry['registry_evidence']) == 1)
                    for entry in entries), 'cohort_requires_all_new_unambiguous_identities')
            keys = [entry['gsis_id'] for entry in entries]
            require(keys == sorted(set(keys)) == report['proposed_gsis_ids'], 'inconsistent_review_cohort')
            require(not any(row['gsis_id'] in keys for row in report['weekly_quarantine']),
                    'selected_weekly_rows_quarantined')
            sources = {source['file']: source for source in report['sources']}
            mappings = [{'namespace': 'gsis', 'external_id': key, 'player_id': str(uuid4())} for key in keys]
            artifacts = {}
            evidence_rows = {}
            for entry in entries:
                receipt, line, row_hash = admission_evidence(report, entry, source_type, sources)
                sha = receipt['sha256']
                if sha not in artifacts:
                    artifacts[sha] = {'id': str(uuid4()), 'sha': sha, 'size': receipt['bytes'],
                                      'path': f'player-artifact://{source_type}/{sha}', 'url': receipt['url'],
                                      'license': receipt['license_url'], 'credit': receipt['attribution']}
                evidence_rows[entry['gsis_id']] = {'artifact': artifacts[sha]['id'], 'line': line,
                                                   'row_hash': row_hash}
            record = {'operation': OPERATION, 'database': database, 'review_sha256': review_sha256,
                      'write_proposal_sha256': proposal_sha256,
                      'approval_sha256': approval_sha256, 'manifest_sha256': report['manifest_sha256'],
                      'allowlist_sha256': report['allowlist_sha256'],
                      'baseline_sha256': live['snapshot_sha256'], 'source_type': source_type,
                      'mappings': mappings, 'artifacts': list(artifacts.values()), 'source_rows': evidence_rows}
            if target is not None:
                record.update(target=target, **evidence)
            journal.mkdir(mode=0o700)
            private_json(journal / 'pending.json', record)
            connection.execute(text("""
                INSERT INTO public.source_artifacts
                    (id, provider, artifact_path, sha256, byte_size, documented_source_url, license_url, attribution)
                VALUES (:id, 'nflverse', :path, :sha, :size, :url, :license, :credit)
            """), list(artifacts.values()))
            for mapping in mappings:
                row_evidence = evidence_rows[mapping['external_id']]
                connection.execute(text("""
                    INSERT INTO public.players (id) VALUES (:player_id)
                """), {'player_id': mapping['player_id']})
                connection.execute(text("""
                    INSERT INTO public.player_identifiers
                        (namespace, external_id, player_id, source_artifact_id, source_line, source_record_sha256,
                         source_type, review_sha256, manifest_sha256, approval_sha256)
                    VALUES (:namespace, :external_id, :player_id, :artifact, :line, :row_hash,
                            :source_type, :review_sha256, :manifest_sha256, :approval_sha256)
                """), {**mapping, **row_evidence, 'source_type': source_type, 'review_sha256': review_sha256,
                       'manifest_sha256': report['manifest_sha256'], 'approval_sha256': approval_sha256})
            expected = {**live, 'player_mappings': sorted(
                [*live['player_mappings'], *mappings],
                key=lambda row: (row['player_id'], row['namespace'] or '', row['external_id'] or ''))}
            expected.pop('snapshot_sha256')
            expected['snapshot_sha256'] = fingerprint(expected)
            check_authority()
            if evidence.get('routine_version') == 2:
                private_json(journal / 'commit-intent.json', {
                    **record, 'verified_snapshot_sha256': expected['snapshot_sha256'],
                })
    verified_sha256 = verify(api_engine, reviewed['seasons'], expected, target=target)
    private_json(journal / 'verified.json', {**record, 'verified_snapshot_sha256': verified_sha256})
    return mappings


def checked_review_digest(reviewed):
    digest = fingerprint({key: value for key, value in reviewed.items() if key != 'review_sha256'})
    require(reviewed.get('review_sha256') == digest, 'invalid_review_digest')
    return digest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('token', 'apply'))
    parser.add_argument('--target', choices=(DATABASE, development.DATABASE), default=DATABASE)
    for name in ('review', 'approval'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--approval-sha256', required=True)
    for name in ('schedule', 'players', 'manifest', 'identities', 'allowlist', 'journal'):
        parser.add_argument('--' + name, type=Path)
    parser.add_argument('--stats', type=Path, action='append')
    parser.add_argument('--registry-source-sha256')
    parser.add_argument('--weekly-only', action='store_true')
    parser.add_argument('--compose-transport', action='store_true')
    args = parser.parse_args(argv)
    try:
        reviewed = json.loads(args.review.read_bytes())
        approval = pinned_json(args.approval.read_bytes(), args.approval_sha256, 'approval')
        review_sha256 = checked_review_digest(reviewed)
        proposal_sha256 = authorize(approval, reviewed, database=args.target)
        is_dev = args.target == development.DATABASE
        require(not args.compose_transport or is_dev and args.action == 'apply', 'compose_transport_requires_dev_apply')
        if is_dev:
            target, _ = development.authorize(
                approval, reviewed, proposal_sha256, args.approval, args.journal, WEEKLY_RIGHTS_FIELDS)
        if args.action == 'token':
            print(approval_token(args.approval_sha256, review_sha256, proposal_sha256, database=args.target))
            return 0
        require(all((args.stats, args.schedule, args.manifest, args.identities,
                     args.allowlist, args.journal)), 'apply_inputs_required')
        require(args.weekly_only == (provenance_type(reviewed) == 'weekly'), 'apply_mode_mismatch')
        prefix = 'NFL_IDENTITY_DEV' if is_dev else 'NFL_IDENTITY_TEST'
        writer_url = make_url(os.environ[f'{prefix}_WRITER_URL'])
        require(writer_url.database == args.target and writer_url.username == (development.WRITER if is_dev else WRITER)
                and writer_url.get_backend_name() == 'postgresql' and not writer_url.query,
                'isolated_writer_required')
        if is_dev:
            require((writer_url.host, writer_url.port) == (target['host'], target['port']),
                    'development_url_endpoint_mismatch')
        api_url = writer_url.set(username='nfl_api', password=os.environ[f'{prefix}_API_PASSWORD'])
        transport = compose_transport(target) if args.compose_transport else nullcontext({})
        with transport as connect_args:
            writer = create_engine(writer_url, hide_parameters=True, connect_args=connect_args)
            api = create_engine(api_url, hide_parameters=True, connect_args=connect_args)
            try:
                rebuild = partial(plan, args.stats, args.schedule, args.players, args.manifest,
                                  reviewed['manifest_sha256'], args.identities, reviewed['identity_export_sha256'],
                                  args.allowlist, seasons=reviewed['seasons'],
                                  registry_source_sha256=args.registry_source_sha256, weekly_only=args.weekly_only)
                token = sys.stdin.readline(128).rstrip('\r\n')
                mappings = apply(writer, api, rebuild, reviewed, args.approval, args.approval_sha256,
                                 token, args.journal, database=args.target)
            finally:
                writer.dispose()
                api.dispose()
    except (OSError, ValueError, KeyError, TypeError, AttributeError, SQLAlchemyError, subprocess.SubprocessError):
        parser.exit(2, 'Identity apply rejected or unverified. Inspect any pending journal and read-only export before retrying.\n')
    print(f'Verified {len(mappings)} identity mappings in {args.target}.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
