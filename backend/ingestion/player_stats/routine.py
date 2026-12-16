"""Prepare a private player-data review from captured releases and the read-only baseline."""
import argparse
import csv
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy.exc import SQLAlchemyError

from ingestion.team_stats.source import (
    MAX_BYTES, AcquisitionError, capture, fetch as fetch_https, read_input, release_metadata,
)
from offline import player_identity_development as development
from offline.player_admission import locator, pinned_json, plan as admission_plan
from offline.player_candidates import (
    ACCEPTED_DEFINITION, WEEKLY_ROW_ISSUES, canonical_context, cohort_mapping_findings, compare_accepted,
    digest, load_identities, load_player_baseline,
)
from offline.player_identities import fingerprint
from offline.player_identity_apply import private_json
from offline.player_stats import GSIS_ID, validate

SEASONS = (2024, 2025, 2026)
REPO = 'https://github.com/nflverse/nflverse-data'
METADATA = 'https://api.github.com/repos/nflverse/nflverse-data/releases/tags'
SCHEDULE_URL = f'{REPO}/releases/download/schedules/games.csv'
FINISHED = 'released_games.csv'
FINISHED_REPO = 'https://raw.githubusercontent.com/nflverse/nflverse-pbp-internal/main'
FINISHED_URL = f'{FINISHED_REPO}/{FINISHED}'
FINISHED_WORKFLOW = f'{FINISHED_REPO}/auto/release_raw.R'
LICENSE = 'https://creativecommons.org/licenses/by/4.0/'

# Run in the existing private API service using its restricted configuration.
BASELINE_RUNNER = """
import json
import sys
from app.core.config import Settings
from app.db.session import make_engine
from offline.player_identity_development import verify_api
from offline.player_identities import read_snapshot

host, *seasons = sys.argv[1:]
engine = make_engine(Settings())
try:
    with engine.connect().execution_options(isolation_level='REPEATABLE READ') as connection:
        with connection.begin():
            connection.exec_driver_sql('SET TRANSACTION READ ONLY')
            connection.exec_driver_sql("SET LOCAL statement_timeout = '15s'")
            verify_api(connection, {'host': host, 'port': 5432})
            revision = connection.exec_driver_sql('SELECT version_num FROM public.alembic_version').scalar_one()
            print(json.dumps([read_snapshot(connection, list(map(int, seasons))), revision], sort_keys=True))
finally:
    engine.dispose()
"""


def live_snapshot(seasons, *, project=development.PROJECT):
    options = {'project': project} if project != development.PROJECT else {}
    database = development.compose_container('db', **options)
    network = f'{project}_database'
    host = database['NetworkSettings']['Networks'][network]['IPAddress']
    api = development.compose_container('api', **options)
    result = subprocess.run(
        ['docker', 'exec', api['Id'], 'python', '-c', BASELINE_RUNNER, host, *map(str, seasons)],
        check=True, capture_output=True, text=True, timeout=30,
    )
    snapshot, revision = json.loads(result.stdout)
    return snapshot, {
        'compose_project': project, 'database': development.DATABASE, 'host': host,
        'port': 5432, 'revision': revision, 'reader': 'nfl_api',
    }


def selected_snapshot(seasons, project):
    if project == development.PRODUCTION_PROJECT:
        return live_snapshot(seasons, project=project)
    return live_snapshot(seasons)


def sources_for(seasons):
    sources = {'games.csv': ('schedules', SCHEDULE_URL, 'schedule', 'nflverse / Lee Sharpe (nfldata)')}
    for year in seasons:
        name = f'stats_player_week_{year}.csv'
        sources[name] = ('stats_player', f'{REPO}/releases/download/stats_player/{name}',
                         'stats_player', 'nflverse / nflfastR; NFL play-by-play via nflverse')
    sources[FINISHED] = (None, FINISHED_URL, 'completion_evidence', 'nflverse')
    return sources


def fetch(url, *, limit=MAX_BYTES):
    if url == FINISHED_URL:
        return fetch_https(url, limit=limit, hosts={'raw.githubusercontent.com'})
    return fetch_https(url, limit=limit)


