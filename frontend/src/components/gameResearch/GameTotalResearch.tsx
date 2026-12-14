import { teamName } from '../TeamMark';
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { gameResearch, marketLabel, isMarginMarket } from '../../api/gameResearch';
import type { GameResearchResponse, ResearchMarket, ResearchSide, ResearchWindow } from '../../api/gameResearch';
import type { Game } from '../../api/types';
import { numeric, stageLabels } from '../../rankings/state';
import { Loading, SourceLink } from '../shared';
import { BettingLineControl, RecentGamesSelector, researchWindows } from './ResearchControls';
import { HistoricalGameTrendsChart } from './HistoricalGameTrendsChart';
import { HistoricalGameLog } from './HistoricalGameLog';

export function HitRateSummary({response}: {response:GameResearchResponse}) {
  const {data,meta}=response,summary=data.summary;
  const marginMarket=isMarginMarket(data.market),moneyline=data.market==='MONEYLINE';
  const hits=marginMarket?(moneyline?summary.win_count:summary.cover_count):data.side==='OVER'?summary.over_count:summary.under_count;
  const misses=marginMarket?(moneyline?summary.loss_count:summary.fail_count):data.side==='OVER'?summary.under_count:summary.over_count;
  return <div className="game-research-summary" aria-label={`${marketLabel(data.market)} summary`}>
    <div><span>{moneyline?'Reported-score win rate':data.market==='SPREAD'?`Selected-team handicap ${data.line ?? '— (line not entered)'}`:`${data.side==='OVER'?'Over':'Under'} ${data.line ?? '— (line not entered)'}`}</span><strong>{summary.hit_rate===null?'Hit rate unavailable':new Intl.NumberFormat('en-US',{style:'percent',maximumFractionDigits:1}).format(summary.hit_rate)}</strong></div>
    <div><span>{moneyline?'Wins / losses / ties':data.market==='SPREAD'?'Covers / failures / pushes':'Hits / misses / pushes'}</span><strong>{hits ?? '—'} / {misses ?? '—'} / {(moneyline?summary.tie_count:summary.push_count) ?? '—'}</strong><small>Denominator: {summary.hit_rate_denominator ?? 'unavailable'} usable scored games, including {moneyline?'ties':'pushes'}.</small></div>
    <div><span>Average {marginMarket?'scoring margin':data.market==='TEAM_TOTAL'?'team points':'combined points'}</span><strong>{numeric(marginMarket?summary.average_margin ?? null:data.market==='TEAM_TOTAL'?summary.average_team_points ?? null:summary.average_combined_points,1)}</strong><small>{summary.games_with_usable_scores} scored of {summary.eligible_game_count} selected games · {summary.games_without_usable_scores} scores unavailable</small></div>
    <details className="policy"><summary>Data &amp; methodology</summary><p className="coverage-note">{researchWindows[data.window]} ({summary.eligible_game_count} available){data.requested_game_count!==null?` / ${data.requested_game_count} requested`:''}. {(!meta.window_complete||!meta.scores_complete||!meta.references_complete)&&'Partial coverage. '}{moneyline?'Moneyline prices are not supplied.':data.market==='SPREAD'?`${meta.games_without_reference_spread} reference spreads unavailable`:`${meta.games_without_reference_total} reference totals unavailable`} · {meta.excluded_unknown_kickoff_games} accepted games excluded for unknown kickoff.</p></details>
  </div>;
}

