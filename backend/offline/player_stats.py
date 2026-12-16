"""Offline player-stat integrity/coverage audit. Stdlib only; no database or network."""
import argparse
import csv
import hashlib
import io
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

from ingestion.validation import TEAM_CODES

METRICS = ('passing_yards', 'attempts', 'completions', 'passing_tds',
           'passing_interceptions', 'rushing_yards', 'carries', 'rushing_tds',
           'receiving_yards', 'receptions', 'targets', 'receiving_tds')
YARDS = {'passing_yards', 'rushing_yards', 'receiving_yards'}
CONTEXT = {'game_id', 'season', 'week', 'team', 'opponent_team', 'season_type'}
NULLS = {'', 'NA', 'NAN', 'NULL'}
GSIS_ID = re.compile(r'00-\d{7}', re.ASCII)
STATES = {'OFFENSE_CONFIRMED', 'ST_ONLY_CONFIRMED', 'OTHER_UNIT_CONFIRMED',
          'INACTIVE_REPORTED', 'DNP_REPORTED', 'UNKNOWN'}
EXITS = {'valid': 0, 'incomplete': 1, 'blocked': 2}


def integer(value, *, signed=False):
    if value is None or value.strip().upper() in NULLS:
        return None
    if len(value) > 40 or not re.fullmatch(r'-?\d+(?:\.\d+)?', value.strip()):
        raise ValueError('invalid_numeric_token')
    try:
        number = Decimal(value)
        if not number.is_finite() or number != number.to_integral_value() or not -(2**31) <= number < 2**31:
            raise ValueError('nonintegral_or_out_of_range')
        if not signed and number < 0:
            raise ValueError('negative_count')
        return int(number)
    except InvalidOperation as error:
        raise ValueError('invalid_number') from error


def official_url(value):
    if not isinstance(value, str):
        return False
    url = urlsplit(value)
    return (url.scheme == 'https' and not url.username and not url.password
            and url.hostname in ('github.com', 'raw.githubusercontent.com')
            and url.path.startswith('/nflverse/'))


class Audit:
    def __init__(self, manifest, seasons=(), example_limit=5, *, strict_csv=False):
        self.manifest = manifest
        self.seasons = set(seasons)
        self.limit = example_limit
        self.sources = []
        self.events = []
        self.issue_counts = Counter()
        self.examples = defaultdict(list)
        self.blocked = False
        self.incomplete = False
        self.strict_csv = strict_csv
        self.aliases = {team: team for team in TEAM_CODES}

    def issue(self, code, *, blocked=False, source=None, line=None, row=None, detail=None):
        self.issue_counts[code] += 1
        self.events.append({'code':code,'blocked':blocked,'source':source,'line':line,'detail':str(detail) if detail else None})
        self.blocked |= blocked
        self.incomplete |= not blocked
        if len(self.examples[code]) < self.limit:
            example = {'source': source, 'line': line}
            if row:
                example.update({k: str(row[k])[:160] for k in
                                ('player_id', 'gsis_id', 'pfr_player_id', 'game_id', 'team', 'week') if k in row})
            if detail:
                example['detail'] = str(detail)[:200]
            self.examples[code].append(example)

    def read(self, path, required, kind, *, exact_columns=False):
        path = Path(path)
        source = path.name
        try:
            data = path.read_bytes()
            meta = self.manifest['files'][source]
            sha = hashlib.sha256(data).hexdigest()
            if (meta.get('sha256') != sha or meta.get('bytes') != len(data)
                    or meta.get('kind') != kind or not official_url(meta.get('url'))):
                raise ValueError('source_receipt_mismatch')
            if meta.get('usage_scope') != 'research_only' or not isinstance(meta.get('attribution'), str) or not meta['attribution'].strip():
                raise ValueError('usage_or_attribution_required')
            license_status = meta.get('license_status')
            license_url = meta.get('license_url')
            if license_status not in ('documented', 'unresolved'):
                raise ValueError('license_status_required')
            if license_status == 'documented' and (not isinstance(license_url, str) or not license_url.startswith('https://')):
                raise ValueError('license_evidence_required')
            if license_status == 'unresolved':
                self.issue('license_unresolved', source=source)
            self.sources.append({'file': source, 'kind': kind, 'sha256': sha, 'bytes': len(data),
                                 'url': meta['url'], 'license_status': license_status,
                                 'license_url': license_url, 'attribution': meta['attribution'],
                                 'usage_scope': 'research_only', 'origin_status':'DECLARED'})
            if kind in ('team_map',):
                return json.loads(data)
            reader = csv.DictReader(io.StringIO(data.decode('utf-8-sig'), newline=''), strict=exact_columns or self.strict_csv)
            header = reader.fieldnames or []
            if (len(header) != len(set(header)) or not required <= set(header)
                    or exact_columns and set(header) != required):
                raise ValueError('required_or_duplicate_columns')
            result = []
            for line, row in enumerate(reader, 2):
                if None in row or any(value is None for value in row.values()):
                    self.issue('malformed_csv_row', blocked=True, source=source, line=line)
                else:
                    result.append((source, line, row))
            return result
        except (OSError, UnicodeError, ValueError, KeyError, TypeError, csv.Error):
            self.issue('unreadable_or_unverified_source', blocked=True, source=source)
            return {} if kind == 'team_map' else []

    def team(self, value):
        if value not in self.aliases:
            raise ValueError('unmapped_team')
        return self.aliases[value]

    def context(self, row, *, schedule=False):
        season, week = integer(row['season']), integer(row['week'])
        if season is None or not 1000 <= season <= 9999 or week is None or week < 1:
            raise ValueError('invalid_season_week')
        stage = row['game_type'] if schedule else row.get('season_type', row.get('game_type'))
        if (schedule or 'season_type' not in row) and stage in ('WC', 'DIV', 'CON', 'SB'):
            stage = 'POST'
        if stage not in ('REG', 'POST'):
            raise ValueError('invalid_season_type')
        # Do not split/guess the game-ID string or infer completion from the week.
        if not row['game_id'].strip():
            raise ValueError('missing_game_id')
        return season, stage, week


