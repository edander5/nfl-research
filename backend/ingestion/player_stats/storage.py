"""Apply one reviewed batch and independently verify the result."""
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from sqlalchemy import insert, select, text

from app.models import PlayerGameStatRevision, PlayerGameStatSelectionEvent, PlayerStatsBatch
from ingestion.player_stats.approval import authorize, confirm
from ingestion.player_stats.planning import DATABASE, OPERATION, WRITES, require
from ingestion.validation import record_hash
from offline.player_identities import fingerprint, projected_snapshot, read_snapshot, serial
from offline.player_identity_apply import private_json
from offline.player_identity_development import COMPATIBLE_SCHEMAS, SCHEMA, verify_compose, verify_server


def database_guard(connection, endpoint, role, *, identity_writer=False):
    require(connection.dialect.name == 'postgresql', 'postgresql_required')
    require(connection.execute(text('SELECT current_database(), current_user, session_user')).one()
            == (endpoint['database'], role, role), 'disposable_database_role_required')
    verify_server(connection, endpoint)
    if not identity_writer:
        revisions = COMPATIBLE_SCHEMAS if endpoint['revision'] == SCHEMA else (endpoint['revision'],)
        require(connection.scalar(text('SELECT version_num FROM public.alembic_version'))
                in revisions, 'schema_revision_mismatch')
    if role == endpoint['writer'] or endpoint['database'] != DATABASE:
        require(connection.scalar(text("""
            SELECT (:is_test OR rolconnlimit = 1 OR NOT :is_writer)
                AND NOT (rolsuper OR rolinherit OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls)
                AND NOT EXISTS (SELECT FROM pg_auth_members WHERE member = r.oid)
                AND NOT has_schema_privilege(r.oid, 'public', 'CREATE')
                AND NOT has_database_privilege(r.oid, current_database(), 'CREATE')
                AND NOT EXISTS (SELECT FROM pg_shdepend d
                    WHERE d.refclassid = 'pg_authid'::regclass AND d.refobjid = r.oid AND d.deptype = 'o')
            FROM pg_roles r WHERE rolname = current_user
        """), {'is_test': endpoint['database'] == DATABASE, 'is_writer': role == endpoint['writer']})
                is True, 'restricted_database_role_required')
    if endpoint['database'] != DATABASE:
        # Reject effective DML through table, column, or PUBLIC grants.
        insert_tables = (['source_artifacts', 'players', 'player_identifiers'] if identity_writer
                         else ['source_artifacts', 'player_stats_batches', 'player_game_stat_revisions'])
        allowed = insert_tables if role == endpoint['writer'] else []
        require(connection.scalar(text("""
            SELECT NOT EXISTS (
                SELECT FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
                  AND (has_table_privilege(c.oid, 'DELETE, TRUNCATE, TRIGGER, REFERENCES')
                       OR has_any_column_privilege(c.oid, 'UPDATE, REFERENCES')
                       OR (NOT (c.relname = ANY(:allowed)) AND has_any_column_privilege(c.oid, 'INSERT')))
            )
        """), {'allowed': allowed}) is True, 'unexpected_development_dml_grants')
        if identity_writer:
            require(connection.scalar(text(
                "SELECT NOT has_column_privilege('public.players','display_name','INSERT') AND NOT coalesce("
                "has_function_privilege(to_regprocedure('public.player_stats_publish_import(uuid,uuid,uuid,uuid,integer)'), 'EXECUTE'), false)"
            )) is True, 'unexpected_identity_display_name_grant')
        if role == endpoint['verifier']:
            require(connection.scalar(text("""
                SELECT NOT has_column_privilege('public.player_game_stat_revisions',
                                                'raw_source_record', 'SELECT')
                   AND NOT coalesce(has_function_privilege(to_regprocedure(
                       'public.player_stats_publish_import(uuid,uuid,uuid,uuid,integer)'), 'EXECUTE'), false)
            """)) is True, 'unexpected_development_verifier_grants')



