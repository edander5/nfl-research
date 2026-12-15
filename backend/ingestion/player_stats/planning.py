"""Deterministically review a weekly-statistics archive and its v2 baseline."""
from collections import Counter
from ipaddress import IPv4Address
from urllib.parse import urlsplit

from offline import player_identity_development as development
from offline.player_admission import pinned_json
from offline.player_candidates import prepare
from offline.player_identities import fingerprint

DATABASE = 'nfl_research_test'
WRITER = 'nfl_player_stats_test_writer'
SCHEMA = development.SCHEMA
DEV_WRITER = 'nfl_player_stats_dev_writer'
PROD_WRITER = 'nfl_player_stats_prod_writer'
DEV_ENVIRONMENT = 'development'
DEV_SOURCE_SCOPE = 'development_player_statistics_import_and_retention'
DEV_PROVISION_SCOPE = 'player_statistics_development_writer_provisioning'
TARGETS = (DATABASE, development.DATABASE)
OPERATION = 'player_stats_import'
SOURCE_SCOPE = 'synthetic_player_statistics_import_and_retention'
WRITES = ('new_candidate', 'correction_candidate')


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def target(host, port, database=DATABASE, *, project=development.PROJECT):
    address = IPv4Address(host)
    require(address.is_private and not address.is_unspecified and not address.is_reserved
            and type(port) is int and 1 <= port <= 65535, 'private_test_endpoint_required')
    require(database in TARGETS, 'unsupported_database_target')
    require(project == development.PROJECT or
            (project == development.PRODUCTION_PROJECT and database == development.DATABASE),
            'unsupported_compose_project')
    endpoint = {'database': database, 'host': str(address), 'port': port, 'writer': WRITER, 'revision': SCHEMA}
    if database == development.DATABASE:
        require(port == 5432 and not (address.is_loopback or address.is_link_local or address.is_multicast),
                'private_development_endpoint_required')
        endpoint.update(writer=DEV_WRITER, verifier='nfl_api', environment=DEV_ENVIRONMENT,
                        compose_project=development.PROJECT, compose_service='db')
        if project == development.PRODUCTION_PROJECT:
            endpoint.update(writer=PROD_WRITER, environment='production', compose_project=project)
    return endpoint


def build(stats, schedule, players, manifest, manifest_sha256, identities, identity_sha256, seasons, endpoint,
          *, allowlist_path=None, allowlist_sha256=None, weekly_only=False):
    require(endpoint == target(endpoint['host'], endpoint['port'], endpoint['database']), 'disposable_target_required')
    require(seasons and all(type(value) is int and 1000 <= value <= 9999 for value in seasons),
            'explicit_seasons_required')
    seasons = sorted(set(seasons))
    require((players is None) == weekly_only and (not weekly_only or allowlist_path is not None),
            'registry_or_explicit_weekly_only_cohort_required')
    require((allowlist_path is None) == (allowlist_sha256 is None), 'allowlist_path_and_hash_required')
    paths = [*stats, schedule, manifest, identities]
    paths.extend(path for path in (players, allowlist_path) if path is not None)
    require(stats and len(set(path.name for path in paths)) == len(paths), 'unique_input_filenames_required')
    raw = {}
    candidate, blobs = prepare(stats, schedule, manifest, identities, identity_sha256,
                               players_path=players, seasons=seasons, raw_statistics=raw,
                               allowlist_path=allowlist_path, allowlist_sha256=allowlist_sha256)
    receipt = pinned_json(blobs[str(manifest)], manifest_sha256, 'manifest')
    is_dev = endpoint['database'] == development.DATABASE
    # A scoped development review can reuse a research manifest byte-for-byte.
    default_environment = DEV_ENVIRONMENT if is_dev and allowlist_path is not None else None
    environment = receipt.get('environment', default_environment)
    require(environment == 'synthetic_fixture' or (is_dev and environment == DEV_ENVIRONMENT),
            'manifest_environment_mismatch' if is_dev else 'synthetic_manifest_required')
    baseline = pinned_json(blobs[str(identities)], identity_sha256, 'identity_export')
    require(baseline['version'] == 2 and baseline['seasons'] == seasons, 'exact_v2_baseline_scope_required')

    rows = candidate['recorded_statistics_candidates']
    cohort = [{'candidate': row, 'comparison': change}
              for row, change in zip(rows, candidate['proposed_changes'], strict=True)]
    blockers = set(candidate['blockers']) - {'research_only_inputs_no_acceptance'}
    if candidate['quarantined_records']:
        blockers.add('quarantined_cohort')
    if candidate['input_rejections']:
        blockers.add('rejected_inputs')
    sources = candidate['validation']['sources']
    for source in sources:
        if source['kind'] == 'stats_player' and source['license_status'] == 'documented':
            for value in (source['url'], source['license_url']):
                url = urlsplit(value)
                if not url.hostname or url.username or url.password or url.query or url.fragment:
                    blockers.add('unsafe_public_source_metadata')
    plan = {
        'version': 1, 'operation': OPERATION, 'environment': environment, 'target': endpoint,
        'seasons': seasons, 'candidate_sha256': candidate['candidate_id'],
        'manifest_sha256': manifest_sha256, 'identity_export_sha256': identity_sha256,
        'canonical_snapshot_sha256': baseline['snapshot_sha256'],
        'accepted_baseline_sha256': fingerprint(baseline['accepted_player_baseline']),
        'archives': candidate['input_archives'], 'sources': sources,
        'cohort': cohort, 'cohort_sha256': fingerprint(cohort),
        'quarantine': candidate['quarantined_records'], 'input_rejections': candidate['input_rejections'],
        'missing_prior_records': candidate['missing_prior_records'],
        'warnings': candidate['warnings'], 'blockers': sorted(blockers),
        'counts': dict(sorted(Counter(change['action'] for change in candidate['proposed_changes']).items())),
    }
    plan['counts']['quarantined'] = len(plan['quarantine'])
    if allowlist_path is not None:
        plan.update({key: candidate[key] for key in (
            'allowlist_sha256', 'identity_evidence_mode', 'cohort_identity_findings',
            'missing_canonical_identities', 'allowlisted_gsis_without_source_rows', 'excluded_non_cohort_records',
        )})
        plan['counts']['excluded_non_cohort'] = len(plan['excluded_non_cohort_records'])
    return {**plan, 'review_sha256': fingerprint(plan)}, raw