REGISTRY_EXTRACT_COLUMNS = {'gsis_id', 'display_name', 'original_source_line', 'original_record_sha256'}


def validate(stats_paths, schedule_path, manifest, *, players_path=None, registry_extract=False, snaps_paths=(),
             participation_paths=(), team_map_path=None, seasons=(), example_limit=5, details=None, strict_csv=False, canonical_aliases=None):
    audit = Audit(manifest, seasons, example_limit, strict_csv=strict_csv)
    if registry_extract and (not players_path or snaps_paths or participation_paths):
        raise ValueError('registry_extract_requires_weekly_statistics_only')
    if type(manifest.get('version')) is not int or manifest.get('version') != 1:
        audit.issue('unsupported_manifest', blocked=True)
    if canonical_aliases:
        for alias, canonical in canonical_aliases.items():
            if (canonical not in TEAM_CODES or not re.fullmatch(r'[A-Z]{2,3}', alias)
                    or alias in audit.aliases and audit.aliases[alias]!=canonical):
                audit.issue('invalid_canonical_alias', blocked=True)
            else:
                audit.aliases[alias]=canonical
    if team_map_path:
        mapping = audit.read(team_map_path, set(), 'team_map')
        try:
            if type(mapping['version']) is not int or mapping['version'] != 1 or mapping['provider'] != 'nflverse':
                raise ValueError('invalid_alias_map')
            seen = set()
            for entry in mapping['aliases']:
                alias, canonical = entry['source_team_code'], entry['canonical_team_code']
                if alias in seen or canonical not in TEAM_CODES or not re.fullmatch(r'[A-Z]{2,3}', alias):
                    raise ValueError('ambiguous_alias')
                if alias in audit.aliases and audit.aliases[alias] != canonical:
                    raise ValueError('conflicting_alias')
                seen.add(alias)
                audit.aliases[alias] = canonical
        except (KeyError, ValueError, TypeError):
            audit.issue('invalid_team_map', blocked=True)
    statistics = []
    for path in sorted(map(Path,stats_paths)):
        statistics.extend(audit.read(path, CONTEXT | set(METRICS) | {'player_id','player_name','player_display_name'}, 'stats_player'))
    years = set(audit.seasons)
    if not years:
        for _,_,row in statistics:
            try:
                year = integer(row['season'])
                if year is not None:
                    years.add(year)
            except ValueError:
                pass  # The full row validation below reports invalid season tokens.
    schedule = audit.read(schedule_path, {'game_id','season','week','game_type','home_team','away_team','home_score','away_score'}, 'schedule')
    games = defaultdict(list)
    schedule_evidence = {}
    for source, line, row in schedule:
        try:
            if integer(row['season']) not in years:
                continue
            context = audit.context(row, schedule=True)
            home, away = audit.team(row['home_team']), audit.team(row['away_team'])
            scores = [integer(row[k]) for k in ('home_score', 'away_score')]
            if home == away or (scores[0] is None) != (scores[1] is None):
                raise ValueError('invalid_schedule_sides_or_score_pair')
            games[row['game_id']].append((context, home, away, scores[0] is not None))
            if details is not None:
                schedule_evidence[row['game_id']] = {
                    'line': line, 'context': context, 'home': home, 'away': away, 'scores': scores,
                }
        except ValueError as error:
            audit.issue('invalid_schedule_record', blocked=True, source=source, line=line, row=row, detail=error)
    for game, matches in games.items():
        if len(matches) != 1:
            audit.issue('ambiguous_schedule_game', blocked=True, row={'game_id':game})
    registry = defaultdict(list)
    pfr = defaultdict(set)
    registry_rows = []
    if players_path:
        if registry_extract:
            registry_rows = audit.read(players_path, REGISTRY_EXTRACT_COLUMNS,
                                       'players_gsis_extract', exact_columns=True)
        else:
            registry_rows = audit.read(players_path, {'gsis_id','pfr_id'}, 'players')
        for source, line, row in registry_rows:
            gsis = row['gsis_id']
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,63}', gsis):
                audit.issue('invalid_registry_identity', blocked=True, source=source, line=line, row=row)
                continue
            registry[gsis].append(row)
            if row.get('pfr_id'):
                pfr[row['pfr_id']].add(gsis)
        for gsis, matches in registry.items():
            if len(matches) != 1:
                audit.issue('ambiguous_player_identity', blocked=True, row={'gsis_id':gsis})
    else:
        audit.issue('player_registry_not_provided')

    counts = Counter({key:0 for key in ('statistics_rows','valid_identified_player_game_records',
        'unidentified_records','duplicate_or_ambiguous_records','unmatched_schedule_records',
        'missing_or_invalid_statistics','invalid_statistics_records','missing_statistics_records',
        'confirmed_participation_with_statistics','confirmed_participation_without_statistics',
        'unknown_participation','reported_nonappearances','participation_conflicts',
        'unresolved_player_records','unique_identified_game_matches')})
    profiles = {f:Counter(known=0,missing=0,invalid=0,zero=0,negative=0) for f in METRICS}
    candidates = defaultdict(list)
    observed_games = set()
    scope = set()

    def match(row):
        context = audit.context(row)
        team = audit.team(row['team'])
        matches = games.get(row['game_id'], [])
        if not matches:
            return 'unmatched_schedule_record', context, team
        if len(matches) != 1:
            return 'ambiguous_game_match', context, team
        expected, home, away, _ = matches[0]
        if context != expected or team not in (home,away):
            return 'game_context_mismatch', context, team
        opponent = row.get('opponent_team', row.get('opponent'))
        if opponent is not None and audit.team(opponent) != (away if team==home else home):
            return 'game_context_mismatch', context, team
        return None, context, team

    for source, line, row in statistics:
        counts['statistics_rows'] += 1
        try:
            context = audit.context(row)
            if audit.seasons and context[0] not in audit.seasons:
                raise ValueError('outside_requested_seasons')
            scope.add(context[:2])
            problem, context, team = match(row)
            if problem:
                counts['unmatched_schedule_records'] += problem == 'unmatched_schedule_record'
                counts['duplicate_or_ambiguous_records'] += problem == 'ambiguous_game_match'
                audit.issue(problem, blocked=problem!='unmatched_schedule_record', source=source, line=line, row=row)
                continue
            observed_games.add(row['game_id'])
            if not row['player_id']:
                counts['unidentified_records'] += 1
                audit.issue('unidentified_player', source=source, line=line, row=row)
                continue
            if not GSIS_ID.fullmatch(row['player_id']):
                raise ValueError('invalid_player_id')
            if players_path and len(registry.get(row['player_id'], [])) != 1:
                counts['duplicate_or_ambiguous_records'] += len(registry.get(row['player_id'], [])) > 1
                counts['unresolved_player_records'] += 1
                audit.issue('unresolved_player_identity', source=source, line=line, row=row)
                continue
            values, invalid, absent = {}, False, False
            for field in METRICS:
                try:
                    value = integer(row[field], signed=field in YARDS)
                    values[field] = value
                    profiles[field]['known' if value is not None else 'missing'] += 1
                    profiles[field]['zero'] += value == 0
                    profiles[field]['negative'] += value is not None and value < 0
                    absent |= value is None
                except ValueError:
                    invalid = True
                    profiles[field]['invalid'] += 1
                    values[field] = None
                    audit.issue('invalid_statistic', blocked=True, source=source, line=line, row=row, detail=field)
            for smaller, larger in (('completions','attempts'),('receptions','targets')):
                if values[smaller] is not None and values[larger] is not None and values[smaller] > values[larger]:
                    invalid = True
                    audit.issue('inconsistent_statistic', blocked=True, source=source, line=line, row=row, detail=smaller)
            counts['invalid_statistics_records'] += invalid
            counts['missing_statistics_records'] += absent
            counts['missing_or_invalid_statistics'] += invalid or absent
            if absent:
                audit.issue('missing_statistic', source=source, line=line, row=row)
            candidates[(row['player_id'],row['game_id'])].append({'source':source,'line':line,'raw':row,
                'team':team,'context':context,'values':values,'invalid':invalid})
        except ValueError as error:
            audit.issue('invalid_player_record', blocked=True, source=source, line=line, row=row, detail=error)


    if not candidates:
        audit.issue('no_identified_statistics')
    for year in audit.seasons:
        if not any(s[0]==year for s in scope):
            audit.issue('requested_season_without_statistics', detail=year)
    records = {}
    for key, group in candidates.items():
        if len(group) > 1:
            counts['duplicate_or_ambiguous_records'] += len(group)
            for item in group:
                audit.issue('duplicate_player_game', blocked=True, source=item['source'], line=item['line'], row=item['raw'])
        else:
            records[key] = group[0]
            counts['unique_identified_game_matches'] += 1
            counts['valid_identified_player_game_records'] += not group[0]['invalid'] and all(v is not None for v in group[0]['values'].values())

    evidence = defaultdict(list)
    ambiguous_evidence = set()
    for paths, kind in ((snaps_paths,'snap_counts'),(participation_paths,'participation')):
        seen = Counter()
        required = ({'game_id','season','week','game_type','team','opponent','pfr_player_id','offense_snaps','defense_snaps','st_snaps'} if kind=='snap_counts'
                    else {'game_id','season','week','season_type','team','gsis_id','status','source_evidence'})
        for path in sorted(map(Path,paths)):
            for source, line, row in audit.read(path, required, kind):
                try:
                    context = audit.context(row)
                    if context[:2] not in scope:
                        continue
                    problem, context, team = match(row)
                    if problem:
                        audit.issue('participation_'+problem, blocked=True, source=source, line=line, row=row)
                        continue
                    if kind == 'snap_counts':
                        ids = pfr[row['pfr_player_id']]
                        if len(ids)!=1 or len(registry[next(iter(ids))])!=1:
                            audit.issue('unresolved_snap_player', source=source, line=line, row=row)
                            continue
                        identity = next(iter(ids))
                        snaps = [integer(row[k]) for k in ('offense_snaps','defense_snaps','st_snaps')]
                        if any(v is None for v in snaps):
                            raise ValueError('missing_snap_count')
                        state = ('OFFENSE_CONFIRMED' if snaps[0]>0 else 'OTHER_UNIT_CONFIRMED' if snaps[1]>0
                                 else 'ST_ONLY_CONFIRMED' if snaps[2]>0 else 'UNKNOWN')
                    else:
                        identity, state = row['gsis_id'], row['status']
                        if not re.fullmatch(r'00-\d{7}', identity) or state not in STATES or not row['source_evidence'].strip():
                            raise ValueError('invalid_participation_identity_or_evidence')
                        if players_path and len(registry.get(identity, []))!=1:
                            audit.issue('unresolved_participation_player', source=source, line=line, row=row)
                            continue
                    key = identity,row['game_id']
                    seen[key] += 1
                    evidence[key].append({'state':state,'team':team,'source':source,'line':line})
                except ValueError as error:
                    audit.issue('invalid_participation_record', blocked=True, source=source, line=line, row=row, detail=error)
        for key, number in seen.items():
            if number>1:
                ambiguous_evidence.add(key)
                audit.issue('duplicate_participation', blocked=True, row={'player_id':key[0],'game_id':key[1]})
    if not snaps_paths and not participation_paths:
        audit.issue('participation_files_not_provided')
    if snaps_paths and not players_path:
        audit.issue('snap_registry_required', blocked=True)
    participation_counts = Counter()
    for key in sorted(set(records) | set(evidence)):
        record = records.get(key)
        entries = [] if key in ambiguous_evidence else evidence.get(key, [])
        states = {entry['state'] for entry in entries} - {'UNKNOWN'}
        if record and not record['invalid'] and any((record['values'].get(f) or 0)>0 for f in ('attempts','carries','targets')):
            states.add('APPEARANCE_CONFIRMED')  # A fake punt can record an attempt/carry on ST.
        teams = {entry['team'] for entry in entries} | ({record['team']} if record else set())
        nonappearance = states & {'DNP_REPORTED','INACTIVE_REPORTED'}
        appeared = states & {'OFFENSE_CONFIRMED','ST_ONLY_CONFIRMED','OTHER_UNIT_CONFIRMED','APPEARANCE_CONFIRMED'}
        if (len(teams)>1 or (nonappearance and appeared) or (len(nonappearance)>1)
                or ('ST_ONLY_CONFIRMED' in states and states & {'OFFENSE_CONFIRMED','OTHER_UNIT_CONFIRMED'})):
            counts['participation_conflicts'] += 1
            audit.issue('conflicting_participation', blocked=True, row={'player_id':key[0],'game_id':key[1]})
        elif appeared:
            participation_counts['OFFENSE_CONFIRMED' if 'OFFENSE_CONFIRMED' in appeared else 'OTHER_UNIT_CONFIRMED' if 'OTHER_UNIT_CONFIRMED' in appeared else 'ST_ONLY_CONFIRMED' if 'ST_ONLY_CONFIRMED' in appeared else 'APPEARANCE_CONFIRMED'] += 1
            counts['confirmed_participation_with_statistics' if record else 'confirmed_participation_without_statistics'] += 1
            if not record:
                audit.issue('participation_without_statistics', row={'player_id':key[0],'game_id':key[1], 'team':next(iter(teams))})
        elif nonappearance:
            counts['reported_nonappearances'] += 1
            participation_counts[next(iter(nonappearance))] += 1
            if record:
                audit.issue('statistics_for_reported_nonappearance', row=record['raw'])
        else:
            counts['unknown_participation'] += 1
            participation_counts['UNKNOWN'] += 1
            audit.issue('unknown_participation', row={'player_id':key[0],'game_id':key[1]})
    coverage = []
    for season, stage in sorted(scope):
        selected = {gid:matches[0] for gid,matches in games.items() if len(matches)==1 and matches[0][0][:2]==(season,stage)}
        scored = {gid for gid, value in selected.items() if value[3]}
        missing_games = sorted(scored-observed_games)
        unscored = sum(not value[3] for value in selected.values())
        if missing_games:
            audit.issue('scored_schedule_games_without_statistics', detail=','.join(missing_games[:3]))
        if unscored:
            audit.issue('schedule_scope_has_unscored_games', detail=f'{season}/{stage}: {unscored}')
        participation_games = {key[1] for key in evidence if key[1] in selected}
        missing_evidence = sorted(set(selected)&observed_games-participation_games)
        if (snaps_paths or participation_paths) and missing_evidence:
            audit.issue('statistics_games_without_participation_evidence', detail=','.join(missing_evidence[:3]))
        coverage.append({'season':season,'season_type':stage,'scheduled_games':len(selected),
            'games_with_statistics':len(set(selected)&observed_games),
            'schedule_reported_score_games':len(scored),'scored_games_without_statistics':missing_games,
            'scheduled_games_without_reported_scores':unscored,
            'games_with_participation_evidence':len(participation_games),
            'statistics_games_without_participation_evidence':missing_evidence})
    if details is not None:
        details.update(statistics=statistics, records=records, events=audit.events,
                       registry_rows=registry_rows, schedule_evidence=schedule_evidence)
    status = 'blocked' if audit.blocked else 'incomplete' if audit.incomplete else 'valid'
    return {'version':1,'status':status,'exit_code':EXITS[status],
            'database_identity_verified':False,
            'identity_mode':'registry_join' if players_path else 'format_only',
            'scope':'Supplied local research artifacts only; no certified population, finality, DNP or pregame completeness.',
            'sources':sorted(audit.sources,key=lambda x:(x['kind'],x['file'])),
            'counts':dict(sorted(counts.items())), 'participation_states':dict(sorted(participation_counts.items())),
            'statistics_profiles':{f:dict(profiles[f]) for f in METRICS},'coverage':coverage,
            'issues':dict(sorted(audit.issue_counts.items())),
            'examples':{code:audit.examples[code] for code in sorted(audit.examples)},
            'rules':{'missing_statistics':'Never synthesized, including positive-snap appearances.',
                     'nonappearance':'Only explicit attributed reports; missing rows/snaps are unknown.',
                     'statistics_counts':'Valid requires a unique identified game match and all 12 valid known metrics. Metric profiles exclude unidentified/unmatched/registry-unresolved rows; duplicate input rows remain profiled but never accepted.',
                     'participation_counts':'Distinct union of identified statistics and mapped evidence player/game keys, not a partition of CSV rows. With statistics means a unique matched source row exists, not that every metric is known.',
                     'valid':'No detected gaps in supplied inputs; not permission to ingest or proof of all appearances.'}}


