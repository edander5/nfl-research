import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, expect, it, vi } from 'vitest';
import { App } from '../App';
import { canonicalLine, gameResearch } from '../api/gameResearch';
import type { GameObservation, GameResearchResponse, ResearchWindow } from '../api/gameResearch';
import type { Game } from '../api/types';
import { GameTotalResearch } from '../components/gameResearch/GameTotalResearch';
import { ThemeToggle } from '../theme/ThemeToggle';
import { detail, emptyRankings, game, noGameResearch, noMarkets, noTeamLogs, noTrends } from './fixtures';

// Synthetic API data only. Classifications/counts here simulate server responses,
// not frontend fallback calculations or production NFL records.
function fixture(path:string,matchup=game()):GameResearchResponse {
  const result=noGameResearch(path),data=result.data;
  const teamTotal=new URL(path,'http://test').searchParams.get('market')==='TEAM_TOTAL';
  data.market=teamTotal?'TEAM_TOTAL':'GAME_TOTAL';
  const team=data.team.id===matchup.away_team.id?matchup.away_team:matchup.home_team;
  const opponent=team.id===matchup.away_team.id?matchup.home_team:matchup.away_team;
  data.team=team;data.opponent_id=opponent.id;
  const all=teamTotal?[24,20,0,null]:[55,44,0,null];
  const values=data.window==='L3'?all.slice(0,3):all;
  const metricOutcome=(value:number|null)=>value===null||data.line===null?'UNDETERMINED':value>Number(data.line)?'OVER':value<Number(data.line)?'UNDER':'PUSH';
  data.observations=values.map((value,index):GameObservation=>{
    const date=new Date(Date.parse(matchup.scheduled_kickoff_utc ?? game().scheduled_kickoff_utc!)-(index+1)*86400000).toISOString();
    return {game_id:`00000000-0000-0000-0000-${String(index+10).padStart(12,'0')}`,source_game_id:`synthetic-${index}`,
      season:data.season,season_type:data.season_type,week:10-index,scheduled_kickoff_utc:date,source_gameday:null,
      team,opponent,side:index%2===0?'HOME':'AWAY',gross_passing_yards:210,original_sack_yards:-10,
      net_passing_yards:200,rushing_yards:80,net_passing_yards_allowed:220,rushing_yards_allowed:90,
      reported_points_scored:teamTotal?value:value===null?null:0,reported_points_allowed:teamTotal?(index===2?null:10):value,status:'UNKNOWN',score_finality:!teamTotal&&value===null?'NOT_REPORTED':'UNVERIFIED',
      accepted_pair_id:`synthetic-pair-${index}`,selection_generation:1,revision_recorded_at:'2026-11-01T00:00:00Z',schedule_source_artifact_id:'synthetic-schedule',
      provenance:{artifact_id:'synthetic-stats',provider:'nflverse',artifact_sha256:'a'.repeat(64),origin_status:'DECLARED',documented_source_url:null,license_url:null,attribution:'Synthetic only',source_record_sha256:'b'.repeat(64),source_line:2},
      ...(teamTotal?{team_points:value}:{}),combined_points:teamTotal?(value!==null&&index!==2?value+10:null):value,scores_available:value!==null,outcome:metricOutcome(value),outcome_unavailable_reason:value===null?'scores_unavailable':data.line===null?'threshold_required':null,
      reference_total:{line:!teamTotal&&index===0?'40.5':null,outcome:!teamTotal&&index===0?'OVER':'UNDETERMINED',unavailable_reason:teamTotal?'team_total_reference_unavailable':index===0?null:'total_line_unavailable',
        classification:'UNVERIFIED_SOURCE_REFERENCE',provider:'nflverse',bookmaker:null,quote_updated_at:null,freshness:'UNKNOWN',provenance:null,warnings:[]}};
  });
  const known=values.filter((value):value is number=>value!==null);
  const over=data.line===null?null:data.observations.filter(row=>row.outcome==='OVER').length;
  const under=data.line===null?null:data.observations.filter(row=>row.outcome==='UNDER').length;
  const pushes=data.line===null?null:data.observations.filter(row=>row.outcome==='PUSH').length;
  const hits=data.side==='OVER'?over:under;
  data.summary={...data.summary,eligible_game_count:values.length,games_with_usable_scores:known.length,games_without_usable_scores:values.length-known.length,
    ...(teamTotal?{average_combined_points:null,average_team_points:14.6666666667}:{average_combined_points:33}),over_count:over,under_count:under,push_count:pushes,
    hit_rate:hits===null?null:hits/known.length,hit_rate_numerator:hits,hit_rate_denominator:data.line===null?null:known.length,
    outcomes_unavailable_reason:data.line===null?'threshold_required':null};
  data.availability='PARTIAL';
  result.meta={...result.meta,cutoff_utc:matchup.scheduled_kickoff_utc ?? game().scheduled_kickoff_utc!,unavailable_reason:null,
    available_eligible_games:values.length,accepted_games_in_scope:values.length,selected_unknown_status_games:values.length,
    selected_unverified_score_games:values.length,games_with_reference_total:teamTotal?0:1,games_without_reference_total:teamTotal?values.length:values.length-1,
    scores_complete:known.length===values.length,window_complete:data.requested_game_count===values.length,
    selection_semantics:'Synthetic same-season scope',threshold_semantics:'Synthetic including-push policy',reference_semantics:'Synthetic unverified references'};
  return result;
}
const json=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status,headers:{'content-type':'application/json'}});
type Handler=(url:string,init?:RequestInit)=>Response|Promise<Response>;
function mock(handler:Handler=url=>json(fixture(url)),matchup=game()) {
  const fetcher=vi.fn((url:string,init?:RequestInit)=>{
    if(url.includes('/game-research?'))return handler(url,init);
    if(url.includes('/trends?'))return json(noTrends(url));
    if(url.startsWith('/api/teams/'))return json(noTeamLogs);
    if(url.endsWith('/markets'))return json(noMarkets(matchup));
    if(url.startsWith('/api/team-rankings'))return json(emptyRankings);
    return json(detail(matchup));
  });
  vi.stubGlobal('fetch',fetcher);return fetcher;
}
function open(matchup=game(),full=false) {
  const client=new QueryClient({defaultOptions:{queries:{retry:false,gcTime:0}}});
  render(<QueryClientProvider client={client}><MemoryRouter initialEntries={[`/games/${matchup.id}?returnTo=%2Fschedule%2F2026%2FREG%2F1`]}>
    {full?<App/>:<><ThemeToggle/><GameTotalResearch key={matchup.id} game={matchup}/></>}
  </MemoryRouter></QueryClientProvider>);return client;
}
const section=()=>screen.getByRole('region',{name:'Game Total Research'});
const summary=()=>within(section()).getByLabelText('Game Total summary');
const chart=()=>within(section()).getByRole('region',{name:'Game Total history chart'});
const log=()=>within(section()).getByRole('table',{name:/Historical Game Total log/});
function apply(value:string){fireEvent.change(screen.getByLabelText('Custom Game Total line'),{target:{value}});fireEvent.click(screen.getByRole('button',{name:'Apply line'}));}
async function loaded(){return within(section()).findByRole('table',{name:/Historical Game Total log/});}
afterEach(()=>{document.documentElement.classList.remove('dark');localStorage.removeItem('nfl-research-theme');});