def acquire_sources(seasons, get):
    files, payloads = {}, {}
    for name, (tag, url, kind, attribution) in sources_for(seasons).items():
        if name == FINISHED:
            data = get(url, limit=1024 * 1024)
            finished_games(data)
            files[name] = {'kind': kind, 'url': url, 'sha256': digest(data), 'bytes': len(data),
                           'attribution': attribution, 'workflow_url': FINISHED_WORKFLOW}
            payloads[name] = data
            continue
        before, error = release_metadata(f'{METADATA}/{tag}', url, get)
        if not before:
            raise AcquisitionError(error or 'publisher_metadata_required')
        data = get(url, limit=MAX_BYTES)
        after, error = release_metadata(f'{METADATA}/{tag}', url, get)
        sha = digest(data)
        if error or after != before or len(data) != before['size']:
            raise AcquisitionError('release_changed_during_capture')
        if before.get('digest') and before['digest'] != f'sha256:{sha}':
            raise AcquisitionError('publisher_digest_mismatch')
        files[name] = {
            'kind': kind, 'url': url, 'sha256': sha, 'bytes': len(data), 'attribution': attribution,
            'license_url': LICENSE, 'license_status': 'documented', 'usage_scope': 'research_only',
            'publisher_metadata': before,
        }
        payloads[name] = data
    return files, payloads


def replay_sources(seasons, path, pin):
    data = path.read_bytes()
    manifest = pinned_json(data, pin, 'manifest')
    if type(manifest.get('version')) is not int or manifest['version'] != 1:
        raise ValueError('unsupported_manifest')
    files, payloads = {}, {}
    for name, (_, url, kind, _) in sources_for(seasons).items():
        receipt = manifest['files'][name]
        payload = read_input(path.parent / name)
        if (receipt['url'] != url or receipt['kind'] != kind or receipt['sha256'] != digest(payload)
                or receipt['bytes'] != len(payload)):
            raise ValueError('source_receipt_mismatch')
        if name == FINISHED:
            if receipt.get('workflow_url') != FINISHED_WORKFLOW:
                raise ValueError('source_receipt_mismatch')
            finished_games(payload)
            files[name], payloads[name] = receipt, payload
            continue
        if receipt['license_url'] != LICENSE or receipt['license_status'] != 'documented':
            raise ValueError('source_receipt_mismatch')
        metadata = receipt.get('publisher_metadata')
        if metadata and (metadata['browser_download_url'] != url or metadata['size'] != len(payload)
                         or metadata.get('digest') not in (None, f"sha256:{receipt['sha256']}")):
            raise ValueError('publisher_receipt_mismatch')
        publisher_time(receipt)
        files[name], payloads[name] = receipt, payload
    return files, payloads, data


def finished_games(data):
    try:
        rows = csv.reader(io.StringIO(data.decode('utf-8'), newline=''), strict=True)
        if next(rows, None) != ['game_id']:
            raise ValueError
        games = {}
        for line, row in enumerate(rows, 2):
            if (len(row) != 1 or not re.fullmatch(r'[0-9]{4}_[0-9]{2}_[A-Z]+_[A-Z]+', row[0])
                    or row[0] in games or rows.line_num != line):
                raise ValueError
            games[row[0]] = line
        if not games:
            raise ValueError
        return games
    except (ValueError, csv.Error):
        raise ValueError('malformed_finished_game_list') from None


def completion_review(games, schedule, teams, released):
    evidence = {}
    for (provider, source_id), matches in games.items():
        if provider != 'nflverse' or len(matches) != 1 or matches[0]['collision']:
            continue
        game = matches[0]
        captured = schedule.get(source_id)
        if (captured is None
                or captured['context'] != (game['season'], game['season_type'], game['week'])
                or captured['home'] != teams[game['home_team_id']]
                or captured['away'] != teams[game['away_team_id']]):
            reason = 'completion_schedule_mismatch'
        elif game['status'] == 'FINAL':
            reason = None
        elif source_id not in released:
            reason = 'completion_evidence_missing'
        elif None in captured['scores']:
            reason = 'completion_schedule_scores_missing'
        else:
            reason = None
        evidence[source_id] = {
            'game_status': game['status'], 'schedule_record': captured,
            'finished_list_line': released.get(source_id), 'deferred_reason': reason,
        }
    return evidence


def stage_capture(run, archive, files, payloads, manifest_bytes):
    for name, payload in payloads.items():
        stored = capture(archive, payload)
        os.link(stored, run / name)
    (run / 'manifest.json').write_bytes(manifest_bytes)
    private_json(run / 'acquisition.json', {
        'captured_at': datetime.now(timezone.utc).isoformat(), 'files': files,
        'manifest_sha256': digest(manifest_bytes),
    })


