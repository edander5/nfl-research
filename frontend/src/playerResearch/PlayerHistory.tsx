import { TeamLogo, teamName } from '../components/TeamLogo';
import { useState } from 'react';
import type { PlayerGame, PlayerMetric } from '../api/playerGames';
import { gameDate, playerHistory, resultColors } from './history';
import type { PlayerHistoryRow } from './history';

type MetricColumn = [PlayerMetric, string];
type History = ReturnType<typeof playerHistory>;
const percent = new Intl.NumberFormat('en-US', { style: 'percent', maximumFractionDigits: 1 });
const decimal = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 });

export function PlayerHistory({ games, metric, label, columns, line }: {
  games: PlayerGame[];
  metric: PlayerMetric;
  label: string;
  columns: MetricColumn[];
  line: number | null;
}) {
  const history = playerHistory(games, metric, line);
  const { rows, recorded, average, over, under, push } = history;
  const rate = (count: number) => line === null || recorded === 0 ? '—' : percent.format(count / recorded);
  const count = (value: number) => line === null ? '—' : value;
  const source = "Player";
  const orderedColumns: MetricColumn[] = [[metric, label], ...columns.filter(([key]) => key !== metric)];
  return <>
    <div className="game-research-summary" aria-label={`${source} statistics summary`}>
      <div><span>Over</span><strong>{rate(over)}</strong><small>{count(over)} over</small></div>
      <div><span>Under</span><strong>{rate(under)}</strong><small>{count(under)} under</small></div>
      <div><span>Average {label.toLowerCase()}</span><strong>{average === null ? '—' : decimal.format(average)}</strong><small>{count(push)} {line !== null && push === 1 ? 'push' : 'pushes'}</small></div>
      <small>{recorded} games</small>
    </div>
    <PlayerChart rows={rows} line={line} label={label} source={source} />
    <div className="research-table-wrap game-research-log" role="region" aria-label={`${source} game log`} tabIndex={0}>
      <table className="research-table">
        <caption>{source} · Game log</caption>
        <thead><tr>
          <th scope="col">Game date</th><th scope="col">Opponent</th><th scope="col">Historical team</th>
          {orderedColumns.map(([key, name]) => <th scope="col" key={key}>{name}</th>)}
          <th scope="col">Result</th>
        </tr></thead>
        <tbody>{[...rows.filter(row => gameDate(row.game)).reverse(), ...rows.filter(row => !gameDate(row.game))].map(({ game, result }) =>
          <tr key={game.game_id}>
            <th scope="row">{gameDate(game) ?? 'Date unavailable'}</th>
            <td>{game.side === 'HOME' ? 'vs' : 'at'} <TeamLogo team={game.opponent}/></td>
            <td><TeamLogo team={game.team}/></td>
            {orderedColumns.map(([key]) => <td key={key} className={key === metric ? 'font-semibold' : undefined}>{game[key] ?? '—'}</td>)}
            <td className={resultColors[result]}>{result === 'No line' || result === 'Unavailable' ? '—' : result}</td>
          </tr>)}</tbody>
      </table>
    </div>
  </>;
}

function PlayerChart({ rows, line, label, source }: {
  rows: PlayerHistoryRow[]; line: number | null; label: string; source: string;
}) {
  const [activeId, setActiveId] = useState<string | null>(null);
  const active = rows.find(row => row.game.game_id === activeId);
  const values = rows.flatMap(row => row.value === null ? [] : [row.value]);
  const floor = Math.min(0, ...values, line ?? 0);
  const ceiling = Math.max(1, ...values, line ?? 0);
  const step = Math.max(1, Math.ceil((ceiling - floor) / 4));
  const min = Math.floor(floor / step) * step;
  const max = Math.ceil(ceiling / step) * step;
  const ticks = Array.from({ length: (max - min) / step + 1 }, (_, index) => min + index * step);
  const left = 70;
  const width = Math.max(560, rows.length * 78 + left + 16);
  const spacing = (width - left - 16) / rows.length;
  const y = (value: number) => 213 - (value - min) / (max - min) * 174;
  const baseline = y(0);
  function details({ game, value, result }: PlayerHistoryRow) {
    return `${gameDate(game) ?? 'Date unavailable'} · ${teamName(game.team)} ${game.side === 'HOME' ? 'vs' : 'at'} ${teamName(game.opponent)} · ${label}: ${value ?? 'unavailable'} · ${result}`;
  }
  return <figure className="historical-chart">
    <figcaption>{source} · {label} by game</figcaption>
    <p className="research-chart-legend">
      <span className={resultColors.Over}>Over</span> · <span className={resultColors.Under}>Under</span> · Push
    </p>
    <div className="historical-chart-scroll" role="region" aria-label="Player history chart" tabIndex={0}>
      <svg viewBox={`0 0 ${width} 267`} style={{ minWidth: width }} role="group" aria-label={`${source} · ${label} history`}>
        {ticks.map(value => <g key={value}>
          <line x1={left} x2={width - 16} y1={y(value)} y2={y(value)} className="research-grid-line" />
          <text x={left - 8} y={y(value) + 4} textAnchor="end">{value}</text>
        </g>)}
        {line !== null && <g className="research-threshold">
          <text x={left + 4} y={Math.max(16, y(line) - 7)}>Line {line}</text>
          <line x1={left} x2={width - 16} y1={y(line)} y2={y(line)} />
        </g>}
        {rows.map((row, index) => {
          const { game, value, result } = row;
          const center = left + spacing * (index + 0.5);
          const top = value === null || value === 0 ? baseline - 2 : Math.min(y(value), baseline);
          const height = value === null ? 5 : Math.max(2, Math.abs(y(value) - baseline));
          return <g key={game.game_id} className={`research-bar ${resultColors[result]}`}
            role="img" aria-label={details(row)} tabIndex={0}
            onPointerEnter={() => setActiveId(game.game_id)} onFocus={() => setActiveId(game.game_id)}>
            <title>{details(row)}</title>
            <rect x={center - 15} y={top} width={30} height={height} className={value === null ? 'research-missing-bar' : undefined} />
            <text x={center} y={top - 5} textAnchor="middle">{value ?? '—'}</text>
            <TeamLogo team={game.opponent} x={center} y={233}/>
            <text x={center} y={250} textAnchor="middle">{gameDate(game)?.slice(5) ?? 'Undated'}</text>
          </g>;
        })}
      </svg>
    </div>
    <p className="research-chart-detail" aria-live="polite">{active && <>
      {gameDate(active.game) ?? 'Date unavailable'} · <TeamLogo team={active.game.team}/> {active.game.side === 'HOME' ? 'vs' : 'at'} <TeamLogo team={active.game.opponent}/> · {label}: {active.value ?? 'unavailable'} · {active.result}
    </>}</p>
  </figure>;
}