function puntFixture(url:string):GameResearchResponse {
  const params=new URL(url,'http://test').searchParams;
  const market=params.get('market');
  const response=fixture(url);
  if (market!=='TEAM_PUNTS' && market!=='TOTAL_GAME_PUNTS') return response;
  const {data,meta}=response;
  data.market=market;
  const total=market==='TOTAL_GAME_PUNTS';
  const values=total?[5,3,null,null]:[2,0,0,null];
  for (const [index,row] of data.observations.entries()) {
    const count=values[index];
    row.team_punt_attempts=[2,0,0,null][index];
    row.opponent_punt_attempts=[3,3,null,null][index];
    row.punt_count=count;
    row.outcome=count===null||data.line===null?'UNDETERMINED':count>Number(data.line)?'OVER':count<Number(data.line)?'UNDER':'PUSH';
    row.outcome_unavailable_reason=count===null?'punts_unavailable':data.line===null?'threshold_required':null;
    row.reference_total={...row.reference_total,line:null,outcome:'UNDETERMINED',unavailable_reason:'not_applicable'};
  }
  const usable=total?2:3;
  const count=(outcome:string)=>data.line===null?null:data.observations.filter(row=>row.outcome===outcome).length;
  const hits=count(data.side);
  Object.assign(data.summary,{
    average_combined_points:null,average_punt_count:total?4:2/3,games_with_usable_punt_counts:usable,
    games_without_usable_punt_counts:data.observations.length-usable,over_count:count('OVER'),under_count:count('UNDER'),
    push_count:count('PUSH'),hit_rate_numerator:hits,hit_rate_denominator:data.line===null?null:usable,
    hit_rate:hits===null?null:hits/usable,hit_rate_denominator_policy:'usable_punt_counts_including_pushes',
  });
  Object.assign(meta,{games_with_reference_total:0,games_without_reference_total:0,references_complete:false});
  return response;
}

it('renders both punt markets with count coverage, a distinct zero, and push-inclusive manual results',async()=>{
  const fetcher=mock(url=>json(puntFixture(url)));open();await loaded();
  fireEvent.change(screen.getByLabelText('Research market'),{target:{value:'TEAM_PUNTS'}});
  const teamLog=await screen.findByRole('table',{name:/Historical Team Punts log/});
  expect(within(teamLog).getAllByText('0')).toHaveLength(2);
  expect(within(teamLog).getByLabelText('Team Punts unavailable')).toBeInTheDocument();
  expect(within(teamLog).queryByText(/reference total/i)).not.toBeInTheDocument();
  expect(screen.getByText(/3 of 4 selected games have punt counts/)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('Research market'),{target:{value:'TOTAL_GAME_PUNTS'}});
  await screen.findByRole('table',{name:/Historical Total Game Punts log/});
  fireEvent.change(screen.getByLabelText('Custom Total Game Punts line'),{target:{value:'3'}});
  fireEvent.click(screen.getByRole('button',{name:'Apply line'}));
  expect(await screen.findByText('50%')).toBeInTheDocument();
  expect(screen.getByText('1 / 0 / 1')).toBeInTheDocument();
  expect(screen.getByText('2 games with usable punt counts, including pushes.')).toBeInTheDocument();
  const totalLog=screen.getByRole('table',{name:/Historical Total Game Punts log/});
  expect(within(totalLog).getAllByLabelText('Total Game Punts unavailable')).toHaveLength(2);
  const totalChart=screen.getByRole('region',{name:'Total Game Punts history chart'});
  expect(within(totalChart).getAllByRole('img').map(bar=>bar.getAttribute('data-game-id')))
    .toEqual(within(totalLog).getAllByRole('row').slice(1).map(row=>row.getAttribute('data-game-id')).reverse());
  expect(fetcher.mock.calls.some(([url])=>url.includes('market=TOTAL_GAME_PUNTS')&&url.includes('line=3'))).toBe(true);
});