def publisher_time(receipt):
    value = (receipt.get('publisher_metadata') or {}).get('updated_at')
    if not value:
        return None
    stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if stamp.utcoffset() is None:
        raise ValueError('publisher_timestamp_timezone_required')
    return stamp


def freshness_blockers(files, previous):
    blockers = set()
    for name, receipt in files.items():
        current = publisher_time(receipt)
        observations = [(publisher_time(old[name]), old[name]['sha256']) for old in previous if name in old]
        observations = [(stamp, sha) for stamp, sha in observations if stamp is not None]
        if not observations:
            continue
        latest = max(stamp for stamp, _ in observations)
        latest_hashes = {sha for stamp, sha in observations if stamp == latest}
        if receipt['sha256'] in latest_hashes:
            continue
        if current is None or current < latest:
            blockers.add(f'older_or_unverified_capture:{name}')
        elif current == latest:
            blockers.add(f'conflicting_publisher_revision:{name}')
        if any(sha == receipt['sha256'] for _, sha in observations):
            blockers.add(f'superseded_capture_replay:{name}')
    return sorted(blockers)


def build_review(run, snapshot, target, seasons, files, prior_captures, *,
                 revisions, baseline_path=None, raw_statistics=None):
    if snapshot['version'] != 2 or snapshot['seasons'] != list(seasons):
        raise ValueError('exact_v2_baseline_required')
    teams, aliases, games = load_identities(snapshot)
    mappings, pointers, canonical_games = load_player_baseline(snapshot, teams, games)
    manifest = run / 'manifest.json'
    manifest_bytes = manifest.read_bytes()
    stats = [run / f'stats_player_week_{year}.csv' for year in seasons]
    schedule = run / 'games.csv'
    details = {}
    validation = validate(stats, schedule, json.loads(manifest_bytes), seasons=seasons, details=details,
                          strict_csv=True, canonical_aliases={code: teams[uid] for code, uid in aliases.items()})
    hashes = {name: receipt['sha256'] for name, receipt in files.items()}
    if any(hashes.get(row['file']) != row['sha256'] for row in validation['sources']):
        raise ValueError('validator_source_mismatch')
    finished_bytes = read_input(run / FINISHED)
    if digest(finished_bytes) != hashes[FINISHED]:
        raise ValueError('finished_game_list_changed')
    completion = completion_review(games, details['schedule_evidence'], teams, finished_games(finished_bytes))
    eligible_games = {key for key, entry in completion.items() if entry['deferred_reason'] is None}
    events = defaultdict(set)
    blockers = set(freshness_blockers(files, prior_captures))
    stat_names = {file.name for file in stats}
    for event in details['events']:
        events[event['source'], event['line']].add(event['code'])
        if event['blocked'] and (event['source'] not in stat_names or event['line'] is None
                                 or event['code'] not in WEEKLY_ROW_ISSUES):
            blockers.add(event['code'])
    if validation['issues'].get('license_unresolved'):
        blockers.add('source_rights_unresolved')

    if any(name != f"stats_player_week_{row['season']}.csv" for name, _, row in details['statistics']):
        blockers.add('row_season_does_not_match_asset')

    keys = {row['player_id'] for _, _, row in details['statistics'] if GSIS_ID.fullmatch(row['player_id'])}
    findings = cohort_mapping_findings(snapshot, mappings, keys)
    missing = sorted(key for key, reason in findings.items() if reason == 'missing_canonical_player')
    proposals = {}
    identity_holds = {}
    if missing and not blockers:
        allowlist = run / f'new-gsis-{fingerprint(missing)}.json'
        if not allowlist.exists():
            private_json(allowlist, missing)
        if json.loads(allowlist.read_bytes()) != missing:
            raise ValueError('generated_identity_allowlist_changed')
        baseline_path = baseline_path or run / 'identities-v2.json'
        # Use the existing weekly-only rules and immutable evidence replay.
        admitted = admission_plan(stats, schedule, None, manifest, digest(manifest_bytes),
                                  baseline_path, digest(baseline_path.read_bytes()),
                                  allowlist, seasons=seasons, weekly_only=True,
                                  eligible_games=eligible_games)
        if admitted['status'] == 'blocked':
            blockers.add('identity_plan_integrity_blocked')
        for row in admitted['cohort']:
            key = row['gsis_id']
            if row['classification'] == 'new_eligible_for_review' and not blockers:
                proposals[key] = {
                    'gsis_id': key, 'proposed_player_id': str(uuid5(NAMESPACE_URL, f'nfl-research/dry-run/gsis/{key}')),
                    'weekly_evidence': row['weekly_evidence'],
                }
            else:
                identity_holds[key] = row['reasons']

    records = {(row['source'], row['line']): row for row in details['records'].values()}
    duplicates = Counter((row['player_id'], row['game_id']) for _, _, row in details['statistics'])
    results = defaultdict(list)
    observed = set()
    for name, line, row in details['statistics']:
        key = row['player_id']
        reference = {**locator(name, line, row, hashes), 'gsis_id': key, 'source_game_id': row['game_id']}
        record = records.get((name, line))
        reasons = set(events[name, line])
        if name != f"stats_player_week_{row['season']}.csv":
            reasons.add('row_season_does_not_match_asset')
        if not GSIS_ID.fullmatch(key):
            reasons.add('missing_or_invalid_gsis')
        if duplicates[key, row['game_id']] > 1 and GSIS_ID.fullmatch(key):
            reasons.add('duplicate_player_game')
        context, problem = canonical_context(row, record, aliases, games)
        if problem:
            reasons.add(problem)
        if record is None or record['invalid'] or None in record['values'].values():
            reasons.add('incomplete_record')
        completion_reason = completion.get(row['game_id'], {}).get('deferred_reason')
        if (completion_reason == 'completion_schedule_mismatch'
                and reasons <= {'unmatched_schedule_record', 'game_context_mismatch', 'incomplete_record'}):
            results['deferred'].append({**reference, 'reasons': [completion_reason]})
            continue
        identity_problem = findings.get(key)
        waiting = set(identity_holds.get(key, []))
        if identity_problem and identity_problem != 'missing_canonical_player':
            reasons.add(identity_problem)
        if completion_reason and not reasons:
            results['deferred'].append({**reference, **context, 'reasons': [completion_reason]})
            continue
        if identity_problem == 'missing_canonical_player' and key not in proposals:
            if waiting != {'insufficient_distinct_canonical_games'}:
                reasons.update(waiting or {'missing_canonical_player'})
        if reasons:
            results['quarantined'].append({**reference, 'reasons': sorted(reasons)})
            continue
        game = canonical_games[context['game_id']]
        reasons = []
        if identity_problem and key not in proposals:
            reasons.append('insufficient_distinct_canonical_games')
        if blockers:
            reasons.append('capture_blocked')
        if reasons:
            results['deferred'].append({**reference, **context, 'game_status': game['status'], 'reasons': reasons})
            continue
        player_id = next(iter(mappings.get(('gsis', key), ())), None)
        candidate = {
            **context, 'player_key': f'nflverse:gsis:{key}', 'canonical_player_id': player_id,
            'proposed_player_id': proposals[key]['proposed_player_id'] if player_id is None else None,
            'statistics': record['values'], 'game_status': game['status'], 'provenance': reference,
            'definition_version': ACCEPTED_DEFINITION,
        }
        pointer = pointers.get((player_id, context['game_id']))
        if player_id is not None:
            observed.add((player_id, context['game_id']))
        candidate['content_sha256'] = fingerprint({field: candidate[field] for field in (
            'player_key', 'canonical_player_id', 'game_id', 'team_id', 'opponent_team_id',
            'season', 'season_type', 'week', 'statistics', 'definition_version',
        )})
        if pointer and (pointer['revision_id'] is None or not pointer['context_valid']
                        or pointer['team_id'] != context['team_id']):
            results['quarantined'].append({**reference, 'reasons': ['accepted_context_or_retraction_conflict']})
            continue
        if raw_statistics is not None:
            raw_statistics[name, line] = row
        comparison = compare_accepted(candidate, pointer)
        if comparison['action'] == 'correction_candidate' and not correction_is_fresh(
                pointer, files[name], revisions):
            results['quarantined'].append({**reference, 'reasons': ['correction_freshness_unverified']})
            continue
        results[comparison['action']].append({'candidate': candidate, 'comparison': comparison})
    categories = {key: results[key] for key in (
        'new_candidate', 'correction_candidate', 'unchanged_accepted_record', 'deferred', 'quarantined',
    )}
    payload = {
        'mode': 'routine', 'prepare_only': True, 'target': target, 'completion_evidence': completion,
        'seasons': list(seasons), 'status': 'blocked' if blockers else 'prepared',
        'blockers': sorted(blockers), 'sources': files,
        'manifest_sha256': digest(manifest_bytes), 'canonical_snapshot_sha256': snapshot['snapshot_sha256'],
        'accepted_baseline_sha256': fingerprint(snapshot['accepted_player_baseline']),
        'new_identity_candidates': [proposals[key] for key in sorted(proposals)],
        'existing_eligible_players': sorted({entry['candidate']['canonical_player_id']
                                             for key in ('new_candidate','correction_candidate','unchanged_accepted_record')
                                             for entry in categories[key] if entry['candidate']['canonical_player_id']}),
        'counts': {key: len(value) for key, value in categories.items()},
        'records': categories,
        'missing_prior_records': [{'player_id': key[0], 'game_id': key[1], 'revision_id': pointer['revision_id']}
                                  for key, pointer in sorted(pointers.items()) if pointer['revision_id'] and key not in observed],
    }
    return {**payload, 'review_sha256': fingerprint(payload)}


