import { TeamLogo } from '../TeamLogo';
import { observationValue, marketLabel, isPuntMarket, isMarginMarket, metricLabel } from '../../api/gameResearch';
import type { ResearchMarket } from '../../api/gameResearch';
import { useId, useState } from 'react';
import type { GameObservation, ResearchSide, TotalOutcome } from '../../api/gameResearch';

export function outcomeLabel(outcome:TotalOutcome,side:ResearchSide):string {
  if (['WIN','LOSS','TIE','COVER','FAIL'].includes(outcome)) return ({WIN:'Win',LOSS:'Loss',TIE:'Tie',COVER:'Cover',FAIL:'Failure'} as Record<string,string>)[outcome];
  return outcome==='PUSH' ? 'Push' : outcome==='UNDETERMINED' ? 'Unavailable' : outcome===side ? 'Hit' : 'Miss';
}
export function observationScoreLabel(row: GameObservation) {
  if (row.reported_points_scored === null || row.reported_points_allowed === null) return 'Score unavailable';
  return row.status === 'FINAL' && row.score_finality === 'CONFIRMED_FINAL' ? 'Final' : 'Reported';
}

export function historyDate(row:GameObservation):string {
  return row.scheduled_kickoff_utc ? new Intl.DateTimeFormat('en-US',{month:'short',day:'numeric',year:'numeric',timeZone:'UTC'}).format(new Date(row.scheduled_kickoff_utc)) : 'Date unavailable';
}
export function HistoricalGameTrendsChart({observations,line,side,market='GAME_TOTAL'}: {market?:ResearchMarket;observations:GameObservation[];line:string|null;side:ResearchSide}) {
  const id=useId();
  const label=marketLabel(market),pointsLabel=metricLabel(market).toLowerCase();
  const puntMarket=isPuntMarket(market);
  const [active,setActive]=useState<string|null>(null);
  const games=[...observations].reverse();
  // Geometry only. All plotted values and outcome colors come from the API.
  const width=Math.max(600,games.length*58+70),height=300,left=48,bottom=220;
  const threshold=market==='MONEYLINE'?0:line===null?null:market==='SPREAD'?-Number(line):Number(line);
  const values=games.map(row=>observationValue(row,market) ?? 0);
  const ceiling=Math.max(10,Math.ceil(Math.max(...values,threshold ?? 0)/10)*10);
  const floor=isMarginMarket(market)?Math.min(-10,Math.floor(Math.min(...values,threshold ?? 0)/10)*10):0;
  const y=(value:number)=>bottom-(value-floor)/(ceiling-floor)*185;
  const baseline=y(0);
  const spacing=(width-left-20)/Math.max(1,games.length);
  const selected=games.find(row=>row.game_id===active);
  return <figure className="historical-chart">
    <figcaption>{metricLabel(market)} by game · oldest first · UTC dates</figcaption>
    <p className="research-chart-legend">{market==='MONEYLINE'?'Win · Loss · Tie · Unavailable.':market==='SPREAD'?'Cover · Failure · Push · Unavailable.':'Hit · Miss · Push · Unavailable.'}</p>
    <div className="historical-chart-scroll" role="region" aria-label={`${label} history chart`} tabIndex={0}>
      <svg viewBox={`0 0 ${width} ${height}`} style={{minWidth:Math.max(420,games.length*46)}} aria-labelledby={`${id}-title ${id}-description`} role="group">
        <title id={`${id}-title`}>Historical {pointsLabel}</title><desc id={`${id}-description`}>{isMarginMarket(market)?'Signed margin axis; bars extend from zero.':puntMarket?'Zero-based punt count axis.':'Zero-based points axis.'} Each game is also listed in the historical log. Dashed markers represent {puntMarket?'unavailable punt counts.':'missing scores, not zero.'}</desc>
        {[0,1,2,3,4].map(tick=>{const value=floor+(ceiling-floor)*tick/4;return <g key={tick}><line x1={left} x2={width-10} y1={y(value)} y2={y(value)} className="research-grid-line"/><text x={left-8} y={y(value)+4} textAnchor="end">{value}</text></g>;})}
        <line x1={left} x2={width-10} y1={baseline} y2={baseline} className="research-grid-line" strokeWidth={2}/>
        {threshold!==null && <g className="research-threshold" aria-label={market==='SPREAD'?`Spread handicap ${line}; margin threshold ${threshold}`:market==='MONEYLINE'?'Win/loss boundary 0':`Custom threshold ${line}`}><line x1={left} x2={width-10} y1={y(threshold)} y2={y(threshold)}/><text x={left+4} y={Math.max(15,y(threshold)-6)}>{market==='SPREAD'?`Handicap ${line} / margin threshold ${threshold}`:market==='MONEYLINE'?'Win/loss boundary 0':`Custom line ${line}`}</text></g>}
        {games.map((row,index)=>{
          const points=observationValue(row,market);
          const label=outcomeLabel(row.outcome,side),x=left+spacing*index+spacing*0.15;
          const details=`${historyDate(row)}, week ${row.week}, ${row.side==='HOME'?'vs':'at'} ${row.opponent.code}: ${points===null?(puntMarket?'punt count unavailable':'scores unavailable'):`${points} ${pointsLabel}`}; ${label}${row.outcome==='UNDETERMINED'?'':` (${row.outcome})`}.`;
          return <g key={row.game_id} data-game-id={row.game_id} className={`research-bar research-outcome-${label.toLowerCase()}`} tabIndex={0} role="img" aria-label={details} onFocus={()=>setActive(row.game_id)} onMouseEnter={()=>setActive(row.game_id)}>
            <title>{details}</title><rect x={x} width={spacing*0.7} y={points===null?baseline-8:points===0?baseline-2:Math.min(baseline,y(points))} height={points===null?8:Math.max(2,Math.abs(baseline-y(points!)))} className={points===null?'research-missing-bar':undefined}/>
            <text x={x+spacing*0.35} y={points===null?baseline-14:points!<0?Math.min(bottom-8,y(points!)+14):Math.max(14,y(points!)-6)} textAnchor="middle">{points ?? '—'}</text>
            <TeamLogo team={row.opponent} x={x+spacing*0.35} y={bottom+18}/><text x={x+spacing*0.35} y={bottom+34} textAnchor="middle">{row.scheduled_kickoff_utc?.slice(5,10)}</text>
          </g>;
        })}
      </svg>
    </div>
    <p className="research-chart-detail" aria-live="polite">{selected ? puntMarket ? <>
      {historyDate(selected)} · W{selected.week} · <TeamLogo team={selected.team} label="abbreviation"/> vs <TeamLogo team={selected.opponent} label="abbreviation"/> · {label} {observationValue(selected, market) ?? 'unavailable'} · {outcomeLabel(selected.outcome, side)}.
    </> : <>
      {historyDate(selected)} · W{selected.week} · <TeamLogo team={selected.team} label="abbreviation"/> {selected.reported_points_scored ?? '—'}–{selected.reported_points_allowed ?? '—'} <TeamLogo team={selected.opponent} label="abbreviation"/> · {isMarginMarket(market) ? 'Margin' : 'Total'} {observationValue(selected, market) ?? 'unavailable'} · {outcomeLabel(selected.outcome, side)}. {observationScoreLabel(selected)}.
    </> : puntMarket ? 'Select a game bar to see its punt count and result.' : 'Select a game bar to see its score and result.'}</p>
  </figure>;
}
