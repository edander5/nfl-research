// Synthetic fixtures only. Never bundled as application fallback data.
import type { FreshnessResponse, Game, GameResponse, Policy, ScheduleResponse, SeasonsResponse, StageCoverage } from '../api/types';
export const id = '00000000-0000-0000-0000-000000000001';
export const policy: Policy = { provider:'nflverse',score_semantics:'Reported scores are not verified final results.',coverage_semantics:'Imported records only.',limitations:['Declared origin is not independently authenticated.','The original CSV checksum discrepancy remains unresolved.'] };
export const coverage = (stage: 'REG'|'POST', count=1): StageCoverage => ({season_type:stage,game_count:count,weeks:count ? stage === 'REG' ? [1,2] : [19] : [],rounds:count && stage === 'POST' ? ['WC'] : [],reported_score_pairs:count,missing_score_pairs:0,unknown_status_games:count,final_status_games:0,unknown_kickoff_games:0,unverified_origin_games:count});
export const seasons: SeasonsResponse = {data:[2024,2025,2026].map(season => ({season,coverage:[coverage('REG',2),coverage('POST',season === 2026 ? 0 : 1)]})),meta:{...policy,supported_seasons:[2024,2025,2026],missing_seasons:[],returned_count:3}};
export function game(changes: Partial<Game> = {}): Game { return { id,season:2026,season_type:'REG',week:1,game_type:'REG',home_team:{id:'synthetic-home',code:'AAA',name:'Synthetic Home'},away_team:{id:'synthetic-away',code:'BBB',name:'Synthetic Away'},scheduled_kickoff_utc:'2026-09-13T17:00:00Z',source_gameday:'2026-09-13',source_gametime:'13:00:00',source_timezone:'America/New_York',reported_home_score:0,reported_away_score:7,status:'UNKNOWN',score_finality:'UNVERIFIED',final_evidence:null,neutral_site:null,overtime:null,updated_at:'2026-11-07T00:00:00Z',provenance:{artifact_id:'synthetic-artifact',provider:'nflverse',source_game_id:'synthetic-game',artifact_sha256:'a'.repeat(64),source_record_sha256:'b'.repeat(64),source_line:2,origin_status:'DECLARED',documented_source_url:'https://example.invalid/synthetic-source',declared_source_url:null,source_revision:null,publisher_sha256:null,origin_verified_at:null,verification_method:null,provider_published_at:null,retrieved_at:null,recorded_at:'2026-11-07T00:00:00Z',license_url:'https://creativecommons.org/licenses/by/4.0/',attribution:'Synthetic test fixture'},...changes }; }
export function schedule(data: Game[] = [game()]): ScheduleResponse { return {data,meta:{...policy,season:2026,filters:{season_type:'REG',week:1,round:null},returned_count:data.length,season_coverage:[coverage('REG',2),coverage('POST',0)]}}; }
export const detail = (data=game()): GameResponse => ({data,meta:policy});

export const freshness: FreshnessResponse = {
  data: { metadata_state:'missing',latest_outcome:null,last_attempt_at:null,last_successful_check_at:null,
    last_successful_apply_at:null,last_data_change_observed_at:null,check_age_seconds:null,is_stale:null },
  meta: { as_of:'2026-11-09T12:00:00Z',manual:true,scope:'guarded_manual_refresh_runner',stale_after_seconds:129600,
    apply_semantics:'Successful apply includes no-change reconciliation; data-change time is separate.',
    timestamp_semantics:'Recorded runner observations, not source publication or game completion times. No game status is inferred.' },
};

// Empty, contract-shaped league response for schedule-only regression tests.
export const emptyRankings: import('../api/research').RankingsResponse = {
  data: [], meta: {
    filters: { season: 2026, season_type: 'REG', category: null, team_id: null },
    definition_version: 'net_pass_negative_sacks_v1', statistics_semantics: 'Synthetic NET',
    score_semantics: 'Unverified', aggregate_semantics: 'Reconstructed', origin_semantics: 'Declared',
    league_team_count: 0, scheduled_games: 0, accepted_games: 0, missing_statistics_games: 0,
    unknown_status_accepted_games: 0, unverified_origin_team_games: 0, coverage_complete_for_stored_schedule: false,
    missing_metric_team_games: { passing_offense: 0, rushing_offense: 0, passing_defense: 0, rushing_defense: 0 },
    population_semantics: 'Synthetic', ranking_semantics: 'Competition', completeness_semantics: 'Stored schedule only',
  },
};