def correction_is_fresh(pointer, current, revisions):
    previous = revisions.get(pointer['revision_id'])
    old_time = publisher_time(previous) if previous else None
    new_time = publisher_time(current)
    return (old_time and new_time and new_time > old_time and previous['sha256'] == pointer['source_sha256']
            and current['sha256'] != previous['sha256'] and current['url'] == previous['url'])


def state_directory(production):
    variable = 'NFL_PLAYER_ROUTINE_PROD_STATE_DIR' if production else 'NFL_PLAYER_ROUTINE_STATE_DIR'
    if path := os.environ.get(variable):
        return Path(path).expanduser()
    name = 'player-updater-prod' if production else 'player-updater'
    return Path.home() / '.local/state/nfl-research-private' / name


def summary(review):
    counts = review['counts']
    lines = [
        f"Player data dry run: {review['status']} ({review['mode']})",
        f"Eligible players: {len(review['existing_eligible_players'])} canonical, "
        f"{len(review['new_identity_candidates'])} UUID proposals",
        f"Statistics: {counts['new_candidate']} new, {counts['correction_candidate']} corrected, "
        f"{counts['unchanged_accepted_record']} unchanged",
        f"Deferred rows: {counts['deferred']}, unique games: "
        f"{len({row['source_game_id'] for row in review['records']['deferred']})}",
        f"Quarantined rows: {counts['quarantined']}",
        f"Prior selections without eligible observations: {len(review['missing_prior_records'])}",
        f"Review SHA-256: {review['review_sha256']}",
    ]
    for category in ('deferred', 'quarantined'):
        reasons = Counter(reason for row in review['records'][category] for reason in row['reasons'])
        lines.extend(f'{category.capitalize()} {reason}: {count}' for reason, count in sorted(reasons.items()))
    lines.extend(f'Source {name}: {receipt["sha256"]}' for name, receipt in sorted(review['sources'].items()))
    lines.extend(f'Blocker: {reason}' for reason in review['blockers'])
    return '\n'.join(lines) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--production', action='store_true', help='Use the private nfl-research-prod deployment')
    parser.add_argument('--season', type=int, choices=SEASONS)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--dry-run', action='store_true')
    mode.add_argument('--recover', metavar='RUN_ID')
    mode.add_argument('--check-writers', action='store_true', help='Check the restricted logins in read-only transactions')
    mode.add_argument('--provision-dev-writers', action='store_true', help='Provision missing development writer logins')
    parser.add_argument('--manifest', type=Path)
    parser.add_argument('--manifest-sha256')
    parser.add_argument('--state-dir', type=Path)
    args = parser.parse_args(argv)
    project = development.PRODUCTION_PROJECT if args.production else development.PROJECT
    if (args.manifest is None) != (args.manifest_sha256 is None):
        parser.error('--manifest and --manifest-sha256 must be supplied together')
    if (args.recover or args.check_writers or args.provision_dev_writers) and (args.season or args.manifest):
        parser.error('This operation does not accept --season or --manifest.')
    if args.production and args.provision_dev_writers:
        parser.error('--provision-dev-writers is development only')
    seasons = (args.season,) if args.season else SEASONS
    original_umask = os.umask(0o077)
    try:
        from ingestion.player_stats.routine_apply import routine_lock, recover_run
        if args.check_writers:
            from ingestion.player_stats.production_setup import check_writers
            check_writers(project)
            return 0
        root = args.state_dir or state_directory(args.production)
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        info = root.stat()
        if root.is_symlink() or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise ValueError('private_state_directory_required')
        with nullcontext() if args.dry_run else routine_lock(root):
            if args.recover:
                print(recover_run(root, args.recover, project))
                return 0
            if args.provision_dev_writers:
                from ingestion.player_stats.production_setup import provision_development
                provision_development(root)
                return 0
            return run_update(args, seasons, root, project)
    except (EOFError, KeyboardInterrupt):
        print('Player update interrupted. Review any pending journal before retrying.', file=sys.stderr)
        return 130
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError, SQLAlchemyError) as error:
        reason = str(error) if isinstance(error, (ValueError, AcquisitionError)) and re_safe_reason(str(error)) else type(error).__name__
        print(f'Player update stopped ({reason}). Inspect the private capture and phase journals.', file=sys.stderr)
        return 2
    finally:
        os.umask(original_umask)


