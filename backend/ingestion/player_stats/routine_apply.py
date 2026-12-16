"""Policy-bound orchestration of the two guarded player writer transactions."""
import fcntl
import json
import os
import re
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url

from ingestion.player_stats import routine, storage
from ingestion.player_stats.planning import OPERATION, target as stats_target
from offline import player_identity_development as development
from offline.player_admission import pinned_json, plan as admission_plan
from offline.player_identities import fingerprint, read_snapshot
from offline.player_identity_apply import apply_identity_review, private_json, write_proposal
from offline.player_identity_runner import compose_transport

PHASES = ('identity', 'statistics')


class Policy:
    def __init__(self, path, pin, state_dir, *, project=development.PROJECT):
        if path is None or not pin:
            raise ValueError('pinned_standing_policy_required')
        if path.is_symlink() or path.stat().st_uid != os.geteuid() or path.stat().st_mode & 0o077:
            raise ValueError('private_standing_policy_required')
        self.path = path
        self.sha256 = pin
        self.state_dir = state_dir.resolve()
        self.project = project
        self.check(recovering=True)

    def check(self, target=None, *, recovering=False):
        record = pinned_json(self.path.read_bytes(), self.sha256, 'standing_policy')
        endpoint = record['target']
        expected = stats_target(endpoint['host'], endpoint['port'], development.DATABASE, project=self.project)
        reader_target = {key: expected[key] for key in ('compose_project', 'database', 'host', 'port', 'revision')}
        reader_target['reader'] = expected['verifier']
        if (record.get('version') != 1 or record.get('approved') is not True
                or record['scope'] != 'routine_private_player_ingestion' or record['seasons'] != list(routine.SEASONS)
                or endpoint != reader_target or (target is not None and target != endpoint)
                or record['state_dir'] != str(self.state_dir)
                or record.get('retain_full_weekly_rows') is not True
                or record.get('accepts_weekly_only_identity_risk') is not True
                or record.get('accepts_restricted_writer_boundary') is not True
                or record['source_urls'] != {name: spec[1] for name, spec in routine.sources_for(routine.SEASONS).items()}
                or not all(isinstance(record.get(key), str) and record[key].strip()
                           for key in ('approver', 'reference', 'rights_basis', 'archive_scope', 'backup_reference'))):
            raise ValueError('standing_policy_scope_mismatch')
        weeks = record['historical_weeks']
        if not isinstance(weeks, dict) or any(not re.fullmatch(r'202[456]/(?:REG|POST)', key)
                 or type(week) is not int or not 1 <= week <= 30 for key, week in weeks.items()):
            raise ValueError('invalid_historical_weeks')
        if not recovering:
            development.approved_window(record)
        return record


@contextmanager
def routine_lock(state):
    with (state / '.apply.lock').open('a') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('routine_update_already_running') from None
        yield


def read_json(path):
    return json.loads(path.read_bytes())


def outstanding_journals(root):
    return [path.parent for path in root.glob('run-*/*/pending.json') if path.parent.name in PHASES
            and not any((path.parent / entry).exists() for entry in ('verified.json', 'rolled-back.json'))]


def writer_target(target, phase):
    project = target['compose_project']
    endpoint = stats_target(target['host'], target['port'], target['database'], project=project)
    if phase == 'identity':
        endpoint['writer'] = development.PRODUCTION_WRITER if project == development.PRODUCTION_PROJECT else development.WRITER
    return endpoint


