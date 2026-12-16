"""Plan exact GSIS identity admissions using only reviewed local artifacts."""
import argparse
import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit

from ingestion.validation import record_hash
from offline.player_candidates import digest, canonical_context, exact_gsis_allowlist, load_identities, load_player_baseline
from offline.player_identities import fingerprint
from offline.player_stats import GSIS_ID, validate

SHA256 = re.compile(r'[0-9a-f]{64}')
REGISTRY_URL = 'https://github.com/nflverse/nflverse-data/releases/download/players/players.csv'
WEEKLY_IDENTITY_FIELDS = ('player_name', 'player_display_name', 'position', 'position_group')
MIN_WEEKLY_IDENTITY_GAMES = 2


def pinned_json(data, expected, label):
    if digest(data) != expected:
        raise ValueError(f'{label}_hash_changed')
    return json.loads(data)


def locator(source, line, row, hashes):
    return {'source_file': source, 'source_line': line, 'source_sha256': hashes[source],
            'source_record_sha256': record_hash(row)}


def extract_receipt(manifest, filename, source_pin, allowlist_sha256):
    receipt = manifest['files'][filename]
    original = receipt['original_registry']
    if (set(original) != {'url', 'sha256', 'bytes'} or original['url'] != REGISTRY_URL
            or type(original['bytes']) is not int or original['bytes'] <= 0
            or not SHA256.fullmatch(source_pin) or original['sha256'] != source_pin
            or receipt['url'] != original['url']):
        raise ValueError('original_registry_receipt_mismatch')
    rights = receipt['rights_review']
    if (set(rights) != {'scope', 'reference'}
            or rights['scope'] != 'private_extract_creation_and_retention'
            or not isinstance(rights['reference'], str) or not rights['reference'].strip()
            or receipt['license_status'] != 'documented'):
        raise ValueError('registry_extract_rights_review_required')
    if receipt['allowlist_sha256'] != allowlist_sha256:
        raise ValueError('registry_extract_allowlist_mismatch')
    return original, rights