def write_rows(connection, plan, raw, batch_id, changes, approval_sha256):
    receipts = {source['file']: source for source in plan['sources'] if source['kind'] == 'stats_player'}
    artifacts = {}
    revisions, events, projected = [], [], []
    for entry in changes:
        row, change = entry['candidate'], entry['comparison']
        provenance = row['provenance']
        filename, line = provenance['source_file'], provenance['source_line']
        receipt, raw_row = receipts[filename], raw[filename, line]
        sha = receipt['sha256']
        require(sha == provenance['source_sha256'] and record_hash(raw_row) == provenance['source_record_sha256'],
                'revision_source_mismatch')
        artifact = artifacts.setdefault(sha, {
            'id': uuid4(), 'provider': 'nflverse', 'sha256': sha, 'byte_size': receipt['bytes'],
            'artifact_path': f'player-artifact://weekly/{sha}', 'documented_source_url': receipt['url'],
            'license_url': receipt['license_url'], 'attribution': receipt['attribution'],
        })
        player_id, game_id, team_id = map(UUID, (row['canonical_player_id'], row['game_id'], row['team_id']))
        revision_id = uuid4()
        previous = change['accepted_revision_id']
        generation = (change['acceptance_generation'] or 0) + 1
        revision = {
            'id': revision_id, 'player_id': player_id, 'game_id': game_id, 'team_id': team_id,
            'batch_id': batch_id, 'previous_revision_id': UUID(previous) if previous else None,
            'identity_namespace': 'gsis', 'source_player_id': provenance['source_player_id'],
            'source_artifact_id': artifact['id'], 'source_line': line,
            'source_record_sha256': provenance['source_record_sha256'], 'content_sha256': row['content_sha256'],
            'definition_version': row['definition_version'], 'raw_source_record': raw_row, **row['statistics'],
        }
        revisions.append(revision)
        events.append({
            'player_id': str(player_id), 'game_id': str(game_id), 'generation': generation,
            'batch_id': str(batch_id), 'kind': 'REPLACE' if previous else 'INSERT', 'actor': plan['target']['writer'],
            'before_revision_id': previous, 'after_revision_id': str(revision_id),
        })
        projected.append({
            'player_id': str(player_id), 'game_id': str(game_id), 'revision_id': str(revision_id),
            'generation': generation, 'team_id': str(team_id), 'context_valid': True,
            'definition_version': row['definition_version'], 'content_sha256': row['content_sha256'],
            **row['statistics'], 'source_artifact_id': str(artifact['id']), 'source_sha256': sha,
            'origin_status': 'DECLARED', 'documented_source_url': receipt['url'], 'source_revision': None,
            'license_url': receipt['license_url'], 'attribution': receipt['attribution'],
            'source_record_sha256': provenance['source_record_sha256'], 'source_line': line,
        })
    connection.execute(text("""
        INSERT INTO public.source_artifacts
            (id, provider, artifact_path, sha256, byte_size, documented_source_url, license_url, attribution)
        VALUES (:id, :provider, :artifact_path, :sha256, :byte_size, :documented_source_url, :license_url, :attribution)
    """), list(artifacts.values()))
    connection.execute(insert(PlayerStatsBatch).values(
        id=batch_id, kind='IMPORT', candidate_sha256=plan['candidate_sha256'],
        baseline_sha256=plan['canonical_snapshot_sha256'], review_token=plan['review_sha256'],
        evidence={'operation': OPERATION, 'approval_sha256': approval_sha256,
                  'manifest_sha256': plan['manifest_sha256'], 'cohort_sha256': plan['cohort_sha256'],
                  'accepted_baseline_sha256': plan['accepted_baseline_sha256'], 'counts': plan['counts'],
                  **{key: plan[key] for key in ('routine_version', 'publisher_receipts') if key in plan},
                  **({'allowlist_sha256': plan['allowlist_sha256']} if 'allowlist_sha256' in plan else {})},
    ))
    connection.execute(insert(PlayerGameStatRevision), revisions)
    publish = text("""
        SELECT public.player_stats_publish_import(
            :player_id, :game_id, :after_revision_id, :batch_id, :prior_generation)
    """)
    for event in events:
        connection.execute(publish, {**event, 'prior_generation': event['generation'] - 1})
    return projected, events


def verify_events(connection, batch_id, events):
    table = PlayerGameStatSelectionEvent.__table__
    actual = connection.execute(select(*(table.c[name] for name in events[0]))
                                .where(table.c.batch_id == batch_id)).mappings()

    def sort_key(event):
        return event['player_id'], event['game_id']

    require(sorted((serial(dict(row)) for row in actual), key=sort_key) == sorted(events, key=sort_key),
            'selection_audit_mismatch')


def verify_snapshot(api_engine, plan, expected=None):
    with api_engine.connect().execution_options(isolation_level='REPEATABLE READ') as connection:
        with connection.begin():
            connection.exec_driver_sql('SET TRANSACTION READ ONLY')
            connection.exec_driver_sql("SET LOCAL statement_timeout = '15s'")
            database_guard(connection, plan['target'], plan['target'].get('verifier', 'nfl_api'))
            actual = read_snapshot(connection, plan['seasons'])
            if expected is not None:
                require(actual == expected, 'post_commit_baseline_mismatch')
            else:
                require(actual['snapshot_sha256'] == plan['canonical_snapshot_sha256']
                        and fingerprint(actual['accepted_player_baseline']) == plan['accepted_baseline_sha256'],
                        'stale_api_baseline')
            return actual['snapshot_sha256']