it('starts with away-team L5, no invented line, and identical game IDs in chronological chart/newest log',async()=>{
  const fetcher=mock();open();await loaded();
  expect(screen.getByLabelText('Research window')).toHaveValue('L5');
  expect(screen.getByLabelText('Analyze team history')).toHaveValue(game().away_team.id);
  expect(within(section()).getByText(/history · current opponent:/)).toHaveTextContent('Synthetic Away history · current opponent: Synthetic Home');
  expect(within(summary()).getByText('Hit rate unavailable')).toBeInTheDocument();
  expect(screen.getByLabelText('Custom Game Total line')).toHaveValue(null);
  const bars=within(chart()).getAllByRole('img');
  const rows=within(log()).getAllByRole('row').slice(1);
  expect(bars.map(bar=>bar.getAttribute('data-game-id'))).toEqual(rows.map(row=>row.getAttribute('data-game-id')).reverse());
  expect(bars).toHaveLength(4);
  expect(within(chart()).queryByLabelText(/Custom threshold/)).not.toBeInTheDocument();
  expect(within(log()).getAllByText('Line not entered')).toHaveLength(4);
  expect(fetcher).toHaveBeenCalledTimes(1);
  const [url,init]=fetcher.mock.calls[0];const query=new URL(url,'http://test').searchParams;
  expect(Object.fromEntries(query)).toEqual({season:'2026',season_type:'REG',matchup_id:game().id,window:'L5',side:'OVER',market:'GAME_TOTAL',period:'FULL_GAME'});
  expect(init?.signal).toBeInstanceOf(AbortSignal);
});

it('updates the selected team logo and shows both team logos on chart focus', async () => {
  const sample = game();
  const matchup = game({
    away_team: { ...sample.away_team, code: 'LA', name: 'Los Angeles Rams' },
    home_team: { ...sample.home_team, code: 'LAC', name: 'Los Angeles Chargers' },
  });
  mock(url => json(fixture(url, matchup)), matchup);
  open(matchup);
  await loaded();

  const selector = screen.getByRole('combobox', { name: 'Analyze team history' });
  expect(selector.parentElement?.querySelector('img')).toHaveAttribute('src', expect.stringMatching(/LAR\.png/));
  expect(within(selector).getByRole('option', { name: 'Los Angeles Rams' })).toBeInTheDocument();
  fireEvent.change(selector, { target: { value: matchup.home_team.id } });
  await loaded();
  expect(selector.parentElement?.querySelector('img')).toHaveAttribute('src', expect.stringMatching(/LAC\.png/));

  fireEvent.focus(within(chart()).getAllByRole('img')[0]);
  const detail = within(section()).getByText(/\. (Reported|Score unavailable)\.$/);
  expect(detail).toHaveTextContent(/LAC.*LA/);
  expect([...detail.querySelectorAll('img')].map(image => image.getAttribute('src'))).toEqual([
    expect.stringMatching(/LAC\.png/), expect.stringMatching(/LAR\.png/),
  ]);
});

it.each(['L3','L5','L10','L20','SEASON','H2H'] as const)('updates synchronized history with %s and correct team/opponent context',async window=>{
  const fetcher=mock();open();await loaded();
  fireEvent.change(screen.getByLabelText('Research window'),{target:{value:window}});
  await waitFor(()=>expect(fetcher.mock.calls.some(([url])=>new URL(url,'http://test').searchParams.get('window')===window)).toBe(true));
  await loaded();
  expect(within(chart()).getAllByRole('img')).toHaveLength(window==='L3'?3:4);
  expect(within(log()).getAllByRole('row')).toHaveLength(window==='L3'?4:5);
  fireEvent.change(screen.getByLabelText('Analyze team history'),{target:{value:game().home_team.id}});
  await waitFor(()=>expect(fetcher.mock.calls.some(([url])=>url.includes(`/teams/${game().home_team.id}/game-research?`))).toBe(true));
  await loaded();expect(within(section()).getByText(/history · current opponent:/)).toHaveTextContent('Synthetic Home history · current opponent: Synthetic Away');
  expect(fetcher.mock.calls.every(([url])=>url.includes(`matchup_id=${game().id}`))).toBe(true);
});