def run_update(args, seasons, root, project):
    from ingestion.player_stats.routine_apply import apply_run, outstanding_journals, source_revisions
    if not args.dry_run and outstanding_journals(root):
        raise ValueError('indeterminate_run_requires_recovery')
    run = Path(tempfile.mkdtemp(prefix='run-', dir=root))
    if args.manifest:
        files, payloads, manifest = replay_sources(seasons, args.manifest, args.manifest_sha256)
    else:
        files, payloads = acquire_sources(seasons, fetch)
        manifest = (json.dumps({'version': 1, 'files': files}, sort_keys=True) + '\n').encode()
    stage_capture(run, root / 'artifacts', files, payloads, manifest)
    snapshot, target = selected_snapshot(seasons, project)
    private_json(run / 'identities-v2.json', snapshot)
    previous = []
    for path in sorted(root.glob('run-*/review.json')):
        if path.parent != run:
            old = json.loads(path.read_bytes())
            if old['status'] == 'prepared' and old['target'].get('compose_project', development.PROJECT) == project:
                previous.append(old['sources'])
    revisions, history = source_revisions(root, project)
    previous.extend(history)
    review = build_review(run, snapshot, target, seasons, files, previous, revisions=revisions)
    if any(digest(read_input(run / name)) != receipt['sha256'] for name, receipt in files.items()):
        raise ValueError('capture_changed_during_review')
    if (run / 'manifest.json').read_bytes() != manifest:
        raise ValueError('manifest_changed_during_review')
    current, current_target = selected_snapshot(seasons, project)
    if current['snapshot_sha256'] != snapshot['snapshot_sha256'] or current_target != target:
        raise ValueError('baseline_or_target_changed_during_review')
    private_json(run / 'review.json', review)
    output = summary(review)
    (run / 'review.txt').write_text(output)
    if args.dry_run:
        print(output, end='')
    else:
        counts = review['counts']
        print(f"Player statistics review {review['status']}. {counts['new_candidate']} new candidates, "
              f"{counts['correction_candidate']} corrections, {counts['deferred']} deferred, "
              f"{counts['quarantined']} quarantined.")
        for blocker in review['blockers']:
            print(f'Blocker: {blocker}')
    print(f'Private report: {run / "review.json"}')
    if not args.dry_run and review['status'] == 'prepared':
        if not (counts['new_candidate'] or counts['correction_candidate']):
            print('No eligible player changes to import.')
            return 0
        if target['revision'] != development.ROUTINE_SCHEMA:
            raise ValueError('routine_schema_revision_required')
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            raise ValueError('interactive_terminal_required')
        if input('Approve player import? [y/N] ').strip().lower() not in ('y', 'yes'):
            print('Player import declined.')
            return 4
        result = apply_run(run, snapshot, review, previous, revisions)
        print(f"Verified routine update: {result['admitted']} admitted, {result['selections']} statistics selections.")
    return int(review['status'] == 'blocked')


def re_safe_reason(reason):
    return reason and reason.isascii() and all(char.islower() or char.isdigit() or char == '_' for char in reason)


if __name__ == '__main__':
    raise SystemExit(main())
