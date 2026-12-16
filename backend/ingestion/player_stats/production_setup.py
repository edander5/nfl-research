"""Restricted login checks and owner-authorized development provisioning."""
import json
import os
import secrets
import subprocess
from pathlib import Path

from sqlalchemy import URL

from app.db.roles import scram_verifier
from ingestion.player_stats import routine, storage
from ingestion.player_stats.routine_apply import PHASES, open_phase, outstanding_journals, writer_target
from offline import player_identity_development as development
from offline.player_identity_apply import private_json


SQL = Path(__file__).parent
PUBLISH = 'public.player_stats_publish_import(uuid,uuid,uuid,uuid,integer)'
IDENTITY_GRANTS = """
GRANT USAGE ON SCHEMA public TO {role};
GRANT SELECT (id, code, name) ON public.teams TO {role};
GRANT SELECT (provider, source_team_code, team_id) ON public.team_aliases TO {role};
GRANT SELECT (id, provider, source_game_id, season, season_type, week, home_team_id, away_team_id,
    scheduled_kickoff_utc, status, source_artifact_id, source_record_sha256, external_ids) ON public.games TO {role};
GRANT SELECT ON public.player_identity_export_v1, public.player_accepted_export_v1 TO {role};
GRANT SELECT (id, provider, artifact_path, sha256, provenance_notes) ON public.source_artifacts TO {role};
GRANT EXECUTE ON FUNCTION public.player_stats_check_artifact(uuid, text) TO {role};
GRANT INSERT (id, provider, artifact_path, sha256, byte_size, documented_source_url, license_url, attribution)
    ON public.source_artifacts TO {role};
GRANT INSERT (id) ON public.players TO {role};
GRANT INSERT (namespace, external_id, player_id, source_artifact_id, source_line, source_record_sha256,
    source_type, review_sha256, manifest_sha256, approval_sha256) ON public.player_identifiers TO {role};
"""


CREDENTIALS = {
    False: ('NFL_PLAYER_ROUTINE_API_PASSWORD', 'NFL_IDENTITY_DEV_WRITER_URL', 'NFL_PLAYER_STATS_DEV_WRITER_URL'),
    True: ('NFL_PLAYER_ROUTINE_PROD_API_PASSWORD', 'NFL_IDENTITY_PROD_WRITER_URL', 'NFL_PLAYER_STATS_PROD_WRITER_URL'),
}


def credentials_path(production):
    environment = 'production' if production else 'development'
    return Path.home() / '.config/nfl-research/player-update' / environment / 'credentials.json'


def load_credentials(production):
    path = credentials_path(production)
    keys = CREDENTIALS[production]
    credentials = {}
    if path.exists() or path.is_symlink():
        if (path.is_symlink() or not path.is_file() or path.stat().st_uid != os.geteuid()
                or path.stat().st_mode & 0o077):
            raise ValueError('private_player_credentials_file_required')
        credentials = json.loads(path.read_bytes())
        if (not isinstance(credentials, dict) or set(credentials) - set(keys)
                or any(not isinstance(value, str) or not value for value in credentials.values())):
            raise ValueError('invalid_player_credentials_file')
    credentials.update({key: os.environ[key] for key in keys if os.environ.get(key)})
    return credentials


def admin_sql(container, statements):
    result = subprocess.run(
        ['docker', 'exec', '-i', container, 'sh', '-ec',
         'test "$POSTGRES_DB" = nfl_research_dev; test -n "$POSTGRES_USER"; '
         'exec psql -X -w -q -v ON_ERROR_STOP=1 --single-transaction -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f -'],
        input=statements, text=True, capture_output=True, timeout=45, check=False,
    )
    if result.returncode:
        # SQL can contain password verifiers. Keep psql output private.
        raise ValueError('development_writer_provisioning_sql_failed')


def provision_sql(identity, statistics, missing):
    roles = ', '.join(f"'{role}'" for role in missing)
    create_roles = '\n'.join(
        f'CREATE ROLE {role} NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE '
        'NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 1; '
        f'GRANT CONNECT ON DATABASE nfl_research_dev TO {role};'
        for role in missing
    )
    identity_grants = IDENTITY_GRANTS.format(role=identity) if identity in missing else ''
    stats_grants = (SQL / 'writer-grants.sql').read_text().replace(':"writer"', statistics) if statistics in missing else ''
    allowed_publishers = ", ".join(
        f"to_regrole('{role}')" for role in ('nfl_player_stats_dev_writer', 'nfl_player_stats_prod_writer')
    )
    definition = (SQL / 'selection.sql').read_text()
    body = definition.split(' AS $$', 1)[1].split('$$;', 1)[0]
    install = definition.split('REVOKE ALL', 1)[0]
    return fr"""
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '15s';
SELECT pg_advisory_xact_lock(202426, 1);
DO $setup$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname IN ({roles})) THEN
        RAISE EXCEPTION 'Existing writer roles require operator review';
    END IF;
END
$setup$;
{create_roles}
SET LOCAL ROLE nfl_owner;
DO $setup$
BEGIN
    IF to_regprocedure('{PUBLISH}') IS NULL THEN
        EXECUTE $install${install}$install$;
        REVOKE ALL ON FUNCTION {PUBLISH} FROM PUBLIC, nfl_api, nfl_ingest;
    ELSIF NOT EXISTS (
        SELECT FROM pg_proc p JOIN pg_language l ON l.oid = p.prolang
        WHERE p.oid = '{PUBLISH}'::regprocedure AND p.proowner = 'nfl_owner'::regrole
          AND p.prosecdef AND p.proconfig = ARRAY['search_path=pg_catalog']
          AND p.prorettype = 'void'::regtype AND l.lanname = 'plpgsql' AND p.prosrc = $expected${body}$expected$
          AND p.proargnames = ARRAY['player', 'game', 'revision', 'batch', 'prior_generation']
          AND NOT EXISTS (SELECT FROM aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) acl
                          WHERE acl.grantee <> p.proowner AND (
                            acl.is_grantable OR NOT EXISTS (
                                SELECT FROM unnest(ARRAY[{allowed_publishers}]) AS roles(oid)
                                WHERE roles.oid = acl.grantee)))
    ) THEN
        RAISE EXCEPTION 'Existing player publishing function requires operator review';
    END IF;
END
$setup$;
{identity_grants}
{stats_grants}
RESET ROLE;
"""