it('applies lines, steps exactly, changes sides, and preserves source reference totals',async()=>{
  const fetcher=mock();open();await loaded();
  apply('44');await waitFor(()=>expect(within(summary()).getByText('33.3%')).toBeInTheDocument());
  expect(within(summary()).getByText('1 / 1 / 1')).toBeInTheDocument();
  expect(within(summary()).getByText(/3 usable scored games, including pushes/)).toBeInTheDocument();
  expect(within(chart()).getByLabelText('Custom threshold 44')).toBeInTheDocument();
  expect(within(log()).getByText('Push · PUSH at 44')).toBeInTheDocument();
  expect(within(log()).getByText('40.5')).toBeInTheDocument();
  expect(within(chart()).getAllByRole('img').some(bar=>bar.classList.contains('research-outcome-hit'))).toBe(true);
  fireEvent.change(screen.getByLabelText('Research side'),{target:{value:'UNDER'}});
  await waitFor(()=>expect(within(summary()).getByText('Under 44')).toBeInTheDocument());
  expect(within(log()).getByText('Miss · OVER at 44')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button',{name:'Increase Game Total line by 0.5'}));
  await waitFor(()=>expect(within(summary()).getByText('Under 44.5')).toBeInTheDocument());
  fireEvent.click(screen.getByRole('button',{name:'Decrease Game Total line by 0.5'}));
  await waitFor(()=>expect(within(summary()).getByText('Under 44')).toBeInTheDocument());
  apply('44.000001');await waitFor(()=>expect(within(summary()).getByText('Under 44.000001')).toBeInTheDocument());
  fireEvent.click(screen.getByRole('button',{name:'Increase Game Total line by 0.5'}));
  await waitFor(()=>expect(within(summary()).getByText('Under 44.500001')).toBeInTheDocument());
  expect(fetcher.mock.calls.some(([url])=>url.includes('line=44.500001'))).toBe(true);
  expect(within(log()).getByText('40.5')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button',{name:'Clear line'}));
  await waitFor(()=>expect(within(summary()).getByText('Hit rate unavailable')).toBeInTheDocument());
  expect(within(chart()).queryByLabelText(/Custom threshold/)).not.toBeInTheDocument();
});

it('renders authoritative server rates and averages instead of calculating them from rows',async()=>{
  mock(url=>{const response=fixture(url);if(response.data.line!==null){response.data.summary.hit_rate=0.37;response.data.summary.average_combined_points=99.9;}return json(response);});
  open();await loaded();apply('44.5');
  await waitFor(()=>expect(within(summary()).getByText('37%')).toBeInTheDocument());expect(within(summary()).getByText('99.9')).toBeInTheDocument();
});

it('keeps draft lines separate, validates bounds/precision, and preserves a valid zero line',async()=>{
  const fetcher=mock();open();await loaded();
  fireEvent.change(screen.getByLabelText('Custom Game Total line'),{target:{value:'44.5'}});
  expect(screen.getByText(/Apply the edited line/)).toBeInTheDocument();expect(fetcher).toHaveBeenCalledTimes(1);
  fireEvent.change(screen.getByLabelText('Custom Game Total line'),{target:{value:'-1'}});
  expect(screen.getByRole('button',{name:'Apply line'})).toBeDisabled();expect(screen.getByRole('alert')).toHaveTextContent('Enter a line');
  fireEvent.change(screen.getByLabelText('Custom Game Total line'),{target:{value:'44.0000001'}});
  expect(screen.getByRole('button',{name:'Apply line'})).toBeDisabled();
  apply('0');await waitFor(()=>expect(within(summary()).getByText('Over 0')).toBeInTheDocument());
  expect(screen.getByRole('button',{name:'Decrease Game Total line by 0.5'})).toBeDisabled();
  expect(within(chart()).getByLabelText('Custom threshold 0')).toBeInTheDocument();
  expect(within(log()).getAllByText('0').length).toBeGreaterThan(0);
});

it('keeps missing scores/reference totals distinct from zero and exposes focusable game details',async()=>{
  mock();open();await loaded();
  expect(within(summary()).getByText(/3 scored of 4 selected games · 1 scores unavailable/)).toBeInTheDocument();
  expect(within(section()).getByText(/Partial coverage/)).toBeInTheDocument();
  expect(within(log()).getByLabelText('Combined points unavailable')).toHaveTextContent('—');
  expect(within(log()).getAllByLabelText('Reference total unavailable')).toHaveLength(3);
  const missing=within(chart()).getByRole('img',{name:/scores unavailable/});
  expect(missing.querySelector('rect')).toHaveClass('research-missing-bar');
  const zero=within(chart()).getByRole('img',{name:/0 combined points/});
  expect(zero.querySelector('rect')).not.toHaveClass('research-missing-bar');
  fireEvent.focus(zero);expect(within(section()).getByText(/Total 0 · Unavailable/)).toBeInTheDocument();
  expect(within(log()).getAllByText('Reported')).toHaveLength(3);
});

it.each(['no_h2h_games','matchup_kickoff_unknown','no_eligible_games'] as const)('explains %s without fabricated bars or rates',async reason=>{
  mock(url=>{const response=noGameResearch(url);response.meta.unavailable_reason=reason;if(reason==='matchup_kickoff_unknown'){response.meta.cutoff_utc=null;response.data.availability='UNAVAILABLE';}return json(response);});
  open();if(reason==='no_h2h_games')fireEvent.change(screen.getByLabelText('Research window'),{target:{value:'H2H'}});
  await within(section()).findByText(reason==='no_h2h_games'?/No eligible head-to-head/:reason==='matchup_kickoff_unknown'?/Research unavailable: matchup kickoff/:/No eligible historical games/);
  expect(within(section()).queryByRole('img')).not.toBeInTheDocument();expect(within(section()).queryByRole('table')).not.toBeInTheDocument();
});

it('keeps other preview sections and navigation intact during research failures, and recovers on retry',async()=>{
  let fail=true;mock(url=>fail?json({},503):json(fixture(url)));open(game(),true);
  await screen.findByRole('region',{name:'Game Total Research'});
  await within(section()).findByRole('alert');
  for(const name of ['Team Game Logs','Offense vs. Defense Comparison Ranks','Team Performance Trends','Game Betting Markets'])expect(screen.getByRole('heading',{name})).toBeInTheDocument();
  expect(screen.getByText('Reported')).toBeInTheDocument();
  expect(screen.getByRole('link',{name:'← Back to schedule'})).toHaveAttribute('href','/schedule/2026/REG/1');
  fail=false;fireEvent.click(screen.getByRole('button',{name:'Retry Game Total research'}));await loaded();
});

it('retains data only for the same controls on refresh failure',async()=>{
  let fail=false;mock(url=>fail?json({},503):json(fixture(url)));open();await loaded();
  fail=true;fireEvent.click(screen.getByRole('button',{name:'Refresh Game Total research'}));
  expect(await within(section()).findByRole('alert')).toHaveTextContent('previously loaded results for these controls');expect(log()).toBeInTheDocument();
});

it('cancels superseded requests and cannot overwrite a new window with late results',async()=>{
  const pending:{url:string;signal?:AbortSignal|null;resolve:(response:Response)=>void}[]=[];
  mock((url,init)=>url.includes('window=L3')?new Promise<Response>(resolve=>pending.push({url,signal:init?.signal,resolve})):json(fixture(url)));
  open();await loaded();fireEvent.change(screen.getByLabelText('Research window'),{target:{value:'L3'}});
  await waitFor(()=>expect(pending).toHaveLength(1));
  expect(within(section()).getByRole('status')).toHaveTextContent('Loading Game Total research');expect(within(section()).queryByRole('table')).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('Research window'),{target:{value:'L20'}});await loaded();
  expect(pending[0].signal?.aborted).toBe(true);pending[0].resolve(json(fixture(pending[0].url)));
  await waitFor(()=>expect(within(section()).getByText(/4 games available of 20 requested/)).toBeInTheDocument());
  expect(within(log()).getAllByRole('row')).toHaveLength(5);
});

it.each([game({season:2024,scheduled_kickoff_utc:'2024-12-01T17:00:00Z'}),game({season:2025,season_type:'POST',week:19,game_type:'WC',scheduled_kickoff_utc:'2026-01-01T17:00:00Z'})])('keeps historical matchup season/stage $season/$season_type',async matchup=>{
  const fetcher=mock(url=>json(fixture(url,matchup)),matchup);open(matchup);await loaded();
  expect(fetcher.mock.calls.every(([url])=>url.includes(`season=${matchup.season}&season_type=${matchup.season_type}`)&&url.includes(`matchup_id=${matchup.id}`))).toBe(true);
  expect(within(section()).getByText(/games dated before this matchup’s kickoff/)).toBeInTheDocument();
});

it('supports both themes, keyboard chart details, and focusable scrolling/table access',async()=>{
  mock();open();await loaded();apply('44');await waitFor(()=>expect(within(summary()).getByText('Over 44')).toBeInTheDocument());
  for(const theme of ['dark','light']){
    fireEvent.change(screen.getByLabelText('Theme'),{target:{value:theme}});
    expect(document.documentElement.classList.contains('dark')).toBe(theme==='dark');
    expect(chart()).toHaveAttribute('tabindex','0');expect(screen.getByRole('region',{name:'Game Total historical log'})).toHaveAttribute('tabindex','0');
    const bar=within(chart()).getAllByRole('img')[1];expect(bar).toHaveAttribute('tabindex','0');fireEvent.focus(bar);
    expect(screen.getByText(/\. Reported\.$/)).toBeInTheDocument();
  }
});

it.each(['team','window','line','side','cutoff','stage','duplicate','denominator','reference'] as const)('rejects invalid %s response context rather than displaying mixed results',async field=>{
  vi.stubGlobal('fetch',vi.fn((url:string)=>{const response=fixture(url);const row=response.data.observations[0];
    if(field==='team')response.data.team.id='different';if(field==='window')response.data.window='L20';
    if(field==='line')response.data.line='99';if(field==='side')response.data.side='UNDER';
    if(field==='cutoff')row.scheduled_kickoff_utc=game().scheduled_kickoff_utc;
    if(field==='stage')row.season_type='POST';if(field==='duplicate')response.data.observations[1].game_id=row.game_id;
    if(field==='denominator')response.data.summary.hit_rate_denominator_policy='nonpush' as never;
    if(field==='reference')row.reference_total.classification='CLOSING' as never;return json(response);
  }));
  await expect(gameResearch(game().away_team,game(),'L5',null,'OVER')).rejects.toThrow('Invalid Game Total');
});

it('rejects HTML and normalizes manual decimal input without floating threshold comparisons',async()=>{
  expect(canonicalLine('0044.500000')).toBe('44.5');expect(canonicalLine('')).toBeNull();expect(canonicalLine('44.0000001')).toBeUndefined();
  const controller=new AbortController();const fetcher=vi.fn(()=>new Response('<html/>',{headers:{'content-type':'text/html'}}));vi.stubGlobal('fetch',fetcher);
  await expect(gameResearch(game().away_team,game(),'L5',null,'OVER',controller.signal)).rejects.toThrow('unexpected response');
  expect(fetcher).toHaveBeenCalledWith(expect.any(String),expect.objectContaining({signal:controller.signal}));
});

const teamSection=()=>screen.getByRole('region',{name:'Team Total Research'});
const teamSummary=()=>within(teamSection()).getByLabelText('Team Total summary');
async function teamLoaded(){return within(teamSection()).findByRole('table',{name:/Historical Team Total log/});}
function chooseTeamTotal(){fireEvent.change(screen.getByLabelText('Research market'),{target:{value:'TEAM_TOTAL'}});}
function applyTeamLine(value:string){fireEvent.change(screen.getByLabelText('Custom Team Total line'),{target:{value}});fireEvent.click(screen.getByRole('button',{name:'Apply line'}));}

it.each(['L3','L5','L10','L20','SEASON','H2H'] as const)('reuses the chart/log for Team Total %s and switches selected-team identity',async window=>{
  const fetcher=mock();open();await loaded();chooseTeamTotal();await teamLoaded();
  fireEvent.change(screen.getByLabelText('Research window'),{target:{value:window}});await teamLoaded();
  expect(within(teamSummary()).getByText('Average team points')).toBeInTheDocument();
  expect(within(teamSummary()).queryByText('Average combined points')).not.toBeInTheDocument();
  const bars=within(teamSection()).getAllByRole('img');
  const table=within(teamSection()).getByRole('table');
  expect(bars.map(bar=>bar.getAttribute('data-game-id'))).toEqual(within(table).getAllByRole('row').slice(1).map(row=>row.getAttribute('data-game-id')).reverse());
  expect(within(teamSection()).getByRole('img',{name:/24 team points/})).toBeInTheDocument();
  expect(within(table).getAllByLabelText('Reference total unavailable')).toHaveLength(window==='L3'?3:4);
  fireEvent.change(screen.getByLabelText('Analyze team history'),{target:{value:game().home_team.id}});await teamLoaded();
  expect(within(teamSection()).getByText(/history · current opponent:/)).toHaveTextContent('Synthetic Home history · current opponent: Synthetic Away');
  expect(fetcher.mock.calls.some(([url])=>url.includes(`/teams/${game().home_team.id}/game-research?`)&&url.includes(`window=${window}`)&&url.includes('market=TEAM_TOTAL')&&url.includes(`matchup_id=${game().id}`))).toBe(true);
});

it('resets market thresholds, uses team backend rates/pushes, steps lines and restores Game Total',async()=>{
  mock();open();await loaded();apply('44');await loaded();chooseTeamTotal();await teamLoaded();
  expect(screen.getByLabelText('Custom Team Total line')).toHaveValue(null);
  expect(within(teamSummary()).getByText('Hit rate unavailable')).toBeInTheDocument();
  applyTeamLine('20');await waitFor(()=>expect(within(teamSummary()).getByText('Over 20')).toBeInTheDocument());
  expect(within(teamSummary()).getByText('1 / 1 / 1')).toBeInTheDocument();
  expect(within(teamSummary()).getByText('33.3%')).toBeInTheDocument();
  expect(within(teamSection()).getByText('Push · PUSH at 20')).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('Research side'),{target:{value:'UNDER'}});
  await waitFor(()=>expect(within(teamSummary()).getByText('Under 20')).toBeInTheDocument());
  fireEvent.click(screen.getByRole('button',{name:'Increase Team Total line by 0.5'}));
  await waitFor(()=>expect(within(teamSummary()).getByText('Under 20.5')).toBeInTheDocument());
  expect(within(teamSummary()).getByText('66.7%')).toBeInTheDocument();
  expect(within(teamSection()).getByRole('img',{name:/: 0 team points/})).toBeInTheDocument();
  expect(within(teamSection()).getByLabelText('Team points unavailable')).toHaveTextContent('—');
  fireEvent.change(screen.getByLabelText('Research market'),{target:{value:'GAME_TOTAL'}});await loaded();
  expect(screen.getByLabelText('Custom Game Total line')).toHaveValue(null);
  expect(within(chart()).getByRole('img',{name:/55 combined points/})).toBeInTheDocument();
});

