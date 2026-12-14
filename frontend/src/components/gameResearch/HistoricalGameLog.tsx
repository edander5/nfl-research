import { TeamMark } from '../TeamMark';
import { observationPoints, marketLabel, metricLabel } from '../../api/gameResearch';
import type { ResearchMarket } from '../../api/gameResearch';
import { Link } from 'react-router';
import type { GameObservation, ResearchSide } from '../../api/gameResearch';
import { historyDate, outcomeLabel } from './HistoricalGameTrendsChart';

export function HistoricalGameLog({observations,line,side,market='GAME_TOTAL'}: {market?:ResearchMarket;observations:GameObservation[];line:string|null;side:ResearchSide}) {
  const label=marketLabel(market),pointsLabel=metricLabel(market);
  return <div className="research-table-wrap game-research-log" role="region" aria-label={`${label} historical log`} tabIndex={0}>
    <table className="research-table"><caption>Historical {label} log · newest first · same games as the chart · dates in UTC</caption>
      <thead><tr>{['Date / week','Opponent','Home / away','Team score','Opponent score',pointsLabel,market==='SPREAD'?'Unverified selected-team reference spread':market==='MONEYLINE'?'Moneyline prices':'Unverified reference total',market==='MONEYLINE'?'Reported-score result':'At custom line','Status / score finality'].map(label=><th scope="col" key={label}>{label}</th>)}</tr></thead>
      <tbody>{observations.map(row=>{const reference=market==='SPREAD'?row.reference_spread!:row.reference_total;return <tr key={row.game_id} data-game-id={row.game_id}>
        <th scope="row"><Link className="text-link" to={`/games/${encodeURIComponent(row.game_id)}`}>{historyDate(row)} · W{row.week}</Link></th>
        <td><TeamMark team={row.opponent}/></td><td>{row.side==='HOME'?'Home':'Away'}</td>
        <td>{row.reported_points_scored ?? '—'}</td><td>{row.reported_points_allowed ?? '—'}</td><td>{observationPoints(row,market) ?? <span aria-label={`${pointsLabel} unavailable`}>—</span>}</td>
        <td>{market==='MONEYLINE'?'Not supplied':reference.line ?? <span aria-label={market==='SPREAD'?'Reference spread unavailable':'Reference total unavailable'}>—</span>}<small className="cell-note">{market==='MONEYLINE'?'Historical score results, not odds':reference.line===null ? 'Reference unavailable' : `${reference.outcome} at source reference; quote time/book unknown`}</small></td>
        <td className={`research-outcome-${outcomeLabel(row.outcome,side).toLowerCase()}`}>{market==='MONEYLINE'?outcomeLabel(row.outcome,side):line===null?'Line not entered':`${outcomeLabel(row.outcome,side)} · ${row.outcome} at ${line}`}</td>
        <td>{row.status} · {row.score_finality}</td>
      </tr>;})}</tbody>
    </table>
  </div>;
}