export function GameTotalResearch({game}: {game:Game}) {
  const [market,setMarket]=useState<ResearchMarket>('GAME_TOTAL');
  const label=marketLabel(market),marginMarket=isMarginMarket(market),moneyline=market==='MONEYLINE';
  const [teamId,setTeamId]=useState(game.away_team.id);
  const [window,setWindow]=useState<ResearchWindow>('L5');
  const [line,setLine]=useState<string|null>(null);
  const [side,setSide]=useState<ResearchSide>('OVER');
  const team=teamId===game.away_team.id?game.away_team:game.home_team;
  const opponent=team.id===game.away_team.id?game.home_team:game.away_team;
  const query=useQuery({queryKey:['game-total-research',game.id,team.id,game.season,game.season_type,window,line,side,market],
    queryFn:({signal})=>gameResearch(team,game,window,line,side,signal,market),retry:false,staleTime:60_000,refetchOnWindowFocus:false});
  const response=query.data;
  return <section className="game-total-research" aria-labelledby="game-total-research-title">
    <div className="section-heading"><div><p className="eyebrow">{game.season} / {stageLabels[game.season_type]} / FULL GAME</p><h2 id="game-total-research-title">{label} Research</h2><p className="subtitle">{team.name} history · current opponent: {opponent.name}</p></div></div>
    <div className="game-research-controls">
      <div className="season-control"><label htmlFor="research-market">Research market</label><select id="research-market" value={market} onChange={event=>{setMarket(event.target.value as ResearchMarket);setLine(null);if(isMarginMarket(event.target.value as ResearchMarket))setSide('OVER');}}><option value="GAME_TOTAL">Game Total</option><option value="TEAM_TOTAL">Team Total</option><option value="SPREAD">Spread</option><option value="MONEYLINE">Moneyline</option></select></div>
      <div className="season-control"><label htmlFor="game-research-team">Analyze team history</label><select id="game-research-team" value={team.id} onChange={event=>setTeamId(event.target.value)}>{[game.away_team,game.home_team].map(item=><option key={item.id} value={item.id}>{teamName(item)}</option>)}</select></div>
      <RecentGamesSelector value={window} onChange={setWindow}/>
      {!marginMarket&&<div className="season-control"><label htmlFor="game-research-side">Research side</label><select id="game-research-side" value={side} onChange={event=>setSide(event.target.value as ResearchSide)}><option value="OVER">Over</option><option value="UNDER">Under</option></select></div>}
      {!moneyline&&<BettingLineControl key={market} label={label} signed={market==='SPREAD'} line={line} onChange={setLine}/> }
    </div>
    {query.isError&&<div role="alert" className="error-panel"><strong>{response?'Reload failed; showing previously loaded results for these controls.':`${label} research could not be loaded.`}</strong><button className="button secondary" onClick={()=>void query.refetch()}>Retry {label} research</button></div>}
    {query.isPending?<Loading label={`Loading ${label} research…`}/>:response&&<>
      <HitRateSummary response={response}/>
      {response.data.line===null&&!moneyline&&<p className="coverage-note">Enter and apply a custom line to see hit rates and {market==='SPREAD'?'cover/failure':'hit/miss'} outcomes.</p>}
      {response.data.availability==='UNAVAILABLE'?<p role="status">Research unavailable: {response.meta.unavailable_reason==='matchup_kickoff_unknown'?'matchup kickoff is unknown; chronology cannot be established.':'opponent identity is unavailable.'}</p>:
        response.data.observations.length===0?<p role="status">{window==='H2H'?'No eligible head-to-head games against this opponent in the selected season and stage.':'No eligible historical games before this matchup in the selected season and stage.'}</p>:<>
          <HistoricalGameTrendsChart key={`${market}-${team.id}-${window}-${line}-${side}`} observations={response.data.observations} line={response.data.line} side={response.data.side} market={response.data.market}/>
          <HistoricalGameLog observations={response.data.observations} line={response.data.line} side={response.data.side} market={response.data.market}/>
        </>}
      <button className="button secondary" disabled={query.isFetching} onClick={()=>void query.refetch()}>{query.isFetching?`Refreshing ${label} research…`:`Refresh ${label} research`}</button>
      <details className="policy"><summary>{label} eligibility &amp; provenance</summary>    <p className="coverage-note">Current accepted, source-reported scores; UNKNOWN and unverified finality remain explicit. Matchup chronology is not an independently verified pregame snapshot. Reference lines are not verified closing odds or live offers.</p>
    {market==='TEAM_TOTAL'&&<p className="coverage-note">Selected-team points scored only. No sportsbook team-total reference lines are available; implied totals are not offers. Changing market clears the custom line.</p>}
    {marginMarket&&<p className="coverage-note">{moneyline?'Descriptive reported-score wins, losses and ties; no sportsbook prices, settlement claims or implied probabilities.':'Selected-team handicap: a cover requires scoring margin + handicap > 0; equality is a push. Historical references stay separate.'} Changing market clears the manual line.</p>}
<p>Cutoff (UTC): {response.meta.cutoff_utc ?? 'Unavailable'}. Same season and {stageLabels[game.season_type]} only.</p><p>{response.meta.selection_semantics}</p><p>{response.meta.threshold_semantics}</p><p>{response.meta.reference_semantics}</p>
        {response.data.observations.map(row=>{const reference=market==='SPREAD'?row.reference_spread:row.reference_total;return <div key={row.game_id}><strong>W{row.week} · {row.opponent.code}</strong><p>Accepted pair {row.accepted_pair_id} · generation {row.selection_generation} · {row.provenance.attribution ?? 'Attribution unavailable'}</p><SourceLink url={row.provenance.documented_source_url}>Statistics source</SourceLink>{reference?.provenance&&<p>Reference artifact {reference?.provenance.artifact_id} · recorded {reference?.provenance.artifact_recorded_at}; not a quote timestamp.</p>}</div>;})}
      </details>
    </>}
  </section>;
}