@contextmanager
def open_phase(target, phase, *, writer=True, credentials=None):
    endpoint = writer_target(target, phase)
    credentials = os.environ if credentials is None else credentials
    production = endpoint['compose_project'] == development.PRODUCTION_PROJECT
    password_key = 'NFL_PLAYER_ROUTINE_PROD_API_PASSWORD' if production else 'NFL_PLAYER_ROUTINE_API_PASSWORD'
    password = credentials[password_key]
    api_url = URL.create('postgresql+psycopg', endpoint['verifier'], password,
                         endpoint['host'], endpoint['port'], endpoint['database'])
    if writer:
        prefix = 'NFL_IDENTITY' if phase == 'identity' else 'NFL_PLAYER_STATS'
        environment = 'PROD' if production else 'DEV'
        key = f'{prefix}_{environment}_WRITER_URL'
        url = make_url(credentials[key])
        if (url.drivername != api_url.drivername or url.query or not url.password or url.password == password
                or (url.database, url.host, url.port, url.username)
                != (endpoint['database'], endpoint['host'], endpoint['port'], endpoint['writer'])):
            raise ValueError('routine_writer_target_mismatch')
    with compose_transport(endpoint) as args:
        api_engine = create_engine(api_url, hide_parameters=True, connect_args=args)
        writer_engine = create_engine(url, hide_parameters=True, connect_args=args) if writer else None
        try:
            yield writer_engine, api_engine, endpoint
        finally:
            if writer_engine is not None:
                writer_engine.dispose()
            api_engine.dispose()


def source_revisions(root, project):
    revisions, history = {}, []
    for path in sorted(root.glob('run-*/statistics/verified.json')):
        report = read_json(path)
        if report['target']['compose_project'] != project:
            continue
        if report['events']:
            history.append(report['publisher_receipts'])
        for event in report['events']:
            key = f"{event['player_id']}/{event['game_id']}"
            name = report['selection_sources'][key]
            revisions[event['after_revision_id']] = report['publisher_receipts'][name]
    return revisions, history


def statistics_plan(report, endpoint, snapshot, policy_sha256, revisions):
    changes = []
    quarantine = []
    pointers = {(row['player_id'], row['game_id']): row for row in snapshot['accepted_player_baseline']}
    source_files = report['sources']
    for action in ('new_candidate', 'correction_candidate', 'unchanged_accepted_record'):
        for entry in report['records'][action]:
            row = entry['candidate']
            player_id = row['canonical_player_id']
            if player_id is None:
                continue
            evidence = row['provenance']
            if action == 'correction_candidate':
                pointer = pointers[player_id, row['game_id']]
                previous = revisions.get(pointer['revision_id'])
                current = source_files[evidence['source_file']]
                old_time = routine.publisher_time(previous) if previous else None
                new_time = routine.publisher_time(current)
                if (not old_time or not new_time or new_time <= old_time or previous['sha256'] != pointer['source_sha256']
                        or current['sha256'] == previous['sha256'] or current['url'] != previous['url']):
                    quarantine.append({**evidence, 'reasons': ['correction_freshness_unverified']})
                    continue
            changes.append({**entry, 'candidate': {**row, 'provenance': {
                **evidence, 'source_player_id': evidence['gsis_id'],
            }}})
    sources = [{'file': name, **receipt} for name, receipt in sorted(source_files.items())]
    plan = {
        'operation': OPERATION, 'target': endpoint, 'seasons': report['seasons'],
        'policy_sha256': policy_sha256, 'publisher_receipts': source_files,
        'selection_sources': {
            f"{row['canonical_player_id']}/{row['game_id']}": row['provenance']['source_file']
            for row in (entry['candidate'] for entry in changes)
        },
        'manifest_sha256': report['manifest_sha256'],
        'canonical_snapshot_sha256': report['canonical_snapshot_sha256'],
        'accepted_baseline_sha256': report['accepted_baseline_sha256'],
        'candidate_sha256': report['review_sha256'], 'cohort_sha256': fingerprint(changes),
        'cohort': changes, 'sources': sources,
        'counts': {**report['counts'], 'correction_candidate': report['counts']['correction_candidate'] - len(quarantine),
                   'quarantined': report['counts']['quarantined'] + len(quarantine)},
        'quarantine': quarantine,
    }
    return {**plan, 'review_sha256': fingerprint(plan)}


