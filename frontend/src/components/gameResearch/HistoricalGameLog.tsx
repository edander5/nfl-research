import { TeamLogo } from '../TeamLogo';
import { observationPoints, marketLabel, metricLabel } from '../../api/gameResearch';
import type { ResearchMarket } from '../../api/gameResearch';
import { Link } from 'react-router';
import type { GameObservation, ResearchSide } from '../../api/gameResearch';
import { historyDate, observationScoreLabel, outcomeLabel } from './HistoricalGameTrendsChart';

export function HistoricalGameLog({observations,line,side,market='GAME_TOTAL'}: {market?:ResearchMarket;observations:GameObservation[];line:string|null;side:ResearchSide}) {
  const label = marketLabel(market), pointsLabel = metricLabel(market);
  const moneyline = market === 'MONEYLINE';
  const columns = ['Date / week', 'Opponent', 'Home / away', 'Team score', 'Opponent score', pointsLabel,
    ...(moneyline ? [] : [market === 'SPREAD' ? 'Unverified selected-team reference spread' : 'Unverified reference total']),
    moneyline ? 'Reported-score result' : 'At custom line', 'Score status'];
  return <div className="research-table-wrap game-research-log" role="region" aria-label={`${label} historical log`} tabIndex={0}>
    <table className="research-table"><caption>Historical {label} log · newest first · same games as the chart · dates in UTC</caption>
      <thead><tr>{columns.map(label=><th scope="col" key={label}>{label}</th>)}</tr></thead>
      <tbody>{observations.map(row=>{const reference=market==='SPREAD'?row.reference_spread!:row.reference_total;return <tr key={row.game_id} data-game-id={row.game_id}>
        <th scope="row"><Link className="text-link" to={`/games/${encodeURIComponent(row.game_id)}`}>{historyDate(row)} · W{row.week}</Link></th>
        <td><TeamLogo team={row.opponent}/></td><td>{row.side==='HOME'?'Home':'Away'}</td>
        <td>{row.reported_points_scored ?? '—'}</td><td>{row.reported_points_allowed ?? '—'}</td><td>{observationPoints(row,market) ?? <span aria-label={`${pointsLabel} unavailable`}>—</span>}</td>
        {!moneyline && <td>{reference.line === null ? <span aria-label={market === 'SPREAD' ? 'Reference spread unavailable' : 'Reference total unavailable'}>—</span> : <>{reference.line}<small className="cell-note">{reference.outcome} at reference line</small></>}</td>}
        <td className={`research-outcome-${outcomeLabel(row.outcome,side).toLowerCase()}`}>{market==='MONEYLINE'?outcomeLabel(row.outcome,side):line===null?'Line not entered':`${outcomeLabel(row.outcome,side)} · ${row.outcome} at ${line}`}</td>
        <td>{observationScoreLabel(row)}</td>
      </tr>;})}</tbody>
    </table>
  </div>;
}