def plan(stats_paths, schedule_path, players_path, manifest_path, manifest_sha256,
         identity_path, identity_sha256, allowlist_path, *, seasons, registry_source_sha256=None,
         weekly_only=False, eligible_games=None):
    seasons = sorted(set(seasons))
    if not stats_paths or not seasons or any(type(year) is not int or not 1000 <= year <= 9999 for year in seasons):
        raise ValueError('statistics_and_four_digit_seasons_required')
    if weekly_only and (players_path is not None or registry_source_sha256 is not None):
        raise ValueError('weekly_only_cannot_use_registry')
    if not weekly_only and players_path is None:
        raise ValueError('registry_or_explicit_weekly_only_required')
    statistics_paths = sorted(map(Path, stats_paths), key=lambda path: path.name)
    schedule_path = Path(schedule_path)
    players_path = Path(players_path) if players_path is not None else None
    sources = [*statistics_paths, schedule_path] + ([players_path] if players_path else [])
    manifest_path, identity_path, allowlist_path = map(Path, (manifest_path, identity_path, allowlist_path))
    paths = [*sources, manifest_path, identity_path, allowlist_path]
    if len({p.resolve() for p in paths}) != len(paths) or len({p.name for p in sources}) != len(sources):
        raise ValueError('duplicate_input_or_source_filename')
    blobs = {p: p.read_bytes() for p in paths}
    manifest = pinned_json(blobs[manifest_path], manifest_sha256, 'manifest')
    identity = pinned_json(blobs[identity_path], identity_sha256, 'identity_export')
    selected = exact_gsis_allowlist(blobs[allowlist_path])
    allowlist_sha256 = digest(blobs[allowlist_path])
    original = rights = None
    if registry_source_sha256 is not None:
        original, rights = extract_receipt(manifest, sources[-1].name, registry_source_sha256,
                                          allowlist_sha256)
    teams, aliases, games = load_identities(identity)
    if identity['version'] != 2 or set(seasons) - set(identity['seasons']):
        raise ValueError('scoped_version_2_identity_export_required')
    mappings, pointers, _ = load_player_baseline(identity, teams, games)
    gsis_by_player = defaultdict(set)
    for (namespace, key), player_ids in mappings.items():
        if namespace == 'gsis':
            for player_id in player_ids:
                gsis_by_player[player_id].add(key)
    mapping_counts = Counter(
        (row['external_id'], row['player_id']) for row in identity['player_mappings']
        if row['namespace'] == 'gsis'
    )

    details = {}
    validation = validate(statistics_paths, schedule_path, manifest,
                          players_path=players_path, registry_extract=original is not None,
                          seasons=seasons, details=details,
                          canonical_aliases={code: teams[uid] for code, uid in aliases.items()})
    hashes = {p.name: digest(blobs[p]) for p in sources}
    if any(hashes.get(receipt['file']) != receipt['sha256'] for receipt in validation['sources']):
        raise ValueError('validator_source_mismatch')
    if any(path.read_bytes() != data for path, data in blobs.items()):
        raise ValueError('input_changed_during_planning')

    # Registry collisions and weekly row errors have identifiable scope. A failed
    # file receipt, malformed CSV or ambiguous schedule invalidates the cohort.
    global_blockers = {
        event['code'] for event in details['events']
        if event['blocked'] and event['code'] not in {
            'ambiguous_player_identity', 'invalid_player_record', 'invalid_statistic',
            'inconsistent_statistic', 'duplicate_player_game', 'ambiguous_game_match',
            'invalid_registry_identity',
            'game_context_mismatch',
        }
    }
    if validation['issues'].get('license_unresolved'):
        global_blockers.add('source_rights_unresolved')

    registry = defaultdict(list)
    registry_quarantine = []
    original_lines = set()
    for source, line, row in details['registry_rows']:
        key = row['gsis_id']
        evidence = locator(source, line, row, hashes)
        if original is not None:
            source_line = row['original_source_line']
            source_hash = row['original_record_sha256']
            label = row['display_name']
            if (key not in selected or not label.strip() or not label.isprintable()
                    or not re.fullmatch(r'[1-9][0-9]{0,9}', source_line)
                    or int(source_line) < 2 or int(source_line) in original_lines
                    or not SHA256.fullmatch(source_hash)):
                raise ValueError('invalid_registry_extract_row')
            original_lines.add(int(source_line))
            evidence.update(display_name=label, original_source_line=int(source_line),
                            original_record_sha256=source_hash, original_source_sha256=original['sha256'])
        if GSIS_ID.fullmatch(key):
            if key in selected:
                registry[key].append(evidence)
        else:
            registry_quarantine.append({**evidence, 'reasons': [
                'missing_registry_gsis' if not key.strip() else 'invalid_registry_gsis']})

    valid = {(record['source'], record['line']): record for record in details['records'].values()}
    events = defaultdict(set)
    for event in details['events']:
        events[event['source'], event['line']].add(event['code'])
    weekly_counts = Counter((row['player_id'], row['game_id']) for _, _, row in details['statistics'])
    weekly_keys = {key for key, _ in weekly_counts}
    corroborating = defaultdict(list)
    quarantined = []
    conflicts = defaultdict(set)
    outside_allowlist = set()
    weekly_metadata = defaultdict(lambda: defaultdict(set))
    incomplete_metadata = set()
    weekly_identity_quarantine = set()
    for source, line, row in details['statistics']:
        if eligible_games is not None and row['game_id'] not in eligible_games:
            continue
        key = row['player_id']
        reasons = set(events[source, line])
        conflicts[key].update(reasons & {'ambiguous_game_match', 'game_context_mismatch'})
        if not key.strip():
            reasons.add('missing_weekly_gsis')
        elif not GSIS_ID.fullmatch(key):
            reasons.add('invalid_weekly_gsis')
        if weekly_counts[key, row['game_id']] > 1 and GSIS_ID.fullmatch(key):
            reasons.add('duplicate_player_game')
            conflicts[key].add('duplicate_player_game')
        evidence = {**locator(source, line, row, hashes), 'source_game_id': row['game_id']}
        if weekly_only and key in selected:
            metadata = {field: row.get(field, '') for field in WEEKLY_IDENTITY_FIELDS}
            for field, value in metadata.items():
                if value.strip().upper() in ('', 'NA', 'NAN', 'NULL') or not value.isprintable():
                    reasons.add('missing_or_invalid_weekly_identity_metadata')
                    incomplete_metadata.add(key)
                else:
                    weekly_metadata[key][field].add(value)
            evidence['identity_metadata'] = metadata
        record = valid.get((source, line))
        if record is None or record['invalid'] or None in record['values'].values():
            reasons.add('no_complete_validated_weekly_record')
        if record is not None:
            context, problem = canonical_context(row, record, aliases, games)
            if problem:
                reasons.add(problem)
                if problem in {'ambiguous_canonical_game', 'canonical_game_context_mismatch'}:
                    conflicts[key].add(problem)
            else:
                evidence.update(context)
                if any(pointers.get((uid, context['game_id']), {}).get('context_valid') is False
                       for uid in mappings.get(('gsis', key), ())):
                    reasons.add('accepted_player_game_context_mismatch')
                    conflicts[key].add('accepted_player_game_context_mismatch')
        if reasons:
            if weekly_only and key in selected:
                weekly_identity_quarantine.add(key)
            quarantined.append({**evidence, 'gsis_id': key if GSIS_ID.fullmatch(key) else None,
                                'reasons': sorted(reasons)})
        elif key in selected:
            corroborating[key].append(evidence)
        else:
            outside_allowlist.add(key)

    cohort = []
    for key in sorted(selected):
        current = sorted(mappings.get(('gsis', key), ()))
        conflict_reasons = conflicts[key]
        if len(current) > 1:
            conflict_reasons.add('ambiguous_canonical_gsis_mapping')
        if any(mapping_counts[key, uid] > 1 for uid in current):
            conflict_reasons.add('duplicate_canonical_gsis_mapping')
        if any(len(gsis_by_player[uid]) > 1 for uid in current):
            conflict_reasons.add('multiple_gsis_keys_for_canonical_player')
        if len(registry[key]) > 1:
            conflict_reasons.add('ambiguous_registry_gsis')
            if original is not None and len({row['display_name'] for row in registry[key]}) > 1:
                conflict_reasons.add('conflicting_registry_display_labels')
        if weekly_only:
            for field, values in weekly_metadata[key].items():
                if len(values) > 1:
                    conflict_reasons.add(f'inconsistent_weekly_{field}')
        reasons = set(conflict_reasons) | global_blockers
        if not weekly_only and not registry[key]:
            reasons.add('missing_registry_gsis')
        if not corroborating[key]:
            reasons.add('no_complete_canonical_weekly_record')
        if weekly_only and key in weekly_keys:
            if key in weekly_identity_quarantine:
                reasons.add('selected_weekly_rows_need_review')
            if key in incomplete_metadata:
                reasons.add('missing_or_invalid_weekly_identity_metadata')
            if len({row['game_id'] for row in corroborating[key]}) < MIN_WEEKLY_IDENTITY_GAMES:
                reasons.add('insufficient_distinct_canonical_games')

        if conflict_reasons:
            classification = 'conflicting_or_ambiguous'
        elif current:
            classification = 'already_admitted'
        elif global_blockers:
            classification = 'quarantined'
        elif (not weekly_only and not registry[key]) or key not in weekly_keys:
            classification = 'missing_or_unidentified'
        elif reasons:
            classification = 'quarantined'
        else:
            classification = 'new_eligible_for_review'
        cohort.append({
            'gsis_id': key, 'classification': classification,
            'mapping_state': 'ambiguous' if len(current) > 1 else 'present' if current else 'expected_absent',
            'existing_canonical_player_ids': current,
            'quarantined': bool(reasons), 'reasons': sorted(reasons),
            'registry_evidence': registry[key],
            'weekly_evidence': sorted(corroborating[key], key=evidence_order),
        })

    receipts = []
    for receipt in validation['sources']:
        # The manifest stays in the private archive. Remove URL query/fragment
        # components from the review copy of the declared provenance.
        public = dict(receipt)
        for field in ('url', 'license_url'):
            if public[field]:
                url = urlsplit(public[field])
                public[field] = url._replace(netloc=url.netloc.rsplit('@', 1)[-1], query='', fragment='').geturl()
        receipts.append(public)
    proposed = [row['gsis_id'] for row in cohort if row['classification'] == 'new_eligible_for_review']
    blockers = {'research_only_source_receipts', 'identity_admission_requires_separate_owner_approval',
                'private_archive_and_source_rights_require_review', 'live_baseline_freshness_unverified'}
    if not proposed:
        blockers.add('no_new_identities_eligible_for_review')
    if quarantined or registry_quarantine or any(row['quarantined'] for row in cohort):
        blockers.add('unresolved_quarantine_findings')
    payload = {
        'version': 1, 'operation': 'PLAN_ONLY', 'status': 'blocked' if global_blockers else 'review_only',
        'seasons': seasons, 'canonical_snapshot_sha256': identity['snapshot_sha256'],
        'identity_export_sha256': identity_sha256, 'manifest_sha256': manifest_sha256,
        'allowlist_sha256': allowlist_sha256, 'cohort': cohort, 'proposed_gsis_ids': proposed,
        'counts': dict(sorted(Counter(row['classification'] for row in cohort).items())),
        'weekly_quarantine': sorted(quarantined, key=evidence_order),
        'registry_quarantine': sorted(registry_quarantine, key=evidence_order),
        'eligible_weekly_keys_outside_allowlist': len(outside_allowlist),
        'sources': receipts, 'validation_status': validation['status'],
        'validation_issues': validation['issues'], 'blockers': sorted(blockers | global_blockers),
        'source_integrity_findings': sorted(
            ({'code': event['code'], 'source_file': event['source'], 'source_line': event['line']}
             for event in details['events'] if event['code'] in global_blockers),
            key=lambda event: (event['code'], event['source_file'] or '', event['source_line'] or 0),
        ),
        'inputs': [{'role': role, 'sha256': digest(blobs[path]), 'bytes': len(blobs[path])}
                   for role, path in [('manifest', manifest_path), ('canonical_export', identity_path),
                                      ('allowlist', allowlist_path)]]
                  + [{'role': 'source', 'file': path.name, 'sha256': hashes[path.name], 'bytes': len(blobs[path])}
                     for path in sorted(sources, key=lambda path: path.name)],
    }
    if original is not None:
        payload['registry_extract'] = {'original_registry': original, 'rights_review': rights}
    if weekly_only:
        payload['identity_evidence_mode'] = 'weekly_only'
        payload['weekly_identity_minimum_distinct_games'] = MIN_WEEKLY_IDENTITY_GAMES
        payload['blockers'] = sorted([*payload['blockers'], 'weekly_only_admission_policy_requires_approval'])
    return {**payload, 'review_sha256': fingerprint(payload)}


