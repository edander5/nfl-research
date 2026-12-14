import { TeamLogo, teamName } from '../TeamLogo';
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { gameResearch, marketLabel, isMarginMarket } from '../../api/gameResearch';
import type { GameResearchResponse, ResearchMarket, ResearchSide, ResearchWindow } from '../../api/gameResearch';
import type { Game } from '../../api/types';
import { numeric, stageLabels } from '../../rankings/state';
import { Loading, SourceLink } from '../shared';
import { BettingLineControl, RecentGamesSelector } from './ResearchControls';
import { HistoricalGameTrendsChart } from './HistoricalGameTrendsChart';
import { HistoricalGameLog } from './HistoricalGameLog';

export function HitRateSummary({response}: {response:GameResearchResponse}) {
  const {data}=response,summary=data.summary;
  const marginMarket=isMarginMarket(data.market),moneyline=data.market==='MONEYLINE';
  const hits=marginMarket?(moneyline?summary.win_count:summary.cover_count):data.side==='OVER'?summary.over_count:summary.under_count;
  const misses=marginMarket?(moneyline?summary.loss_count:summary.fail_count):data.side==='OVER'?summary.under_count:summary.over_count;
  return <div className="game-research-summary" aria-label={`${marketLabel(data.market)} summary`}>
    <div><span>{moneyline?'Reported-score win rate':data.market==='SPREAD'?`Selected-team handicap ${data.line ?? '— (line not entered)'}`:`${data.side==='OVER'?'Over':'Under'} ${data.line ?? '— (line not entered)'}`}</span><strong>{summary.hit_rate===null?'Hit rate unavailable':new Intl.NumberFormat('en-US',{style:'percent',maximumFractionDigits:1}).format(summary.hit_rate)}</strong></div>
    <div><span>{moneyline?'Wins / losses / ties':data.market==='SPREAD'?'Covers / failures / pushes':'Hits / misses / pushes'}</span><strong>{hits ?? '—'} / {misses ?? '—'} / {(moneyline?summary.tie_count:summary.push_count) ?? '—'}</strong><small>{summary.hit_rate_denominator ?? 'unavailable'} usable scored games, including {moneyline?'ties':'pushes'}.</small></div>
    <div><span>Average {marginMarket?'scoring margin':data.market==='TEAM_TOTAL'?'team points':'combined points'}</span><strong>{numeric(marginMarket?summary.average_margin ?? null:data.market==='TEAM_TOTAL'?summary.average_team_points ?? null:summary.average_combined_points,1)}</strong><small>{summary.games_with_usable_scores} scored of {summary.eligible_game_count} selected games · {summary.games_without_usable_scores} scores unavailable</small></div>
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
  return <section id="market-research" tabIndex={-1} className="game-total-research" aria-labelledby="game-total-research-title">
    <div className="section-heading"><div><h2 id="game-total-research-title">{label} Research</h2><p className="subtitle"><TeamLogo team={team}/> history · current opponent: <TeamLogo team={opponent}/></p></div></div>
    <div className="game-research-controls">
      <div className="season-control"><label htmlFor="research-market">Research market</label><select id="research-market" value={market} onChange={event=>{setMarket(event.target.value as ResearchMarket);setLine(null);if(isMarginMarket(event.target.value as ResearchMarket))setSide('OVER');}}><option value="GAME_TOTAL">Game Total</option><option value="TEAM_TOTAL">Team Total</option><option value="SPREAD">Spread</option><option value="MONEYLINE">Moneyline</option></select></div>
      <div className="season-control"><label htmlFor="game-research-team">Analyze team history</label><div className="flex items-center"><TeamLogo team={team} label="none"/><select id="game-research-team" className="min-w-0 flex-1" value={team.id} onChange={event=>setTeamId(event.target.value)}>{[game.away_team,game.home_team].map(item=><option key={item.id} value={item.id}>{teamName(item)}</option>)}</select></div></div>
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
      <details className="policy"><summary>Data &amp; methodology</summary>
        <p>Research uses source-reported scores from games dated before this matchup’s kickoff in the {game.season} {stageLabels[game.season_type].toLowerCase()}. Reference lines are unverified. Custom-line results are hypothetical.</p>
        <p>{moneyline ? 'Win rates include ties in the sample.' : 'Hit rates include pushes in the sample.'} {response.data.summary.eligible_game_count} games available{response.data.requested_game_count !== null ? ` of ${response.data.requested_game_count} requested` : ''}.</p>
        {(!response.meta.window_complete || !response.meta.scores_complete || (!moneyline && !response.meta.references_complete)) &&
          <p>Partial coverage. Some games, scores, or reference lines are unavailable.</p>}
        {[...new Map(response.data.observations.map(row => [row.provenance.documented_source_url, row.provenance])).values()].map(source => <p key={source.documented_source_url}>
          {source.attribution ?? 'nflverse / nflfastR'} · <SourceLink url={source.documented_source_url}>Statistics source</SourceLink> · <SourceLink url={source.license_url}>Data license</SourceLink>
        </p>)}
      </details>
    </>}
  </section>;
}
