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
from offline.player_stats import validate


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load_identities(raw):
    if (raw.get('version')!=1 or raw.get('kind')!='canonical_player_research_identities'
            or raw.get('snapshot_sha256')!=fingerprint({k:v for k,v in raw.items() if k!='snapshot_sha256'})
            or raw.get('origin')!={'kind':'postgres_read_only','role':'nfl_api','isolation':'REPEATABLE READ','transaction_read_only':True}
            or raw.get('player_identity_state')!='not_implemented' or raw.get('player_mappings')!=[]
            or raw.get('accepted_player_baseline_state')!='not_implemented'):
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


def prepare(stats_paths,schedule_path,manifest_path,identity_path,identity_sha256,*,players_path,
            snaps_paths=(),participation_paths=(),seasons=(),baseline_path=None,baseline_sha256=None):
    """No DB access; each archive and report is fully bound into the candidate fingerprint."""
    paths=[Path(p) for p in stats_paths]+[Path(schedule_path),Path(manifest_path),Path(identity_path),Path(players_path)]
    paths += [Path(p) for p in snaps_paths]+[Path(p) for p in participation_paths]
    if baseline_path:paths.append(Path(baseline_path))
    # Capture before/after validation; fail closed if inputs changed during preparation.
    blobs={str(p):p.read_bytes() for p in paths}
    identity=json.loads(blobs[str(Path(identity_path))])
    if digest(blobs[str(Path(identity_path))])!=identity_sha256:
        raise ValueError('identity_export_hash_changed')
    teams,aliases,games=load_identities(identity)
    manifest=json.loads(blobs[str(Path(manifest_path))])
    details={}
    validation=validate(stats_paths,schedule_path,manifest,players_path=players_path,snaps_paths=snaps_paths,
        participation_paths=participation_paths,seasons=seasons,details=details,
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
    errors=defaultdict(list)
    for event in details['events']:
        if event['source'] and event['line']:
            errors[(event['source'],event['line'])].append(event['code'])
    valid_by_location={(r['source'],r['line']):r for r in details['records'].values()}
    source_hashes={r['file']:r['sha256'] for r in validation['sources']}
    ready=[];quarantine=[];warnings=[]
    for source,line,row in details['statistics']:
        record=valid_by_location.get((source,line));reasons=[]
        if record is None:
            reasons=errors.get((source,line),['unresolved_statistics_record'])
        elif record['invalid'] or any(value is None for value in record['values'].values()):
            reasons=errors.get((source,line),['incomplete_metrics'])
        matches=games.get(('nflverse',row['game_id']),[])
        if len(matches)!=1 or (matches and matches[0]['collision']):
            reasons.append('missing_canonical_game' if not matches else 'ambiguous_canonical_game')
        elif record is not None:
            game=matches[0];own=aliases.get(row['team']);other=aliases.get(row['opponent_team'])
            if own is None or other is None:
                reasons.append('unresolved_canonical_team_alias')
            elif (record['context']!=(game['season'],game['season_type'],game['week'])
                  or {own,other}!={game['home_team_id'],game['away_team_id']}):
                reasons.append('canonical_game_context_mismatch')
        locator={'source_file':source,'source_line':line,'source_sha256':source_hashes.get(source),
                 'source_record_sha256':record_hash(row),'source_player_id':row['player_id'],
                 'source_game_id':row['game_id']}
        if reasons:
            quarantine.append({**locator,'reasons':sorted(set(reasons))})
            continue
        player_key='nflverse:gsis:'+row['player_id']
        content={'player_key':player_key,'canonical_player_id':None,'identity_state':'provisional',
            'game_id':game['id'],'team_id':own,'opponent_team_id':other,
            'season':game['season'],'season_type':game['season_type'],'week':game['week'],
            'position':row.get('position') or None,'statistics':record['values'],
            'definition_version':'recorded_player_basic_12_v1'}
        ready.append({**content,'content_sha256':fingerprint(content),'provenance':locator,
            'player_display_name':row['player_display_name'],
            'scheduled_kickoff_utc':game['scheduled_kickoff_utc'],'game_status':game['status'],
            'game_source_artifact_id':game['source_artifact_id'],
            'game_source_record_sha256':game['source_record_sha256'],
            'completion_before_cutoff_verified':False,'historical_pregame_snapshot_verified':False})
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
    if baseline_path:
        missing=[{'player_key':k[0],'game_id':k[1],'action':'missing_from_current_candidate_no_deletion_proposed'}
                 for k in sorted(set(previous)-{(r['player_key'],r['game_id']) for r in ready})]
        if missing:warnings.append('prior_candidate_records_missing_not_deleted')
    blockers=['accepted_player_identity_schema_unavailable','accepted_player_statistics_baseline_unavailable']
    if validation['status']=='blocked':blockers.append('offline_validation_integrity_blocked')
    if validation['issues'].get('license_unresolved'):blockers.append('source_rights_unresolved')
    if not ready:blockers.append('no_ready_recorded_statistics')
    if quarantine:warnings.append('quarantined_records_not_silently_discarded')
    if validation['status']!='valid':warnings.append('source_or_participation_coverage_incomplete')
    if any(r['scheduled_kickoff_utc'] is None for r in ready):warnings.append('canonical_kickoff_unknown')
    archives=[]
    for path in sorted(paths,key=lambda p:(p.name,str(p))):
        data=blobs[str(path)]
        archives.append({'file':path.name,'sha256':digest(data),'bytes':len(data),'archive':'inputs/'+digest(data)+'.bin'})
    payload={'version':1,'operation':'PREPARE_ONLY','status':'blocked' if validation['status']=='blocked' else 'prepared_with_blockers',
        'identity_export_sha256':identity_sha256,'canonical_snapshot_sha256':identity['snapshot_sha256'],
        'player_identity_state':'provisional_no_internal_player_records_created',
        'accepted_baseline_state':'unavailable','comparison_scope':comparison,
        'input_archives':archives,'validation':validation,'recorded_statistics_candidates':ready,'quarantined_records':quarantine,
        'input_rejections':[e for e in details['events'] if e['blocked'] and (not e['line'] or e['code']=='malformed_csv_row')],
        'proposed_changes':changes,'missing_prior_records':missing,'blockers':sorted(blockers),'warnings':sorted(warnings),
        'counts':{'ready_recorded_statistics':len(ready),'quarantined_statistics_rows':len(quarantine),
                  'provisional_players':len({r['player_key'] for r in ready}),
                  'proposed_changes':dict(sorted(Counter(c['action'] for c in changes).items()))},
        'appearance_eligibility_approved':False,
        'not_approved':True,'not_imported':True,'historical_conditions_verified':False}
    return {**payload,'candidate_id':fingerprint(payload)},blobs


def review(candidate):
    c=candidate['counts'];v=candidate['validation']['counts']
    return '\n'.join(['# Player candidate review — PREPARE ONLY','',f"Candidate: `{candidate['candidate_id']}`",'',
        f"Status: **{candidate['status']}**. Not approved. Not imported.",'',
        f"Ready recorded-stat rows: {c['ready_recorded_statistics']}; quarantined rows: {c['quarantined_statistics_rows']}.",
        f"Provisional players: {c['provisional_players']}. No internal player UUIDs were created.",
        f"Participation without statistics: {v['confirmed_participation_without_statistics']}; unknown participation: {v['unknown_participation']}.",'',
        'Comparison: '+candidate['comparison_scope']+'. Accepted player baseline is unavailable.',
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