def evidence_order(row):
    return row['source_file'], row['source_line']


def markdown(report):
    lines = [
        '# Player identity admission plan', '',
        'Planning only. Owner approval and database admission are separate steps.', '',
        f"Status **{report['status']}**",
        f"Review digest `{report['review_sha256']}`",
        f"Canonical snapshot `{report['canonical_snapshot_sha256']}`",
        f"Canonical export file `{report['identity_export_sha256']}`",
        f"Reviewed source manifest `{report['manifest_sha256']}`",
        f"Allowlist file `{report['allowlist_sha256']}`", '', '## Selected cohort', '',
        '| GSIS ID | Classification | Existing UUIDs | Weekly records | Review findings |',
        '| --- | --- | --- | ---: | --- |',
    ]
    if report.get('identity_evidence_mode') == 'weekly_only':
        lines.insert(3, 'Weekly statistics are the sole player identity source for this review.')
    for row in report['cohort']:
        uuids = ', '.join(row['existing_canonical_player_ids']) or '—'
        findings = ', '.join(row['reasons']) or '—'
        lines.append(f"| {row['gsis_id']} | {row['classification']} | {uuids} | "
                     f"{len(row['weekly_evidence'])} | {findings} |")
    lines.extend(['', '## Source provenance', ''])
    for source in report['sources']:
        lines.append(f"- {source['kind']} artifact `{source['sha256']}` · {source['license_status']} license · research only")
    if 'registry_extract' in report:
        original = report['registry_extract']['original_registry']
        lines.append(f"- Original registry artifact `{original['sha256']}` · {original['bytes']} bytes")
    lines.extend(['', '## Quarantine', '',
                  f"{len(report['weekly_quarantine'])} weekly rows and "
                  f"{len(report['registry_quarantine'])} registry rows were quarantined.", ''])
    reasons = Counter(reason for field in ('weekly_quarantine', 'registry_quarantine')
                      for row in report[field] for reason in row['reasons'])
    lines.extend(f'- {reason} ({count})' for reason, count in sorted(reasons.items()))
    lines.extend(['', '## Blockers', '', *(f'- {item}' for item in report['blockers']), '',
                  'See plan.json for declared attribution and URLs, exact row locators, and evidence hashes.', ''])
    return '\n'.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stats', action='append', required=True, type=Path)
    for name in ('schedule', 'manifest', 'identities', 'allowlist', 'output-dir'):
        parser.add_argument('--' + name, required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--players', type=Path)
    mode.add_argument('--weekly-only', action='store_true')
    parser.add_argument('--manifest-sha256', required=True)
    parser.add_argument('--identity-sha256', required=True)
    parser.add_argument('--registry-source-sha256', help='Reviewed original registry SHA-256 in extract mode')
    parser.add_argument('--season', action='append', required=True, type=int)
    args = parser.parse_args(argv)
    try:
        report = plan(args.stats, args.schedule, args.players, args.manifest, args.manifest_sha256,
                      args.identities, args.identity_sha256, args.allowlist, seasons=args.season,
                      registry_source_sha256=args.registry_source_sha256, weekly_only=args.weekly_only)
        outputs = {'plan.json': json.dumps(report, indent=2, sort_keys=True) + '\n',
                   'review.md': markdown(report)}
        args.output_dir.mkdir(mode=0o700)
        for filename, content in outputs.items():
            temporary = args.output_dir / ('.' + filename)
            with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w',
                           encoding='utf-8') as handle:
                handle.write(content)
            temporary.rename(args.output_dir / filename)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        parser.exit(2, 'Planning failed. Check input pins, artifact formats and new private output path.\n')
    print(f"{report['status']}: {len(report['proposed_gsis_ids'])} proposed GSIS identities for review.")
    return 2 if report['status'] == 'blocked' else 0


if __name__ == '__main__':
    raise SystemExit(main())