it('isolates rapid market changes and cancels a late Team Total result',async()=>{
  let pending:{url:string;signal?:AbortSignal|null;resolve:(response:Response)=>void}|undefined;
  mock((url,init)=>url.includes('market=TEAM_TOTAL')?new Promise<Response>(resolve=>{pending={url,signal:init?.signal,resolve};}):json(fixture(url)));
  open();await loaded();chooseTeamTotal();await waitFor(()=>expect(pending).toBeDefined());
  expect(within(teamSection()).getByRole('status')).toHaveTextContent('Loading Team Total');expect(within(teamSection()).queryByRole('table')).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('Research market'),{target:{value:'GAME_TOTAL'}});await loaded();
  expect(pending!.signal?.aborted).toBe(true);pending!.resolve(json(fixture(pending!.url)));
  await waitFor(()=>expect(within(chart()).getByRole('img',{name:/55 combined points/})).toBeInTheDocument());
});

it('handles Team Total empty/errors and validates the team market response',async()=>{
  mock(url=>url.includes('market=TEAM_TOTAL')?json({},503):json(fixture(url)));open();await loaded();chooseTeamTotal();
  expect(await within(teamSection()).findByRole('alert')).toHaveTextContent('Team Total research could not be loaded');
  vi.stubGlobal('fetch',vi.fn((url:string)=>json(fixture(url.replace('TEAM_TOTAL','GAME_TOTAL')))));
  await expect(gameResearch(game().away_team,game(),'L5',null,'OVER',undefined,'TEAM_TOTAL')).rejects.toThrow('Invalid Team Total');
});