def markdown(report):
    lines = ['# Offline NFL player statistics validation', '', f"Status: **{report['status']}** (exit {report['exit_code']})", '', report['scope'], '', '## Counts', '', '| Category | Count |','|---|---:|']
    lines += [f'| {key} | {value} |' for key,value in report['counts'].items()]
    lines += ['', '## Coverage', '', '```json', json.dumps(report['coverage'],indent=2,sort_keys=True), '```', '', '## Issues and representative examples', '']
    for code, count in report['issues'].items():
        lines += [f'### {code}: {count}', '', '```json', json.dumps(report['examples'][code],indent=2,sort_keys=True), '```', '']
    lines += ['## Provenance', '', '```json',json.dumps(report['sources'],indent=2,sort_keys=True),'```','', 'No statistics were synthesized. Reported nonappearance is not independent game-day verification.','']
    return '\n'.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stats', action='append', required=True, type=Path)
    parser.add_argument('--schedule', required=True, type=Path)
    parser.add_argument('--manifest', required=True, type=Path)
    parser.add_argument('--players', type=Path)
    parser.add_argument('--snaps', action='append', type=Path, default=[])
    parser.add_argument('--participation', action='append', type=Path, default=[])
    parser.add_argument('--team-map', type=Path)
    parser.add_argument('--season', action='append', type=int, default=[])
    parser.add_argument('--json-report', required=True, type=Path)
    parser.add_argument('--markdown-report', required=True, type=Path)
    args = parser.parse_args(argv)
    inputs = args.stats + [args.schedule,args.manifest] + args.snaps + args.participation + [p for p in (args.players,args.team_map) if p]
    outputs = [args.json_report,args.markdown_report]
    if len({p.resolve() for p in outputs})!=2 or any(p.resolve() in {i.resolve() for i in inputs} or p.exists() for p in outputs):
        parser.error('Reports must be distinct new files, never input files or existing destinations')
    try:
        manifest = json.loads(args.manifest.read_text())
        if not isinstance(manifest,dict) or not isinstance(manifest.get('files'),dict):
            raise ValueError('invalid_manifest')
    except (OSError, ValueError):
        manifest = {'version':None,'files':{}}
    report = validate(args.stats,args.schedule,manifest,players_path=args.players,snaps_paths=args.snaps,
                      participation_paths=args.participation,team_map_path=args.team_map,seasons=args.season)
    try:
        for destination in outputs:
            destination.parent.mkdir(parents=True,exist_ok=True)
        with args.json_report.open('x') as handle:
            handle.write(json.dumps(report,indent=2,sort_keys=True)+'\n')
        with args.markdown_report.open('x') as handle:
            handle.write(markdown(report))
    except OSError:
        parser.exit(2,'Unable to create new reports; input files were not modified.\n')
    print(f"{report['status']}: {report['counts']['valid_identified_player_game_records']} identified player-games; reports written")
    return report['exit_code']


if __name__ == '__main__':
    raise SystemExit(main())
