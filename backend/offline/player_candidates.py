"""Prepare-only player candidates from pinned local evidence and canonical identities."""
import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from uuid import UUID

from ingestion.validation import TEAM_CODES, record_hash
from offline.player_identities import fingerprint
from offline.player_stats import GSIS_ID, METRICS, validate

ACCEPTED_DEFINITION = 'nflverse_weekly_recorded_v1'
HEX = re.compile(r'[0-9a-f]{64}')
WEEKLY_ROW_ISSUES = {
    'invalid_player_record', 'invalid_statistic', 'inconsistent_statistic',
    'duplicate_player_game', 'ambiguous_game_match', 'game_context_mismatch',
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def exact_gsis_allowlist(data):
    keys = json.loads(data)
    if (not isinstance(keys, list) or not keys
            or any(not isinstance(key, str) or not GSIS_ID.fullmatch(key) for key in keys)
            or len(set(keys)) != len(keys)):
        raise ValueError('nonempty_unique_exact_gsis_allowlist_required')
    return set(keys)


def cohort_mapping_findings(identity, mappings, selected):
    gsis = [row for row in identity['player_mappings'] if row['namespace'] == 'gsis']
    counts = Counter(row['external_id'] for row in gsis)
    reverse = defaultdict(set)
    for row in gsis:
        reverse[row['player_id']].add(row['external_id'])
    findings = {}
    for key in sorted(selected):
        matches = mappings.get(('gsis', key), set())
        if not matches:
            findings[key] = 'missing_canonical_player'
        elif len(matches) != 1:
            findings[key] = 'ambiguous_canonical_player'
        elif counts[key] != 1 or len(reverse[next(iter(matches))]) != 1:
            findings[key] = 'duplicate_canonical_gsis_mapping'
    return findings


def load_identities(raw):
    if (raw.get('version') not in (1, 2) or raw.get('kind')!='canonical_player_research_identities'
            or raw.get('snapshot_sha256')!=fingerprint({k:v for k,v in raw.items() if k!='snapshot_sha256'})
            or raw.get('origin')!={'kind':'postgres_read_only','role':'nfl_api','isolation':'REPEATABLE READ','transaction_read_only':True}
    ):
        raise ValueError('unsupported_or_changed_identity_export')
    if raw['version'] == 1 and (raw.get('player_identity_state') != 'not_implemented'
            or raw.get('player_mappings') != []
            or raw.get('accepted_player_baseline_state') != 'not_implemented'
            or 'accepted_player_baseline' in raw):
        raise ValueError('unsupported_or_changed_identity_export')
    if raw['version'] == 2 and (raw.get('player_identity_state') != 'projected'
            or raw.get('accepted_player_baseline_state') != 'projected'
            or not isinstance(raw.get('player_mappings'), list)
            or not isinstance(raw.get('accepted_player_baseline'), list)):
        raise ValueError('unsupported_or_changed_identity_export')
    teams, codes = {}, set()
    for team in raw['teams']:
        uid=str(UUID(team['id']))
        if uid in teams or team['code'] in codes or team['code'] not in TEAM_CODES:
            raise ValueError('canonical_team_collision')
        teams[uid]=team['code'];codes.add(team['code'])
    aliases={}
    for alias in raw['aliases']:
        if alias['provider']!='nflverse':
            continue
        code,uid=alias['source_team_code'],str(UUID(alias['team_id']))
        if code in aliases or uid not in teams:
            raise ValueError('canonical_alias_collision')
        aliases[code]=uid
    games=defaultdict(list);used=Counter(g['id'] for g in raw['games'])
    for game in raw['games']:
        str(UUID(game['id']))
        str(UUID(game['source_artifact_id']))
        if (not isinstance(game['source_game_id'],str) or not game['source_game_id'].strip()
                or not re.fullmatch(r'[0-9a-f]{64}',game['source_record_sha256'])):
            raise ValueError('invalid_canonical_provenance')
        if (game['home_team_id'] not in teams or game['away_team_id'] not in teams
                or game['home_team_id']==game['away_team_id'] or game['status'] not in ('UNKNOWN','FINAL')
                or type(game['season']) is not int or game['season'] not in raw['seasons']
                or game['season_type'] not in ('REG','POST') or type(game['week']) is not int or game['week']<1):
            raise ValueError('invalid_canonical_game')
        kickoff=game['scheduled_kickoff_utc']
        if kickoff is not None and datetime.fromisoformat(kickoff.replace('Z','+00:00')).utcoffset() is None:
            raise ValueError('naive_canonical_kickoff')
        item={**game,'collision':used[game['id']]>1}
        games[(game['provider'],game['source_game_id'])].append(item)
    return teams,aliases,games


def load_player_baseline(identity, teams, games):
    """Validate the pinned projection and keep withdrawn selections distinguishable."""
    player_ids = set()
    mappings = defaultdict(set)
    for mapping in identity['player_mappings']:
        player_id = str(UUID(mapping['player_id']))
        if player_id != mapping['player_id']:
            raise ValueError('invalid_canonical_player_id')
        player_ids.add(player_id)
        namespace, external_id = mapping['namespace'], mapping['external_id']
        if namespace is None and external_id is None:
            continue
        if not all(isinstance(value, str) and value.strip() for value in (namespace, external_id)):
            raise ValueError('invalid_player_mapping')
        mappings[(namespace, external_id)].add(player_id)

    games_by_id = {game['id']: game for group in games.values() for game in group}
    pointers = {}
    for row in identity['accepted_player_baseline']:
        key = row['player_id'], row['game_id']
        game = games_by_id.get(row['game_id'])
        if (key in pointers or row['player_id'] not in player_ids or game is None or game['collision']
                or type(row['generation']) is not int or row['generation'] < 1):
            raise ValueError('invalid_accepted_player_pointer')
        if row['revision_id'] is None:
            if row['generation'] < 2 or any(row[field] is not None for field in (
                    'team_id', 'context_valid', 'source_artifact_id', 'content_sha256', *METRICS)):
                raise ValueError('invalid_retracted_player_pointer')
        else:
            str(UUID(row['revision_id']))
            str(UUID(row['source_artifact_id']))
            if (row['team_id'] not in teams or type(row['context_valid']) is not bool
                    or row['definition_version'] != ACCEPTED_DEFINITION
                    or (row['context_valid'] and row['team_id'] not in (game['home_team_id'], game['away_team_id']))
                    or any(type(row[field]) is not int for field in METRICS)
                    or type(row['source_line']) is not int or row['source_line'] < 2
                    or any(not HEX.fullmatch(row[field]) for field in (
                        'content_sha256', 'source_sha256', 'source_record_sha256'))):
                raise ValueError('invalid_accepted_player_revision')
        pointers[key] = row
    return mappings, pointers, games_by_id


def compare_accepted(row, pointer):
    active = pointer if pointer and pointer['revision_id'] is not None else None
    statistics = row['statistics']
    changed = {
        name: {'before': active[name], 'after': value}
        for name, value in statistics.items() if active and active[name] != value
    }
    team_changed = active is not None and active['team_id'] != row['team_id']
    return {
        'player_key': row['player_key'], 'canonical_player_id': row['canonical_player_id'],
        'game_id': row['game_id'],
        'action': ('new_candidate' if not active else 'correction_candidate'
                   if changed or team_changed else 'unchanged_accepted_record'),
        'prior_selection_state': ('absent' if not pointer else 'retracted' if not active else 'accepted'),
        'accepted_revision_id': active['revision_id'] if active else None,
        'acceptance_generation': pointer['generation'] if pointer else None,
        'before_sha256': active['content_sha256'] if active else None,
        'after_sha256': row['content_sha256'],
        'source_revision_changed': active is not None and any(
            active[field] != row['provenance'][field]
            for field in ('source_sha256', 'source_record_sha256', 'source_line')
        ),
        'changed_statistics': changed,
        'changed_team': {'before': active['team_id'], 'after': row['team_id']} if team_changed else None,
    }


def canonical_context(row, record, aliases, games):
    matches = games.get(('nflverse', row['game_id']), [])
    if not matches:
        return None, 'missing_canonical_game'
    if len(matches) != 1 or matches[0]['collision']:
        return None, 'ambiguous_canonical_game'
    if record is None:
        return None, None
    game = matches[0]
    team, opponent = aliases.get(row['team']), aliases.get(row['opponent_team'])
    if team is None or opponent is None:
        return None, 'unresolved_canonical_team_alias'
    season, stage, week = record['context']
    if ((season, stage, week) != (game['season'], game['season_type'], game['week'])
            or {team, opponent} != {game['home_team_id'], game['away_team_id']}):
        return None, 'canonical_game_context_mismatch'
    return {
        'game_id': game['id'], 'season': season, 'season_type': stage, 'week': week,
        'team_id': team, 'opponent_team_id': opponent,
        'game_source_artifact_id': game['source_artifact_id'],
        'game_source_record_sha256': game['source_record_sha256'],
    }, None


def prepare(stats_paths,schedule_path,manifest_path,identity_path,identity_sha256,*,players_path,
            snaps_paths=(),participation_paths=(),seasons=(),baseline_path=None,baseline_sha256=None,
            raw_statistics=None, allowlist_path=None, allowlist_sha256=None):
    """No DB access; each archive and report is fully bound into the candidate fingerprint."""
    if (allowlist_path is None) != (allowlist_sha256 is None):
        raise ValueError('allowlist_path_and_hash_required')
    paths = [Path(p) for p in (*stats_paths, schedule_path, manifest_path, identity_path)]
    paths += [Path(p) for p in (players_path, allowlist_path) if p is not None]
    paths += [Path(p) for p in snaps_paths]+[Path(p) for p in participation_paths]
    if baseline_path:paths.append(Path(baseline_path))
    # Capture before/after validation; fail closed if inputs changed during preparation.
    blobs={str(p):p.read_bytes() for p in paths}
    identity=json.loads(blobs[str(Path(identity_path))])
    if digest(blobs[str(Path(identity_path))])!=identity_sha256:
        raise ValueError('identity_export_hash_changed')
    selected = None
    if allowlist_path is not None:
        allowlist_bytes = blobs[str(Path(allowlist_path))]
        if digest(allowlist_bytes) != allowlist_sha256:
            raise ValueError('allowlist_hash_changed')
        selected = exact_gsis_allowlist(allowlist_bytes)
        if identity['version'] != 2:
            raise ValueError('cohort_requires_v2_identity_export')
    teams,aliases,games=load_identities(identity)
    projected = identity['version'] == 2
    if bool(baseline_path) != bool(baseline_sha256):
        raise ValueError('baseline_hash_and_path_required')
    if projected:
        if baseline_path:
            raise ValueError('prior_candidate_comparison_requires_legacy_export')
        mappings, pointers, canonical_games = load_player_baseline(identity, teams, games)
        if set(seasons) - set(identity['seasons']):
            raise ValueError('requested_season_outside_identity_export')
    manifest_bytes = blobs[str(Path(manifest_path))]
    manifest = json.loads(manifest_bytes)
    manifest_sha256 = digest(manifest_bytes) if selected is not None else None
    details={}
    validation=validate(stats_paths,schedule_path,manifest,players_path=players_path,snaps_paths=snaps_paths,
        participation_paths=participation_paths,seasons=seasons,details=details, strict_csv=selected is not None,
        canonical_aliases={code:teams[uid] for code,uid in aliases.items()})
    # Bind the validator's exact read receipts to archived bytes as well as checking
    # files before/after. A transient replacement restored before the second read
    # must not mix validated records with a different archived source.
    for receipt in validation['sources']:
        captured=[data for path,data in blobs.items() if Path(path).name==receipt['file']]
        if not captured or any(digest(data)!=receipt['sha256'] for data in captured):
            raise ValueError('validator_source_archive_mismatch')
    for p in paths:
        if p.read_bytes()!=blobs[str(p)]:
            raise ValueError('input_changed_during_prepare')
    mapping_findings = cohort_mapping_findings(identity, mappings, selected) if selected is not None else {}
    excluded, seen = [], set()
    errors=defaultdict(list)
    for event in details['events']:
        if event['source'] and event['line']:
            errors[(event['source'],event['line'])].append(event['code'])
    valid_by_location={(r['source'],r['line']):r for r in details['records'].values()}
    source_hashes={r['file']:r['sha256'] for r in validation['sources']}
    ready=[];quarantine=[];warnings=[]
    for source,line,row in details['statistics']:
        key = row['player_id']
        if selected is not None and key not in selected:
            excluded.append({
                'source_file': source, 'source_line': line, 'source_player_id': key,
                'source_game_id': row['game_id'], 'validation_findings': sorted(set(errors[source, line])),
            })
            continue
        seen.add(key)
        if raw_statistics is not None:
            raw_statistics[source, line] = row
        record=valid_by_location.get((source,line));reasons=[]
        if record is None:
            reasons=errors.get((source,line),['unresolved_statistics_record'])
        elif record['invalid'] or any(value is None for value in record['values'].values()):
            reasons=errors.get((source,line),['incomplete_metrics'])
        context, problem = canonical_context(row, record, aliases, games)
        if problem:
            reasons.append(problem)
        if context:
            game = games[('nflverse', row['game_id'])][0]
            own, other = context['team_id'], context['opponent_team_id']
        locator={'source_file':source,'source_line':line,'source_sha256':source_hashes.get(source),
                 'source_record_sha256':record_hash(row),'source_player_id':row['player_id'],
                 'source_game_id':row['game_id']}
        player_id = None
        if selected is not None:
            locator.update(manifest_sha256=manifest_sha256,
                           allowlist_sha256=allowlist_sha256)
            if key in mapping_findings:
                reasons.append(mapping_findings[key])
        if projected and not reasons:
            matches = mappings.get(('gsis', row['player_id']), set())
            if len(matches) != 1:
                reasons.append('missing_canonical_player' if not matches else 'ambiguous_canonical_player')
            else:
                player_id = next(iter(matches))
                pointer = pointers.get((player_id, game['id']))
                if pointer and pointer['context_valid'] is False:
                    reasons.append('accepted_player_game_context_mismatch')
        if reasons:
            quarantine.append({**locator,'reasons':sorted(set(reasons))})
            continue
        player_key='nflverse:gsis:'+row['player_id']
        content={'player_key':player_key,'canonical_player_id':player_id,'identity_state':'canonical' if projected else 'provisional',
            'game_id':game['id'],'team_id':own,'opponent_team_id':other,
            'season':game['season'],'season_type':game['season_type'],'week':game['week'],
            'position':row.get('position') or None,'statistics':record['values'],
            'definition_version':ACCEPTED_DEFINITION if projected else 'recorded_player_basic_12_v1'}
        ready.append({**content,'content_sha256':fingerprint(content),'provenance':locator,
            'player_display_name':row['player_display_name'],
            'scheduled_kickoff_utc':game['scheduled_kickoff_utc'],'game_status':game['status'],
            'game_source_artifact_id':game['source_artifact_id'],
            'game_source_record_sha256':game['source_record_sha256'],
            'completion_before_cutoff_verified':False,'historical_pregame_snapshot_verified':False})
    if projected:
        key_counts = Counter((row['canonical_player_id'], row['game_id']) for row in ready)
        unique = []
        for row in ready:
            if key_counts[(row['canonical_player_id'], row['game_id'])] > 1:
                quarantine.append({**row['provenance'], 'reasons': ['duplicate_canonical_player_game']})
            else:
                unique.append(row)
        ready = unique
    ready.sort(key=lambda r:(r['player_key'],r['game_id']))
    quarantine.sort(key=lambda r:(r['source_file'],r['source_line']))
    previous={};comparison='unavailable';missing=[]
    if baseline_path:
        data=blobs[str(Path(baseline_path))]
        if not baseline_sha256 or digest(data)!=baseline_sha256:
            raise ValueError('baseline_hash_changed_or_missing')
        baseline=json.loads(data)
        if (baseline.get('candidate_id')!=fingerprint({k:v for k,v in baseline.items() if k!='candidate_id'}) or baseline.get('version')!=1 or baseline.get('operation')!='PREPARE_ONLY'
                or baseline.get('status')!='prepared_with_blockers' or baseline.get('not_imported') is not True):
            raise ValueError('invalid_candidate_baseline')
        for r in baseline['recorded_statistics_candidates']:
            key=r['player_key'],r['game_id']
            content={k:r[k] for k in ('player_key','canonical_player_id','identity_state','game_id','team_id','opponent_team_id',
                'season','season_type','week','position','statistics','definition_version')}
            if key in previous or r['content_sha256']!=fingerprint(content):
                raise ValueError('ambiguous_or_invalid_baseline_record')
            previous[key]=r
        by_source={(r['player_key'],r['provenance']['source_game_id']):r['game_id'] for r in previous.values()}
        for r in ready:
            prior_game=by_source.get((r['player_key'],r['provenance']['source_game_id']))
            if prior_game is not None and prior_game!=r['game_id']:
                raise ValueError('canonical_game_identity_changed')
        if baseline['canonical_snapshot_sha256']!=identity['snapshot_sha256']:
            warnings.append('canonical_snapshot_changed_since_prior_candidate')
        comparison='pinned_prior_candidate_not_accepted_statistics'
    changes=[]
    for row in ready:
        key=row['player_key'],row['game_id'];old=previous.get(key)
        action=('new_relative_to_prior_candidate' if old is None else 'unchanged_relative_to_prior_candidate'
                if old['content_sha256']==row['content_sha256'] else 'potential_correction_relative_to_prior_candidate') if baseline_path else 'provisional_insert_accepted_baseline_unknown'
        changes.append({'player_key':key[0],'game_id':key[1],'action':action,
            'before_sha256':old['content_sha256'] if old else None,'after_sha256':row['content_sha256'],
            'source_revision_changed':old is not None and old['provenance']!=row['provenance'],
            'changed_statistics':{field:{'before':old['statistics'][field],'after':value} for field,value in row['statistics'].items()
                                  if old and old['statistics'][field]!=value}})
    if projected:
        comparison = 'pinned_current_accepted_database_snapshot'
        changes = [compare_accepted(row, pointers.get((row['canonical_player_id'], row['game_id'])))
                   for row in ready]
        selected_scope = {(row['season'], row['season_type']) for row in validation['coverage']}
        incoming = {(row['canonical_player_id'], row['game_id']) for row in ready}
        selected_players = {uid for key in (selected or ()) if key not in mapping_findings
                            for uid in mappings['gsis', key]}
        for key, pointer in sorted(pointers.items()):
            if selected is not None and key[0] not in selected_players:
                continue
            game = canonical_games[key[1]]
            if (key not in incoming and pointer['revision_id'] is not None
                    and (game['season'], game['season_type']) in selected_scope):
                missing.append({'canonical_player_id': key[0], 'game_id': key[1],
                                'accepted_revision_id': pointer['revision_id'],
                                'acceptance_generation': pointer['generation'],
                                'action': 'missing_from_ready_candidates_no_deletion_proposed'})
        if missing:
            warnings.append('accepted_records_missing_from_ready_candidates_not_deleted')
    if baseline_path:
        missing=[{'player_key':k[0],'game_id':k[1],'action':'missing_from_current_candidate_no_deletion_proposed'}
                 for k in sorted(set(previous)-{(r['player_key'],r['game_id']) for r in ready})]
        if missing:warnings.append('prior_candidate_records_missing_not_deleted')
    blockers = (['research_only_inputs_no_acceptance'] if projected else
                ['accepted_player_identity_schema_unavailable','accepted_player_statistics_baseline_unavailable'])
    if selected is None:
        integrity_blocked = validation['status'] == 'blocked'
    else:
        weekly_files = {Path(path).name for path in stats_paths}
        integrity_blocked = any(
            event['blocked'] and (event['source'] not in weekly_files or event['line'] is None
                                  or event['code'] not in WEEKLY_ROW_ISSUES)
            for event in details['events']
        )
        if mapping_findings:
            blockers.append('invalid_cohort_identity_mappings')
        if selected - seen:
            blockers.append('allowlisted_gsis_without_source_rows')
    if integrity_blocked:
        blockers.append('offline_validation_integrity_blocked')
    if validation['issues'].get('license_unresolved'):blockers.append('source_rights_unresolved')
    if not ready:blockers.append('no_ready_recorded_statistics')
    if quarantine:warnings.append('quarantined_records_not_silently_discarded')
    if validation['status']!='valid':warnings.append('source_or_participation_coverage_incomplete')
    if any(r['scheduled_kickoff_utc'] is None for r in ready):warnings.append('canonical_kickoff_unknown')
    archives=[]
    for path in sorted(paths,key=lambda p:(p.name,str(p))):
        data=blobs[str(path)]
        archives.append({'file':path.name,'sha256':digest(data),'bytes':len(data),'archive':'inputs/'+digest(data)+'.bin'})
    payload={'version':identity['version'],'operation':'PREPARE_ONLY','status':'blocked' if validation['status']=='blocked' else 'prepared_with_blockers',
        'identity_export_sha256':identity_sha256,'canonical_snapshot_sha256':identity['snapshot_sha256'],
        'player_identity_state':'canonical_mappings' if projected else 'provisional_no_internal_player_records_created',
        'accepted_baseline_state':'pinned_snapshot' if projected else 'unavailable','comparison_scope':comparison,
        'input_archives':archives,'validation':validation,'recorded_statistics_candidates':ready,'quarantined_records':quarantine,
        'input_rejections':[e for e in details['events'] if e['blocked'] and (not e['line'] or e['code']=='malformed_csv_row')],
        'proposed_changes':changes,'missing_prior_records':missing,'blockers':sorted(blockers),'warnings':sorted(warnings),
        'counts':{'ready_recorded_statistics':len(ready),'quarantined_statistics_rows':len(quarantine),
                  'provisional_players':0 if projected else len({r['player_key'] for r in ready}),
                  **({'canonical_players':len({r['canonical_player_id'] for r in ready})} if projected else {}),
                  'proposed_changes':dict(sorted(Counter(c['action'] for c in changes).items()))},
        'appearance_eligibility_approved':False,
        'not_approved':True,'not_imported':True,'historical_conditions_verified':False}
    if selected is not None:
        payload.update(
            allowlist_sha256=allowlist_sha256,
            identity_evidence_mode='weekly_only' if players_path is None else 'registry_join',
            cohort_identity_findings=mapping_findings,
            missing_canonical_identities=[key for key, reason in mapping_findings.items()
                                          if reason == 'missing_canonical_player'],
            allowlisted_gsis_without_source_rows=sorted(selected - seen),
            excluded_non_cohort_records=sorted(excluded, key=lambda r: (r['source_file'], r['source_line'])),
        )
    return {**payload,'candidate_id':fingerprint(payload)},blobs


def review(candidate):
    c=candidate['counts'];v=candidate['validation']['counts']
    return '\n'.join(['# Player candidate review — PREPARE ONLY','',f"Candidate: `{candidate['candidate_id']}`",'',
        f"Status: **{candidate['status']}**. Not approved. Not imported.",'',
        f"Ready recorded-stat rows: {c['ready_recorded_statistics']}; quarantined rows: {c['quarantined_statistics_rows']}.",
        f"Canonical players: {c['canonical_players']}." if 'canonical_players' in c else
        f"Provisional players: {c['provisional_players']}. No internal player UUIDs were created.",
        f"Participation without statistics: {v['confirmed_participation_without_statistics']}; unknown participation: {v['unknown_participation']}.",'',
        'Comparison: '+candidate['comparison_scope']+'. Accepted baseline: '+candidate['accepted_baseline_state']+'.',
        'Historical completion/publication conditions are unverified; UNKNOWN status stays unchanged.','',
        '## Blockers','',*[f'- {s}' for s in candidate['blockers']],'','## Warnings','',
        *[f'- {s}' for s in candidate['warnings']],'','## Proposed changes','',
        '```json',json.dumps(c['proposed_changes'],sort_keys=True,indent=2),'```','',
        '## Quarantine reasons','',
        '```json',json.dumps(dict(sorted(Counter(reason for r in candidate['quarantined_records'] for reason in r['reasons']).items())),sort_keys=True,indent=2),'```','',
        'Complete quarantine, reconciliation, provenance and coverage are in candidate.json; source bytes are archived by hash.',''])


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stats',action='append',required=True,type=Path)
    parser.add_argument('--schedule',required=True,type=Path)
    parser.add_argument('--manifest',required=True,type=Path)
    parser.add_argument('--players',required=True,type=Path)
    parser.add_argument('--identities',required=True,type=Path)
    parser.add_argument('--identity-sha256',required=True)
    parser.add_argument('--snaps',action='append',default=[],type=Path)
    parser.add_argument('--participation',action='append',default=[],type=Path)
    parser.add_argument('--season',action='append',default=[],type=int)
    parser.add_argument('--baseline',type=Path)
    parser.add_argument('--baseline-sha256')
    parser.add_argument('--output-dir',required=True,type=Path)
    args=parser.parse_args(argv)
    if args.output_dir.exists():parser.error('New output directory required; no overwrite')
    try:
        candidate,blobs=prepare(args.stats,args.schedule,args.manifest,args.identities,args.identity_sha256,
            players_path=args.players,snaps_paths=args.snaps,participation_paths=args.participation,seasons=args.season,
            baseline_path=args.baseline,baseline_sha256=args.baseline_sha256)
        args.output_dir.mkdir(parents=True,exist_ok=False)
        archive=args.output_dir/'inputs';archive.mkdir()
        for data in blobs.values():
            path=archive/(digest(data)+'.bin')
            if not path.exists():path.write_bytes(data)
        (args.output_dir/'candidate.json').write_text(json.dumps(candidate,sort_keys=True,indent=2)+'\n')
        (args.output_dir/'review.md').write_text(review(candidate))
        (args.output_dir/'validation.json').write_text(json.dumps(candidate['validation'],sort_keys=True,indent=2)+'\n')
        print(f"{candidate['status']}: {candidate['counts']['ready_recorded_statistics']} recorded-stat rows; {candidate['counts']['quarantined_statistics_rows']} quarantined; not approved/imported")
        return 2 if candidate['status']=='blocked' else 1
    except (OSError,ValueError,KeyError,TypeError):
        parser.exit(2,'Preparation failed: unreadable, changed or unsupported inputs. No database access or acceptance occurred.\n')


if __name__=='__main__':
    raise SystemExit(main())
