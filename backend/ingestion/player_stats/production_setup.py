"""Owner-authorized setup only. Routine player updates never call this module."""
import secrets
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import URL

from app.db.roles import scram_verifier
from ingestion.player_stats import storage
from ingestion.player_stats.routine_apply import PHASES, open_phase, writer_target
from offline import player_identity_development as development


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


def admin_sql(container, statements):
    result = subprocess.run(
        ['docker', 'exec', '-i', container, 'sh', '-ec',
         'test "$POSTGRES_DB" = nfl_research_dev; test -n "$POSTGRES_USER"; '
         'exec psql -X -w -q -v ON_ERROR_STOP=1 --single-transaction -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f -'],
        input=statements, text=True, capture_output=True, timeout=45, check=False,
    )
    if result.returncode:
        # SQL can contain password verifiers. Keep psql output private.
        raise ValueError('production_writer_setup_sql_failed')


def provision_sql(identity, statistics):
    roles = f"'{identity}', '{statistics}'"
    definition = (SQL / 'selection.sql').read_text()
    body = definition.split(' AS $$', 1)[1].split('$$;', 1)[0]
    return fr"""
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '15s';
SELECT pg_advisory_xact_lock(202426, 1);
DO $setup$
BEGIN
    IF EXISTS (SELECT FROM pg_stat_activity WHERE usename IN ({roles})) OR EXISTS (
        SELECT FROM pg_roles r WHERE rolname IN ({roles}) AND
            (rolsuper OR rolinherit OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls OR rolconnlimit <> 1
             OR EXISTS (SELECT FROM pg_auth_members WHERE member = r.oid OR roleid = r.oid)
             OR EXISTS (SELECT FROM pg_shdepend WHERE refclassid = 'pg_authid'::regclass AND refobjid = r.oid AND deptype = 'o'))
    ) THEN
        RAISE EXCEPTION 'Existing writer roles or sessions require operator review';
    END IF;
END
$setup$;
SELECT format('CREATE ROLE %I NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 1', name)
FROM unnest(ARRAY[{roles}]) AS entries(name) WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = name) \gexec
GRANT CONNECT ON DATABASE nfl_research_dev TO {identity}, {statistics};
SET LOCAL ROLE nfl_owner;
SELECT (to_regprocedure('{PUBLISH}') IS NULL) AS publisher_missing \gset
\if :publisher_missing
{definition}
\else
DO $setup$
BEGIN
    IF NOT EXISTS (
        SELECT FROM pg_proc p JOIN pg_language l ON l.oid = p.prolang
        WHERE p.oid = '{PUBLISH}'::regprocedure AND p.proowner = 'nfl_owner'::regrole
          AND p.prosecdef AND p.proconfig = ARRAY['search_path=pg_catalog']
          AND p.prorettype = 'void'::regtype AND l.lanname = 'plpgsql' AND p.prosrc = $expected${body}$expected$
          AND p.proargnames = ARRAY['player', 'game', 'revision', 'batch', 'prior_generation']
          AND NOT EXISTS (SELECT FROM aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) acl
                          WHERE acl.grantee NOT IN (p.proowner, '{statistics}'::regrole)
                             OR (acl.grantee <> p.proowner AND acl.is_grantable))
    ) THEN
        RAISE EXCEPTION 'Existing player publishing function requires operator review';
    END IF;
END
$setup$;
\endif
{IDENTITY_GRANTS.format(role=identity)}
{(SQL / 'writer-grants.sql').read_text().replace(':"writer"', statistics)}
RESET ROLE;
"""


def verify_writers(target, credentials):
    for phase in PHASES:
        with open_phase(target, phase, credentials=credentials) as (writer, api, endpoint):
            with api.begin() as connection:
                connection.exec_driver_sql('SET TRANSACTION READ ONLY')
                storage.database_guard(connection, endpoint, endpoint['verifier'])
            with writer.begin() as connection:
                connection.exec_driver_sql('SET TRANSACTION READ ONLY')
                if not connection.connection.driver_connection.pgconn.used_password:
                    raise ValueError('production_writer_password_authentication_required')
                storage.database_guard(connection, endpoint, endpoint['writer'], identity_writer=phase == 'identity')
                can_publish = connection.exec_driver_sql(
                    f"SELECT has_function_privilege('{PUBLISH}', 'EXECUTE')"
                ).scalar_one()
                if can_publish != (phase == 'statistics'):
                    raise ValueError('unexpected_production_publishing_privilege')


def configure_writers(target, deadline, save):
    project = development.PRODUCTION_PROJECT
    development.require(target['compose_project'] == project, 'production_target_required')
    db = development.compose_container('db', project=project)
    development.require(db['NetworkSettings']['Networks'][f'{project}_database']['IPAddress'] == target['host'],
                        'production_writer_endpoint_changed')
    api = development.compose_container('api', project=project)
    result = subprocess.run(
        ['docker', 'exec', api['Id'], 'python', '-c',
         'from app.core.config import Settings; print(Settings().db_password.get_secret_value(), end="")'],
        text=True, capture_output=True, timeout=10, check=True,
    )
    credentials = {'NFL_PLAYER_ROUTINE_PROD_API_PASSWORD': result.stdout}
    identity, statistics = (writer_target(target, phase)['writer'] for phase in PHASES)
    roles = {identity: 'NFL_IDENTITY_PROD_WRITER_URL', statistics: 'NFL_PLAYER_STATS_PROD_WRITER_URL'}
    trial_expiry = min(deadline, datetime.now(timezone.utc) + timedelta(minutes=5))
    statements = [provision_sql(identity, statistics)]
    for role, key in roles.items():
        password = secrets.token_urlsafe(32)
        credentials[key] = URL.create('postgresql+psycopg', role, password, target['host'],
                                      target['port'], target['database']).render_as_string(hide_password=False)
        statements.append(f"ALTER ROLE {role} LOGIN PASSWORD '{scram_verifier(password)}' "
                          f"VALID UNTIL '{trial_expiry.isoformat()}';")
    admin_sql(db['Id'], '\n'.join(statements))
    try:
        verify_writers(target, credentials)
        admin_sql(db['Id'], '\n'.join(f"ALTER ROLE {role} VALID UNTIL '{deadline.isoformat()}';" for role in roles))
        save(credentials)
    except BaseException:
        admin_sql(db['Id'], '\n'.join(f'ALTER ROLE {role} NOLOGIN PASSWORD NULL;' for role in roles))
        raise
