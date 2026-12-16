"""Development target and independently pinned owner decisions for identity apply."""
import ipaddress
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import text

from offline.player_admission import SHA256, pinned_json

DATABASE = 'nfl_research_dev'
WRITER = 'nfl_identity_dev_writer'
PROJECT = 'nfl-research-dev'
PRODUCTION_PROJECT = 'nfl-research-prod'
PRODUCTION_WRITER = 'nfl_identity_prod_writer'
ENVIRONMENT = 'development'
SCHEMA = '0004_player_identity_sources'
# Keep approval evidence pinned to the identity schema when the live revision is additive.
ROUTINE_SCHEMA = '0006_player_routine_review'
COMPATIBLE_SCHEMAS = (SCHEMA, '0005_team_punts', ROUTINE_SCHEMA)
COHORT_SHA256 = '0160fc7698b3036c56ccce730e6ef9496a04fa80635d23f8e817db88286e9e61'
PROPOSAL_SHA256 = '22133d2bb368550e556fdc62d1bfc42490614f25b50266586550722f8299ce79'
SCOPES = {
    'policy': 'weekly_only_identity_admission',
    'source_rights': 'private_weekly_identity_admission_and_retention',
    'provisioning': 'player_identity_writer_provisioning',
    'admission': 'player_identity_admission',
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def approved_window(record):
    start, end = (datetime.strptime(record[key], '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
                  for key in ('valid_from', 'expires_at'))
    require(start <= datetime.now(timezone.utc) < end, 'development_approval_outside_window')
    return start, end


def authorize(approval, report, proposal_sha256, approval_path, journal, rights_fields):
    require(report.get('review_sha256') == COHORT_SHA256 and proposal_sha256 == PROPOSAL_SHA256
            and report.get('identity_evidence_mode') == 'weekly_only', 'development_cohort_not_approved')
    target = approval['target']
    require(target == {'database': DATABASE, 'compose_project': PROJECT, 'environment': ENVIRONMENT,
                       'role': WRITER, 'host': target.get('host'), 'port': 5432},
            'development_target_mismatch')
    address = ipaddress.ip_address(target['host'])
    require(address.version == 4 and str(address) == target['host'] and address.is_private
            and not (address.is_loopback or address.is_unspecified or address.is_link_local
                     or address.is_multicast or address.is_reserved), 'development_private_address_required')
    pins = approval['records']
    require(set(pins) == set(SCOPES) and all(isinstance(pin, str) and SHA256.fullmatch(pin)
                                           for pin in pins.values())
            and len(set(pins.values())) == len(SCOPES), 'development_record_pins_required')
    binding = {key: report[key] for key in ('review_sha256', 'manifest_sha256', 'allowlist_sha256',
                                            'identity_export_sha256', 'canonical_snapshot_sha256')}
    binding.update(write_proposal_sha256=proposal_sha256, target=target)
    records = {}
    windows = {}
    for name, scope in SCOPES.items():
        path = approval_path.with_name(f'{name}.json')
        record = pinned_json(path.read_bytes(), pins[name], name)
        require(record.get('version') == 1 and record.get('scope') == scope
                and record.get('approved') is True and record.get('binding') == binding
                and all(isinstance(record.get(key), str) and record[key].strip()
                        for key in ('approver', 'reference')), f'development_{name}_approval_invalid')
        windows[name] = approved_window(record)
        records[name] = record

    policy = records['policy']
    require(policy.get('accepts_single_source_risk') is True
            and policy.get('cohort_size') == len(report['cohort']), 'development_policy_cohort_mismatch')
    rights = records['source_rights']
    require(rights.get('review_fields') == rights_fields
            and rights.get('durable_identity_fields') == ['player_id']
            and rights.get('source_sha256') == {source['file']: source['sha256'] for source in report['sources']}
            and all(isinstance(rights.get(key), str) and rights[key].strip()
                    for key in ('rights_basis', 'archive_scope')), 'development_source_rights_invalid')
    provisioning = records['provisioning']
    require(provisioning.get('schema_revision') == SCHEMA
            and provisioning.get('accepts_direct_inserts') is True, 'development_provisioning_invalid')
    admission = records['admission']
    require(admission.get('cohort_size') == len(report['cohort'])
            and admission.get('prior_records') == {name: pins[name] for name in pins if name != 'admission'}
            and windows['provisioning'][0] <= windows['admission'][0]
            and windows['admission'][1] <= windows['provisioning'][1],
            'development_admission_invalid')
    approved_journal = Path(admission['journal'])
    require(approved_journal.is_absolute() and approved_journal == approved_journal.resolve()
            and journal is not None and journal.resolve() == approved_journal, 'development_journal_mismatch')
    return target, (max(start for start, _ in windows.values()), min(end for _, end in windows.values()))


def compose_container(service, *, project=PROJECT):
    """Resolve a unique healthy service on the selected private database network."""
    def docker(*args):
        return subprocess.run(['docker', *args], check=True, capture_output=True, text=True, timeout=10).stdout

    require(project in (PROJECT, PRODUCTION_PROJECT), 'unsupported_compose_project')
    if project == PRODUCTION_PROJECT:
        root = Path(__file__).resolve().parents[2]
        env = os.environ.copy()
        for name in ('POSTGRES_DB', 'POSTGRES_USER', 'POSTGRES_PASSWORD', 'API_DB_PASSWORD', 'INGEST_DB_PASSWORD'):
            env.pop(name, None)
        ids = subprocess.run(
            ['docker', 'compose', '--project-name', project, '--env-file', '.env.production',
             '-f', 'compose.yaml', '-f', 'compose.production.yaml', 'ps', '-q', service],
            cwd=root, env=env, check=True, capture_output=True, text=True, timeout=10,
        ).stdout.splitlines()
    else:
        ids = docker('ps', '--filter', f'label=com.docker.compose.project={project}',
                     '--filter', f'label=com.docker.compose.service={service}', '--format', '{{.ID}}').splitlines()
    require(len(ids) == 1, 'development_compose_container_not_unique')
    container, = json.loads(docker('inspect', '--type', 'container', ids[0]))
    labels = container['Config']['Labels']
    state = container['State']
    network = container['NetworkSettings']['Networks'].get(f'{project}_database', {})
    require(labels.get('com.docker.compose.project') == project
            and labels.get('com.docker.compose.service') == service
            and labels.get('com.docker.compose.oneoff', '').lower() == 'false'
            and state.get('Running') is True and state.get('Health', {}).get('Status') == 'healthy'
            and bool(network.get('IPAddress')), 'development_compose_identity_mismatch')
    if project == PRODUCTION_PROJECT and service == 'db':
        mounts = [mount for mount in container['Mounts']
                  if mount['Destination'] == '/var/lib/postgresql/data'
                  or mount['Destination'].startswith('/var/lib/postgresql/data/')]
        require(len(mounts) == 1 and mounts[0]['Destination'] == '/var/lib/postgresql/data'
                and mounts[0]['Type'] == 'volume' and mounts[0]['Name'] == 'nfl-research-prod-postgres'
                and mounts[0]['RW'], 'production_database_volume_mismatch')
    return container


def verify_compose(target):
    project = target.get('compose_project', PROJECT)
    container = compose_container('db', project=project) if project != PROJECT else compose_container('db')
    network = container['NetworkSettings']['Networks'][f'{project}_database']
    require(network['IPAddress'] == target['host'], 'development_compose_identity_mismatch')


def verify_server(connection, target):
    endpoint = connection.execute(text('SELECT host(inet_server_addr()), inet_server_port()')).one()
    require(tuple(endpoint) == (target['host'], target['port']), 'development_server_endpoint_mismatch')


def verify_api(connection, target):
    verify_server(connection, target)
    require(connection.execute(text('SELECT current_database(), current_user, session_user')).one()
            == (DATABASE, 'nfl_api', 'nfl_api'), 'development_api_identity_mismatch')
    require(connection.execute(text('SELECT version_num FROM public.alembic_version')).scalar_one()
            in COMPATIBLE_SCHEMAS, 'development_schema_mismatch')


def verify_window(window):
    start, end = window
    require(start <= datetime.now(timezone.utc) < end, 'development_approval_outside_window')