def apply_run(run, snapshot, report, previous, policy):
    target, seasons = report['target'], report['seasons']
    files = report['sources']
    manifest = run / 'manifest.json'
    prior_path = run / 'identities-v2.json'
    manifest_sha = report['manifest_sha256']
    scope = policy.check(target)
    project = target['compose_project']
    revisions, history = source_revisions(run.parent, project)
    previous = [*previous, *history]
    historical = report['mode'] == 'historical_backfill'

    def check_authority():
        policy.check(target)
        archived, _, _ = routine.replay_sources(seasons, manifest, manifest_sha)
        if archived != files:
            raise ValueError('capture_changed_during_apply')
        if routine.freshness_blockers(files, previous):
            raise ValueError('stale_source_evidence')

    def review_again(baseline, path, raw=None):
        return routine.build_review(run, baseline, target, seasons, historical, files, previous,
                                    baseline_path=path, historical_weeks=scope['historical_weeks'],
                                    raw_statistics=raw)

    check_authority()
    if report != review_again(snapshot, prior_path) or report['status'] != 'prepared':
        raise ValueError('routine_review_changed')
    private_json(run / 'authority.json', {
        'policy_sha256': policy.sha256, 'policy': scope, 'review_sha256': report['review_sha256'], 'target': target,
        'manifest_sha256': manifest_sha, 'sources': files, 'seasons': seasons,
        'canonical_snapshot_sha256': report['canonical_snapshot_sha256'],
        'accepted_baseline_sha256': report['accepted_baseline_sha256'],
    })

    selected = sorted({row['candidate']['provenance']['gsis_id']
                       for row in report['records']['new_candidate'] if row['candidate']['proposed_player_id']})
    if selected:
        allowlist = run / 'identity-selection.json'
        private_json(allowlist, selected)
        pin = routine.digest(allowlist.read_bytes())
        rebuild = partial(admission_plan, [run / f'stats_player_week_{year}.csv' for year in seasons],
                          run / 'games.csv', None, manifest, manifest_sha, prior_path,
                          routine.digest(prior_path.read_bytes()), allowlist, seasons=seasons, weekly_only=True)

        def rebuild_identities():
            if routine.digest(allowlist.read_bytes()) != pin:
                raise ValueError('identity_selection_changed')
            return rebuild()

        approved = rebuild_identities()
        if approved['proposed_gsis_ids'] != selected or approved['status'] != 'review_only':
            raise ValueError('identity_selection_changed')
        identity_writer = writer_target(target, 'identity')['writer']
        proposal = fingerprint(write_proposal(approved, database=target['database'], writer=identity_writer))
        private_json(run / 'identity-plan.json', approved)
        proof = fingerprint({'policy_sha256': policy.sha256, 'proposal_sha256': proposal, 'target': target})
        with open_phase(target, 'identity') as (writer, api, endpoint):
            mappings = apply_identity_review(
                writer, api, rebuild_identities, approved, check_authority, run / 'identity',
                database=target['database'], writer=identity_writer, target=target,
                proposal_sha256=proposal, approval_sha256=proof,
                evidence={'policy_sha256': policy.sha256, 'seasons': seasons},
                writer_guard=lambda connection: storage.database_guard(
                    connection, endpoint, identity_writer, identity_writer=True),
            )
        latest, latest_target = routine.selected_snapshot(seasons, project)
        verified = read_json(run / 'identity/verified.json')
        if latest_target != target or latest['snapshot_sha256'] != verified['verified_snapshot_sha256']:
            raise ValueError('baseline_changed_after_identity_commit')
    else:
        mappings, latest = [], snapshot
    after_path = run / 'identities-after-v2.json'
    private_json(after_path, latest)

    endpoint = writer_target(target, 'statistics')

    def rebuild_stats():
        raw = {}
        updated = review_again(latest, after_path, raw)
        if updated['status'] != 'prepared':
            raise ValueError('statistics_review_blocked')
        return statistics_plan(updated, endpoint, latest, policy.sha256, revisions), raw

    plan, _ = rebuild_stats()
    private_json(run / 'statistics-plan.json', plan)
    changes = [entry for entry in plan['cohort'] if entry['comparison']['action'] in storage.WRITES]
    if changes:
        proof = fingerprint({'policy_sha256': policy.sha256, 'review_sha256': plan['review_sha256']})
        with open_phase(target, 'statistics') as (writer, api, _):
            result = storage.apply_statistics_review(
                writer, api, rebuild_stats, plan, check_authority, proof, run / 'statistics',
            )
        count = len(result['events'])
    else:
        current, current_target = routine.selected_snapshot(seasons, project)
        if current_target != target or current['snapshot_sha256'] != latest['snapshot_sha256']:
            raise ValueError('stale_baseline_before_noop')
        check_authority()
        count = 0
    result = {'admitted': len(mappings), 'selections': count, 'policy_sha256': policy.sha256,
              'quarantined_corrections': len(plan['quarantine']), 'statistics_review_sha256': plan['review_sha256']}
    private_json(run / 'result.json', result)
    return result