it.each(['no_h2h_games','matchup_kickoff_unknown'] as const)('shows Team Total %s explicitly',async reason=>{
  mock(url=>{
    if(!url.includes('market=TEAM_TOTAL'))return json(fixture(url));
    const response=noGameResearch(url);response.data.market='TEAM_TOTAL';response.data.summary.average_team_points=null;
    response.meta.unavailable_reason=reason;
    if(reason==='matchup_kickoff_unknown'){response.data.availability='UNAVAILABLE';response.meta.cutoff_utc=null;}
    return json(response);
  });
  open();await loaded();chooseTeamTotal();
  if(reason==='no_h2h_games')fireEvent.change(screen.getByLabelText('Research window'),{target:{value:'H2H'}});
  await within(teamSection()).findByText(reason==='no_h2h_games'?/No eligible head-to-head/:/Research unavailable: matchup kickoff/);
  expect(within(teamSection()).queryByRole('table')).not.toBeInTheDocument();expect(within(teamSection()).queryByRole('img')).not.toBeInTheDocument();
});

it('displays authoritative Team Total average/rate rather than recomputing the series',async()=>{
  mock(url=>{const response=fixture(url);if(response.data.market==='TEAM_TOTAL'&&response.data.line!==null){response.data.summary.average_team_points=77.7;response.data.summary.hit_rate=0.2;}return json(response);});
  open();await loaded();chooseTeamTotal();await teamLoaded();applyTeamLine('20');
  await waitFor(()=>expect(within(teamSummary()).getByText('20%')).toBeInTheDocument());
  expect(within(teamSummary()).getByText('77.7')).toBeInTheDocument();
});