def apply(writer_engine, api_engine, rebuild, plan, approval_path, approval_sha256, source_path, token, journal,
          *, database=DATABASE, provisioning_path=None):
    """Replay archived inputs under the schedule lock and consume one approved journal."""
    require(not journal.exists(), 'journal_exists_reconcile_before_retry')

    def check_approval():
        confirm(token, authorize(plan, approval_path, approval_sha256, source_path, journal,
                                 provisioning_path, database=database))

    return apply_statistics_review(writer_engine, api_engine, rebuild, plan, check_approval, approval_sha256, journal)


def apply_statistics_review(writer_engine, api_engine, rebuild, plan, check_authority, approval_sha256, journal):
    """Shared statistics transaction for a previously authorized review."""
    require(not journal.exists(), 'journal_exists_reconcile_before_retry')
    check_authority()
    endpoint = plan['target']
    if endpoint['database'] != DATABASE:
        verify_compose(endpoint)
    verify_snapshot(api_engine, plan)
    changes = [entry for entry in plan['cohort'] if entry['comparison']['action'] in WRITES]
    batch_id = uuid5(NAMESPACE_URL, f'nfl-research/{OPERATION}/{plan["review_sha256"]}')
    record = {key: plan[key] for key in (
        'operation', 'target', 'review_sha256', 'manifest_sha256', 'cohort_sha256',
        'canonical_snapshot_sha256', 'accepted_baseline_sha256', 'counts')}
    if 'allowlist_sha256' in plan:
        record['allowlist_sha256'] = plan['allowlist_sha256']
    record.update({key: plan[key] for key in ('routine_version', 'publisher_receipts', 'selection_sources', 'seasons') if key in plan})
    record.update(approval_sha256=approval_sha256, batch_id=str(batch_id) if changes else None)
    with writer_engine.connect().execution_options(isolation_level='READ COMMITTED') as connection:
        with connection.begin():
            connection.exec_driver_sql("SET LOCAL search_path = pg_catalog, public")
            connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
            connection.exec_driver_sql("SET LOCAL statement_timeout = '15s'")
            database_guard(connection, endpoint, endpoint['writer'])
            connection.execute(text('SELECT pg_advisory_xact_lock(202426, 1)'))
            live = projected_snapshot(connection, plan['seasons'])
            require(live['snapshot_sha256'] == plan['canonical_snapshot_sha256']
                    and fingerprint(live['accepted_player_baseline']) == plan['accepted_baseline_sha256'],
                    'stale_canonical_or_accepted_baseline')
            replay, raw = rebuild()
            require(replay == plan, 'review_changed')
            check_authority()
            journal.mkdir(mode=0o700)
            private_json(journal / 'pending.json', record)
            expected, events = live, []
            if changes:
                projected, events = write_rows(connection, plan, raw, batch_id, changes, approval_sha256)
                verify_events(connection, batch_id, events)
                pointers = {(row['player_id'], row['game_id']): row for row in live['accepted_player_baseline']}
                pointers.update({(row['player_id'], row['game_id']): row for row in projected})
                expected = {**live, 'accepted_player_baseline': [pointers[key] for key in sorted(pointers)]}
                expected.pop('snapshot_sha256')
                expected['snapshot_sha256'] = fingerprint(expected)
                require(projected_snapshot(connection, plan['seasons']) == expected,
                        'pre_commit_baseline_mismatch')
            check_authority()
            if plan.get('routine_version') == 2:
                private_json(journal / 'commit-intent.json', {
                    **record, 'outcome': 'applied' if changes else 'unchanged',
                    'verified_snapshot_sha256': expected['snapshot_sha256'], 'events': events,
                })
    verified = verify_snapshot(api_engine, plan, expected)
    if events:
        with writer_engine.begin() as connection:
            connection.exec_driver_sql('SET TRANSACTION READ ONLY')
            connection.exec_driver_sql("SET LOCAL statement_timeout = '15s'")
            database_guard(connection, endpoint, endpoint['writer'])
            verify_events(connection, batch_id, events)
    result = {**record, 'outcome': 'applied' if changes else 'unchanged',
              'verified_snapshot_sha256': verified, 'events': events}
    private_json(journal / 'verified.json', result)
    return result