export const noMarkets = (data = game()): import('../api/markets').MarketsResponse => ({
  data: { game: data, references: [], unavailable_reason: 'source_record_unavailable' },
  meta: { current_offers_available: false, verified_pregame_snapshot_available: false, settlement_verified: false,
    semantics: 'Synthetic source-reference comparison only', timestamp_semantics: 'Not quote times',
    tie_policy: 'Unknown tie rules', spread_definition: 'Home spread is negative source spread', price_semantics: 'Reported values' },
});

export const noTeamLogs: import('../api/research').TeamGamesResponse = {
  data: [], meta: { season: 2026, season_type: 'REG', week: null, limit: 20, offset: 0, total_count: 0, returned_count: 0,
    definition_version: 'net_pass_negative_sacks_v1', statistics_semantics: 'Synthetic accepted NET statistics',
    score_semantics: 'Reported only', aggregate_semantics: 'Not pregame', origin_semantics: 'Declared' },
};

// Empty trends keyed to the actual request for existing Game Preview regressions.
export function noTrends(path: string): import('../api/research').TeamTrendsResponse {
  const url = new URL(path, 'http://synthetic.invalid');
  const teamId = url.pathname.split('/')[3];
  const team = teamId === game().away_team.id ? game().away_team : game().home_team;
  const window = url.searchParams.get('window') as import('../api/research').TrendWindow;
  const empty = () => ({ total:null, average:null, games_with_values:0 });
  return { data: { team:{...team,id:teamId}, season:Number(url.searchParams.get('season')),
    season_type:url.searchParams.get('season_type') as 'REG'|'POST', window,
    requested_game_count:window==='SEASON' ? null : Number(window.slice(1)), eligible_game_count:0,
    offense:{net_passing_yards:empty(),rushing_yards:empty(),reported_points_scored:empty()},
    defense:{net_passing_yards_allowed:empty(),rushing_yards_allowed:empty(),reported_points_allowed:empty()}, games:[] },
    meta:{ ...noTeamLogs.meta, averages:'Synthetic per-metric samples',coverage:'Synthetic accepted data',
      matchup_id:url.searchParams.get('matchup_id'),cutoff_utc:game().scheduled_kickoff_utc,selection_mode:'before_matchup',unavailable_reason:null,
      available_eligible_games:0,accepted_games_in_season_stage:0,excluded_unknown_kickoff_games:0,
      excluded_at_or_after_matchup_games:0,scheduled_games_in_scope:0,scheduled_games_without_accepted_statistics:0,
      selected_unknown_status_games:0,selected_unverified_score_games:0,missing_metric_games:{},
      window_complete:window==='SEASON',selected_metrics_complete:false,completion_before_cutoff_verified:false,
      selection_semantics:'Synthetic selection',cutoff_semantics:'Synthetic current accepted reconstruction; not a verified pregame snapshot.',scheduled_coverage_semantics:'Synthetic stored schedule',
    } };
}

export function noGameResearch(path:string):import('../api/gameResearch').GameResearchResponse {
  const url=new URL(path,'http://synthetic.invalid');
  const base=noTrends(path),line=url.searchParams.get('line');
  const window=url.searchParams.get('window') as import('../api/gameResearch').ResearchWindow;
  return {data:{team:base.data.team,season:base.data.season,season_type:base.data.season_type,
    matchup_id:url.searchParams.get('matchup_id')!,opponent_id:base.data.team.id===game().away_team.id?game().home_team.id:game().away_team.id,
    market:'GAME_TOTAL',period:'FULL_GAME',window,requested_game_count:window.startsWith('L')?Number(window.slice(1)):null,
    line,threshold_origin:line===null?null:'MANUAL',side:(url.searchParams.get('side')??'OVER') as 'OVER'|'UNDER',availability:'EMPTY',observations:[],
    summary:{eligible_game_count:0,games_with_usable_scores:0,games_without_usable_scores:0,average_combined_points:null,
      over_count:line===null?null:0,under_count:line===null?null:0,push_count:line===null?null:0,
      hit_rate:null,hit_rate_numerator:line===null?null:0,hit_rate_denominator:line===null?null:0,
      hit_rate_denominator_policy:'usable_scores_including_pushes',hit_rate_unit:'fraction',outcomes_unavailable_reason:line===null?'threshold_required':'no_usable_scores'}},
    meta:{...base.meta,selection_mode:'before_matchup',unavailable_reason:'no_eligible_games',accepted_games_in_scope:0,
      games_with_reference_total:0,games_without_reference_total:0,scores_complete:false,references_complete:false,
      cross_season:false,reference_lines_verified_pregame:false,threshold_semantics:'Synthetic threshold policy',reference_semantics:'Unverified references'}};
}