// Synthetic margin-market responses; production outcomes always come from FastAPI.
function marginFixture(url:string):GameResearchResponse {
  const params=new URL(url,'http://test').searchParams,market=params.get('market') as 'SPREAD'|'MONEYLINE';
  const result=fixture(url.replace(market,'GAME_TOTAL')),data=result.data;
  data.market=market;
  const home=data.team.id===game().home_team.id;
  const own=[24,17,0,null],other=[20,20,0,14];
  data.observations=data.observations.map((row,i)=>{
    const teamScore=home?other[i]:own[i],opponentScore=home?own[i]:other[i];
    const margin=teamScore===null||opponentScore===null?null:teamScore-opponentScore;
    const delta=margin===null?null:margin+Number(data.line ?? 0);
    const outcome=delta===null||market==='SPREAD'&&data.line===null?'UNDETERMINED':market==='MONEYLINE'?(delta>0?'WIN':delta<0?'LOSS':'TIE'):delta>0?'COVER':delta<0?'FAIL':'PUSH';
    const reference={...row.reference_total,line:market==='SPREAD'&&i<2?(i===0?'-3.5':'3'):null,outcome:'UNDETERMINED' as const};
    return {...row,reported_points_scored:teamScore,reported_points_allowed:opponentScore,scoring_margin:margin,
      combined_points:teamScore!==null&&opponentScore!==null?teamScore+opponentScore:null,scores_available:margin!==null,
      outcome,outcome_unavailable_reason:margin===null?'scores_unavailable':market==='SPREAD'&&data.line===null?'threshold_required':null,
      reference_total:{...row.reference_total,line:null,outcome:'UNDETERMINED',provenance:null},reference_spread:reference};
  });
  const rows=data.observations,usable=rows.filter(row=>row.scoring_margin!==null),count=(value:string)=>rows.filter(row=>row.outcome===value).length;
  const active=market==='MONEYLINE'||data.line!==null;
  data.summary={...data.summary,average_combined_points:null,average_margin:usable.reduce((sum,row)=>sum+row.scoring_margin!,0)/usable.length,
    games_with_usable_scores:usable.length,games_without_usable_scores:rows.length-usable.length,
    over_count:null,under_count:null,push_count:market==='SPREAD'&&active?count('PUSH'):null,
    win_count:market==='MONEYLINE'?count('WIN'):null,loss_count:market==='MONEYLINE'?count('LOSS'):null,tie_count:market==='MONEYLINE'?count('TIE'):null,
    cover_count:market==='SPREAD'&&active?count('COVER'):null,fail_count:market==='SPREAD'&&active?count('FAIL'):null,
    hit_rate:active?count(market==='MONEYLINE'?'WIN':'COVER')/usable.length:null,
    hit_rate_numerator:active?count(market==='MONEYLINE'?'WIN':'COVER'):null,hit_rate_denominator:active?usable.length:null,
    hit_rate_denominator_policy:market==='MONEYLINE'?'usable_scores_including_ties':'usable_scores_including_pushes',outcomes_unavailable_reason:active?null:'threshold_required'};
  result.meta={...result.meta,games_with_reference_total:0,games_without_reference_total:rows.length,games_with_reference_spread:market==='SPREAD'?2:0,games_without_reference_spread:market==='SPREAD'?rows.length-2:rows.length};
  return result;
}
function mockMargins(){return mock(url=>json(/market=(SPREAD|MONEYLINE)/.test(url)?marginFixture(url):fixture(url)));}
function chooseMarket(market:string){fireEvent.change(screen.getByLabelText('Research market'),{target:{value:market}});}
const marginSection=(market:string)=>screen.getByRole('region',{name:`${market} Research`});
async function marginLoaded(market:string){return within(marginSection(market)).findByRole('table',{name:new RegExp(`Historical ${market} log`)});}
const marginSummary=(market:string)=>within(marginSection(market)).getByLabelText(`${market} summary`);
function applySpread(value:string){fireEvent.change(screen.getByLabelText('Custom Spread line'),{target:{value}});fireEvent.click(screen.getByRole('button',{name:'Apply line'}));}

it.each(['SPREAD','MONEYLINE'] as const)('preserves selected-team chronology and all windows in %s',async market=>{
  const fetcher=mockMargins();open();await loaded();chooseMarket(market);const label=market==='SPREAD'?'Spread':'Moneyline';await marginLoaded(label);
  for(const window of ['L3','L5','L10','L20','SEASON','H2H']){
    fireEvent.change(screen.getByLabelText('Research window'),{target:{value:window}});await marginLoaded(label);
    const section=marginSection(label),bars=within(section).getAllByRole('img'),table=within(section).getByRole('table');
    expect(bars.map(bar=>bar.getAttribute('data-game-id'))).toEqual(within(table).getAllByRole('row').slice(1).map(row=>row.getAttribute('data-game-id')).reverse());
    expect(within(section).getByRole('img',{name:/-3 scoring margin/})).toBeInTheDocument();
  }
  fireEvent.change(screen.getByLabelText('Analyze team history'),{target:{value:game().home_team.id}});await marginLoaded(label);
  expect(within(marginSection(label)).getByRole('img',{name:/-4 scoring margin/})).toBeInTheDocument();
  expect(fetcher.mock.calls.some(([url])=>url.includes(`/teams/${game().home_team.id}/game-research?`)&&url.includes(`market=${market}`)&&url.includes(`matchup_id=${game().id}`)&&url.includes('window=H2H'))).toBe(true);
});