def recover_run(root, run_id, policy):
    if not re.fullmatch(r'run-[a-z0-9_]{8}', run_id):
        raise ValueError('invalid_run_id')
    journals = [entry for entry in outstanding_journals(root) if entry.parent.name == run_id]
    if len(journals) != 1:
        raise ValueError('run_has_no_unique_pending_phase')
    journal, = journals
    phase = journal.name
    pending = read_json(journal / 'pending.json')
    intent_path = journal / 'commit-intent.json'
    intent = read_json(intent_path) if intent_path.exists() else None
    if intent is not None and any(intent.get(key) != value for key, value in pending.items()):
        raise ValueError('recovery_intent_mismatch_manual_audit_required')
    target = read_json(journal.parent / 'authority.json')['target']
    policy.check(target, recovering=True)
    if pending['policy_sha256'] != policy.sha256:
        raise ValueError('recovery_policy_mismatch')
    old_sha = pending.get('canonical_snapshot_sha256', pending.get('baseline_sha256'))
    with open_phase(target, phase, writer=phase == 'statistics') as (writer, api, endpoint):
        with api.connect().execution_options(isolation_level='REPEATABLE READ') as connection:
            # A session lock acquired before the read-only snapshot rules out recovering an in-flight writer.
            with connection.begin():
                connection.exec_driver_sql('SET TRANSACTION READ ONLY')
                connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
                connection.exec_driver_sql('SELECT pg_advisory_lock(202426, 1)')
            try:
                with connection.begin():
                    connection.exec_driver_sql('SET TRANSACTION READ ONLY')
                    connection.exec_driver_sql("SET LOCAL statement_timeout = '15s'")
                    storage.database_guard(connection, endpoint, endpoint['verifier'])
                    actual = read_snapshot(connection, pending['seasons'])['snapshot_sha256']
                    committed = intent is not None and actual == intent['verified_snapshot_sha256']
                    if not committed and actual != old_sha:
                        raise ValueError('recovery_snapshot_mismatch_manual_audit_required')
                    if phase == 'statistics':
                        with writer.begin() as audit:
                            audit.exec_driver_sql('SET TRANSACTION READ ONLY')
                            audit.exec_driver_sql("SET LOCAL statement_timeout = '15s'")
                            storage.database_guard(audit, endpoint, endpoint['writer'])
                            batch_id = UUID(pending['batch_id'])
                            if committed:
                                storage.verify_events(audit, batch_id, intent['events'])
                            elif audit.scalar(text('SELECT id FROM public.player_stats_batches WHERE id=:id'),
                                              {'id': batch_id}) is not None:
                                raise ValueError('recovery_batch_mismatch_manual_audit_required')
                    if committed:
                        private_json(journal / 'verified.json', intent)
                    else:
                        private_json(journal / 'rolled-back.json', {'verified_snapshot_sha256': actual})
            finally:
                with connection.begin():
                    connection.exec_driver_sql('SET TRANSACTION READ ONLY')
                    connection.exec_driver_sql('SELECT pg_advisory_unlock(202426, 1)')
    return f'{run_id}: {phase} confirmed {"committed" if committed else "rolled back"}. A new apply may proceed.'
