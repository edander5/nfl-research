"""Independently pinned operator decisions over an exact plan and journal."""
import hmac
import os
from pathlib import Path

from ingestion.player_stats.planning import (
    DATABASE, DEV_ENVIRONMENT, DEV_PROVISION_SCOPE, DEV_SOURCE_SCOPE, OPERATION, SOURCE_SCOPE, require, target,
)
from offline.player_admission import pinned_json
from offline.player_identities import fingerprint
from offline.player_identity_development import approved_window


def authorize(plan, approval_path, approval_sha256, source_path, journal, provisioning_path=None, *, database=DATABASE):
    review = fingerprint({key: value for key, value in plan.items() if key != 'review_sha256'})
    endpoint = plan['target']
    is_dev = database != DATABASE
    environments = ('synthetic_fixture', DEV_ENVIRONMENT) if is_dev else ('synthetic_fixture',)
    require(plan['version'] == 1 and plan['operation'] == OPERATION
            and plan['review_sha256'] == review and plan['environment'] in environments
            and endpoint == target(endpoint['host'], endpoint['port'], database)
            and not plan['blockers'] and plan['cohort'], 'unblocked_disposable_review_required')
    require((provisioning_path is not None) == is_dev, 'development_provisioning_record_required')
    approval = pinned_json(approval_path.read_bytes(), approval_sha256, 'approval')
    source = pinned_json(source_path.read_bytes(), approval['source_use_sha256'], 'source_use')
    binding = {key: plan[key] for key in (
        'target', 'review_sha256', 'cohort_sha256', 'manifest_sha256', 'identity_export_sha256',
        'canonical_snapshot_sha256', 'accepted_baseline_sha256')}
    if 'allowlist_sha256' in plan:
        binding['allowlist_sha256'] = plan['allowlist_sha256']
    records = [(approval, OPERATION), (source, DEV_SOURCE_SCOPE if is_dev else SOURCE_SCOPE)]
    archives = {row['file']: row['sha256'] for row in plan['archives']}
    if is_dev:
        provisioning = pinned_json(provisioning_path.read_bytes(), approval['provisioning_sha256'], 'provisioning')
        binding.update(archive_sha256=archives, journal=str(journal))
        records.append((provisioning, DEV_PROVISION_SCOPE))
        require(provisioning.get('accepts_direct_import_inserts') is True, 'development_provisioning_invalid')
    for record, scope in records:
        require(record.get('version') == 1 and record.get('approved') is True
                and record.get('scope') == scope and record.get('binding') == binding
                and all(isinstance(record.get(key), str) and record[key].strip()
                        for key in ('approver', 'reference')), 'approval_scope_mismatch')
    require(source.get('archive_sha256') == archives
            and source.get('retain_full_weekly_rows') is True
            and isinstance(source.get('rights_basis'), str) and source['rights_basis'].strip(),
            'source_use_approval_required')
    require(approval.get('one_time') is True and Path(approval['journal']) == journal
            and journal.is_absolute() and journal.resolve() == journal and journal.parent.is_dir(),
            'one_time_journal_required')
    if is_dev:
        parent = journal.parent.stat()
        require(parent.st_uid == os.geteuid() and parent.st_mode & 0o077 == 0,
                'private_development_journal_parent_required')
    source_window, approval_window = approved_window(source), approved_window(approval)
    require(source_window[0] <= approval_window[0] < approval_window[1] <= source_window[1],
            'approval_window_outside_source_use')
    if is_dev:
        provisioning_window = approved_window(provisioning)
        require(provisioning_window[0] <= approval_window[0] < approval_window[1] <= provisioning_window[1],
                'approval_window_outside_provisioning')
    return fingerprint({'operation': OPERATION, 'approval_sha256': approval_sha256, 'review_sha256': review})


def confirm(token, expected):
    require(hmac.compare_digest(token.encode(), expected.encode()), 'approval_token_mismatch')