def verify_writers(target, credentials, phases=PHASES):
    for phase in phases:
        with open_phase(target, phase, credentials=credentials) as (writer, api, endpoint):
            with api.begin() as connection:
                connection.exec_driver_sql('SET TRANSACTION READ ONLY')
                storage.database_guard(connection, endpoint, endpoint['verifier'])
            with writer.begin() as connection:
                connection.exec_driver_sql('SET TRANSACTION READ ONLY')
                if not connection.connection.driver_connection.pgconn.used_password:
                    raise ValueError('writer_password_authentication_required')
                storage.database_guard(connection, endpoint, endpoint['writer'], identity_writer=phase == 'identity')
                can_publish = connection.exec_driver_sql(
                    f"SELECT has_function_privilege('{PUBLISH}', 'EXECUTE')"
                ).scalar_one()
                if can_publish != (phase == 'statistics'):
                    raise ValueError('unexpected_player_publishing_privilege')


def check_writers(project):
    _, target = routine.selected_snapshot(routine.SEASONS, project)
    print(f"Player database schema {target['revision']}")
    if target['revision'] != development.ROUTINE_SCHEMA:
        raise ValueError('routine_schema_revision_required')
    verify_writers(target, load_credentials(project == development.PRODUCTION_PROJECT))
    print('Both restricted player writers and the API reader passed read-only checks.')


def provision_development(state):
    if outstanding_journals(state):
        raise ValueError('indeterminate_run_requires_recovery')
    _, target = routine.selected_snapshot(routine.SEASONS, development.PROJECT)
    development.require(target['revision'] == development.ROUTINE_SCHEMA, 'routine_schema_revision_required')
    development.verify_compose(target)
    path = credentials_path(False)
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if (path.parent.is_symlink() or path.parent.stat().st_uid != os.geteuid()
            or path.parent.stat().st_mode & 0o077):
        raise ValueError('private_development_credentials_directory_required')
    credentials = load_credentials(False)
    db = development.compose_container('db')
    api = development.compose_container('api')
    result = subprocess.run(
        ['docker', 'exec', api['Id'], 'python', '-c',
         'from app.core.config import Settings; print(Settings().db_password.get_secret_value(), end="")'],
        text=True, capture_output=True, timeout=10, check=True,
    )
    identity, statistics = (writer_target(target, phase)['writer'] for phase in PHASES)
    api_key, *writer_keys = CREDENTIALS[False]
    credentials[api_key] = result.stdout
    with open_phase(target, 'identity', writer=False, credentials=credentials) as (_, reader, endpoint):
        with reader.begin() as connection:
            connection.exec_driver_sql('SET TRANSACTION READ ONLY')
            storage.database_guard(connection, endpoint, endpoint['verifier'])
            existing = set(connection.exec_driver_sql(
                'SELECT rolname FROM pg_roles WHERE rolname IN (%s, %s)', (identity, statistics)
            ).scalars())
    present_phases = [phase for phase, role in zip(PHASES, (identity, statistics)) if role in existing]
    verify_writers(target, credentials, present_phases)
    missing = [role for role in (identity, statistics) if role not in existing]
    if not missing:
        print('Both restricted development player writers already exist and passed read-only checks.')
        return
    if input('Provision missing restricted development player writers? [y/N] ').strip().lower() not in ('y', 'yes'):
        raise ValueError('development_writer_provisioning_declined')
    statements = [provision_sql(identity, statistics, missing)]
    for role, key in zip((identity, statistics), writer_keys):
        if role not in missing:
            continue
        password = secrets.token_urlsafe(32)
        credentials[key] = URL.create('postgresql+psycopg', role, password, target['host'],
                                      target['port'], target['database']).render_as_string(hide_password=False)
        statements.append(f"ALTER ROLE {role} LOGIN PASSWORD '{scram_verifier(password)}';")
    pending = path.with_name('credentials.pending.json')
    if pending.exists() or pending.is_symlink():
        raise ValueError('development_writer_provisioning_needs_review')
    private_json(pending, credentials)
    admin_sql(db['Id'], '\n'.join(statements))
    pending.replace(path)
    verify_writers(target, credentials)
    print('Restricted development player logins provisioned and verified.')