it('supports negative/positive handicap, exact steps, pushes, and signed margin bar geometry',async()=>{
  mockMargins();open();await loaded();chooseMarket('SPREAD');await marginLoaded('Spread');
  expect(screen.queryByLabelText('Research side')).not.toBeInTheDocument();
  applySpread('-4');await waitFor(()=>expect(within(marginSummary('Spread')).getByText('0 / 2 / 1')).toBeInTheDocument());
  expect(within(marginSection('Spread')).getByLabelText('Spread handicap -4; margin threshold 4')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button',{name:'Increase Spread line by 0.5'}));
  await waitFor(()=>expect(within(marginSummary('Spread')).getByText('Selected-team handicap -3.5')).toBeInTheDocument());
  applySpread('3');await waitFor(()=>expect(within(marginSummary('Spread')).getByText('2 / 0 / 1')).toBeInTheDocument());
  expect(within(marginSection('Spread')).getByLabelText('Spread handicap 3; margin threshold -3')).toBeInTheDocument();
  applySpread('0');await waitFor(()=>expect(within(marginSummary('Spread')).getByText('1 / 1 / 1')).toBeInTheDocument());
  expect(within(marginSummary('Spread')).getByText('33.3%')).toBeInTheDocument();
  const section=marginSection('Spread');
  const negative=within(section).getByRole('img',{name:/-3 scoring margin/}).querySelector('rect')!;
  const positive=within(section).getByRole('img',{name:/: 4 scoring margin/}).querySelector('rect')!;
  expect(Number(negative.getAttribute('y'))).toBeGreaterThan(Number(positive.getAttribute('y')));
  expect(Number(negative.getAttribute('height'))).toBeGreaterThan(2);
  expect(within(section).getByLabelText('Scoring margin unavailable')).toHaveTextContent('—');
  expect(within(section).getByRole('columnheader',{name:'Unverified selected-team reference spread'})).toBeInTheDocument();
  expect(canonicalLine('-003.500000',true)).toBe('-3.5');expect(canonicalLine('-0',true)).toBe('0');expect(canonicalLine('-3')).toBeUndefined();
});

it('shows descriptive Moneyline W/L/T, not push settlement, thresholds or prices',async()=>{
  mockMargins();open();await loaded();chooseMarket('SPREAD');await marginLoaded('Spread');applySpread('-3');await marginLoaded('Spread');
  chooseMarket('MONEYLINE');await marginLoaded('Moneyline');
  expect(screen.queryByLabelText(/Custom .* line/)).not.toBeInTheDocument();expect(screen.queryByLabelText('Research side')).not.toBeInTheDocument();
  expect(within(marginSummary('Moneyline')).getByText('Wins / losses / ties')).toBeInTheDocument();
  expect(within(marginSummary('Moneyline')).getByText('1 / 1 / 1')).toBeInTheDocument();
  expect(within(marginSummary('Moneyline')).getByText('33.3%')).toBeInTheDocument();
  expect(within(marginSummary('Moneyline')).getByText(/3 usable scored games, including ties/)).toBeInTheDocument();
  expect(within(marginSection('Moneyline')).getByRole('img',{name:/0 scoring margin; Tie/})).toBeInTheDocument();
  expect(within(marginSection('Moneyline')).queryByRole('columnheader', { name: 'Moneyline prices' })).not.toBeInTheDocument();
  expect(within(marginSection('Moneyline')).getByLabelText('Win/loss boundary 0')).toBeInTheDocument();
  chooseMarket('GAME_TOTAL');await loaded();expect(screen.getByLabelText('Custom Game Total line')).toHaveValue(null);
  expect(within(chart()).getByRole('img',{name:/55 combined points/})).toBeInTheDocument();
});

it.each(['SPREAD','MONEYLINE'] as const)('rejects invalid margin data for %s',async market=>{
  vi.stubGlobal('fetch',vi.fn((url:string)=>{const result=marginFixture(url);result.data.observations[0].scoring_margin=undefined;return json(result);}));
  await expect(gameResearch(game().away_team,game(),'L5',null,'OVER',undefined,market)).rejects.toThrow('Invalid');
});

it('isolates rapid margin market changes and ignores late spread results',async()=>{
  let pending:{url:string;signal?:AbortSignal|null;resolve:(value:Response)=>void}|undefined;
  mock((url,init)=>url.includes('market=SPREAD')?new Promise<Response>(resolve=>{pending={url,signal:init?.signal,resolve};}):json(url.includes('market=MONEYLINE')?marginFixture(url):fixture(url)));
  open();await loaded();chooseMarket('SPREAD');await waitFor(()=>expect(pending).toBeDefined());
  expect(within(marginSection('Spread')).getByRole('status')).toHaveTextContent('Loading Spread');
  chooseMarket('MONEYLINE');await marginLoaded('Moneyline');expect(pending!.signal?.aborted).toBe(true);
  pending!.resolve(json(marginFixture(pending!.url)));
  await waitFor(()=>expect(within(marginSummary('Moneyline')).getByText('Wins / losses / ties')).toBeInTheDocument());
});

it('renders backend Moneyline rates and negative means in both themes',async()=>{
  mock(url=>{const result=/market=(SPREAD|MONEYLINE)/.test(url)?marginFixture(url):fixture(url);if(result.data.market==='MONEYLINE'){result.data.summary.hit_rate=0.42;result.data.summary.average_margin=-9.9;}return json(result);});
  open();await loaded();chooseMarket('MONEYLINE');await marginLoaded('Moneyline');
  for(const theme of ['dark','light']){
    fireEvent.change(screen.getByLabelText('Theme'),{target:{value:theme}});expect(document.documentElement.classList.contains('dark')).toBe(theme==='dark');
    expect(within(marginSummary('Moneyline')).getByText('42%')).toBeInTheDocument();expect(within(marginSummary('Moneyline')).getByText('-9.9')).toBeInTheDocument();
    expect(within(marginSection('Moneyline')).getByRole('img',{name:/4 scoring margin; Win/})).toHaveClass('research-outcome-win');
    expect(within(marginSection('Moneyline')).getByRole('img',{name:/-3 scoring margin; Loss/})).toHaveClass('research-outcome-loss');
  }
});

it.each(['SPREAD','MONEYLINE'] as const)('handles %s failures without breaking Game Total recovery',async market=>{
  mock(url=>url.includes(`market=${market}`)?json({},503):json(fixture(url)));open();await loaded();chooseMarket(market);
  const label=market==='SPREAD'?'Spread':'Moneyline';expect(await within(marginSection(label)).findByRole('alert')).toHaveTextContent(`${label} research could not be loaded`);
  chooseMarket('GAME_TOTAL');await loaded();expect(chart()).toBeInTheDocument();
});
