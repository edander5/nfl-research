import { TeamLogo } from './TeamLogo';
import { useState } from 'react';
import type { KeyboardEvent } from 'react';
import { useQueries, useQuery } from '@tanstack/react-query';
import { Link, useLocation, useNavigate } from 'react-router';
import { research } from '../api/research';
import type { TeamGameStats } from '../api/research';
import { markets } from '../api/markets';
import type { MarketSide } from '../api/markets';
import type { Game, Team, SeasonType } from '../api/types';
import { numeric, stageLabels } from '../rankings/state';
import { gameLogMarkets, newestFirst } from '../gameLogs/presentation';
import { Loading, SourceLink } from './shared';

const signed = (value: string) => /^[+-]/.test(value) ? value : `+${value}`;

async function teamLog(id: string, season: number, stage: SeasonType, signal: AbortSignal) {
  const first = await research.games(id, season, stage, 0, signal);
  const rows = [...first.data];
  // Existing API pages are oldest-first. Load all pages before sorting them for display.
  while (rows.length < first.meta.total_count) {
    const next = await research.games(id, season, stage, rows.length, signal);
    if (next.meta.total_count !== first.meta.total_count || !next.data.length) throw new Error('Game log changed during loading. Retry.');
    rows.push(...next.data);
  }
  if (rows.length !== first.meta.total_count || new Set(rows.map(row => row.game_id)).size !== rows.length ||
      rows.some(row => row.team.id !== id || row.season !== season || row.season_type !== stage)) throw new Error('Inconsistent game log.');
  return newestFirst(rows);
}

function Outcome({ value, total = false }: { value: MarketSide | undefined; total?: boolean }) {
  if (!value || value.line === null) return <span className="log-unavailable" aria-label="Reference line unavailable">—</span>;
  const result = value.result;
  const symbol = result === 'WIN' ? '✓' : result === 'LOSS' ? '✕' : result === 'PUSH' ? 'P' : '?';
  const label = total ? value.side === 'OVER' ? 'Over' : 'Under' : '';
  return <span className={`log-result log-result-${result.toLowerCase()}`} title={`Unverified source reference · Provisional ${label} ${result}`.trim()}>
    <span>{total ? value.line : signed(value.line)}</span><small aria-label={`Provisional ${label ? label + ' ' : ''}${result}`}>{total && result !== 'PUSH' ? label : ''} {symbol}</small>
  </span>;
}

type LogMarkets = ReturnType<typeof gameLogMarkets>;

function LogSummary({ rows, results, pending }: { rows: TeamGameStats[]; results: LogMarkets[]; pending: boolean }) {
  const graded = (side: MarketSide | undefined) => side !== undefined && side.result !== 'UNDETERMINED';
  const spreads = results.filter(({ spread }) => graded(spread)).length;
  const totals = results.filter(({ total }) => graded(total)).length;
  const count = (wins: number, games: number) => pending && games === 0 ? '…' : `${wins} / ${games}`;
  const yardage = (metric: 'net_passing_yards' | 'rushing_yards') => {
    const values = rows.map(row => row[metric]).filter(value => value !== null);
    return {
      average: values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : null,
      high: values.length ? Math.max(...values) : null,
    };
  };
  const passing = yardage('net_passing_yards'), rushing = yardage('rushing_yards');
  const metrics = [
    ['Spreads covered', count(results.filter(({ spread }) => spread?.result === 'WIN').length, spreads)],
    ['Overs hit', count(results.filter(({ total }) => total?.side === 'OVER' && total.result === 'WIN').length, totals)],
    ['Unders hit', count(results.filter(({ total }) => total?.side === 'UNDER' && total.result === 'WIN').length, totals)],
    ['Average passing yards', numeric(passing.average, 1)],
    ['Average rushing yards', numeric(rushing.average, 1)],
    ['Most passing yards', numeric(passing.high)],
    ['Most rushing yards', numeric(rushing.high)],
  ];

  return <section className="preview-log-summary" aria-label="Game log summary">
    <dl>{metrics.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    <p>{pending ? 'Loading market results…' : 'Provisional market counts use games with results.'}</p>
  </section>;
}

function LogRow({ row, currentId, results, marketsPending, retryMarkets }: {
  row: TeamGameStats; currentId: string; results: LogMarkets; marketsPending: boolean; retryMarkets?: () => void;
}) {
  const navigate = useNavigate();
  const location = useLocation();
  const { spread, total } = results;
  const href = row.game_id === currentId ? `${location.pathname}${location.search}` : `/games/${encodeURIComponent(row.game_id)}`;
  const final = row.status === 'FINAL' && row.score_finality === 'CONFIRMED_FINAL';
  return <tr className={row.game_id === currentId ? 'log-current-game' : undefined} onClick={event => {
    if (!(event.target as HTMLElement).closest('a,button')) navigate(href);
  }}>
    <th scope="row"><Link to={href} aria-label={`View week ${row.week}, ${row.team.code} ${row.side === 'AWAY' ? 'at' : 'vs'} ${row.opponent.code}`}>{row.week}</Link></th>
    <td><Link to={href} className="log-opponent">{row.side === 'AWAY' ? '@' : 'vs'} <TeamLogo team={row.opponent} label="nickname"/></Link></td>
    <td><span className="log-score">{numeric(row.reported_points_scored)}–{numeric(row.reported_points_allowed)}</span><small className="log-finality">{final ? 'Final' : row.reported_points_scored === null || row.reported_points_allowed === null ? 'Score unavailable' : 'Reported'}</small></td>
    <td>{marketsPending ? <span aria-label="Loading reference spread">…</span> : <Outcome value={spread}/>}{retryMarkets && <button className="log-market-retry" onClick={retryMarkets}>Retry W{row.week} markets</button>}</td><td>{marketsPending ? <span aria-label="Loading reference total">…</span> : <Outcome value={total} total/>}</td>
    <td>{numeric(row.net_passing_yards)}</td><td>{numeric(row.rushing_yards)}</td>
  </tr>;
}

function TeamLogCard({ team, game }: { team: Team; game: Game }) {
  const query = useQuery({ queryKey: ['preview-team-games', team.id, game.season, game.season_type],
    queryFn: ({ signal }) => teamLog(team.id, game.season, game.season_type, signal),
    staleTime: 60_000, retry: false, refetchOnWindowFocus: false });
  const rows = query.data ?? [];
  const marketQueries = useQueries({ queries: rows.map(row => ({
    queryKey: ['game-markets', row.game_id],
    queryFn: ({ signal }) => markets(row.game_id, signal),
    staleTime: 60_000, retry: false, refetchOnWindowFocus: false,
  })) });
  const results = rows.map((row, index) => gameLogMarkets(row, marketQueries[index].data));
  return <article className="preview-log-card" aria-label={`${team.name} game log`}>
    {query.isError && <div role="alert" className="log-state"><p>{query.data ? 'Reload failed; showing previous records.' : 'Game logs could not be loaded.'}</p><button className="text-link" onClick={() => void query.refetch()}>Retry <TeamLogo team={team} label="abbreviation"/> game logs</button></div>}
    {query.isPending ? <Loading label={<span>Loading <TeamLogo team={team} label="abbreviation"/> game logs…</span>}/> : query.data && <>
      {!rows.length ? <p className="log-state">No accepted team statistics for this season and stage.</p> : <>
        <LogSummary rows={rows} results={results} pending={marketQueries.some(market => market.isPending)}/>
        <div className="preview-log-scroll" role="region" aria-label={`${team.name} game log table`} tabIndex={0}>
          <table className="preview-log-table"><caption className="sr-only">{team.name} · newest dated games first · NET passing and reported scores; betting results are provisional.</caption><thead><tr>{['WK','OPP','SCORE','SPREAD','TOTAL','PASS','RUSH'].map(label => <th scope="col" key={label}>{label}</th>)}</tr></thead><tbody>{rows.map((row, index) => {
            const market = marketQueries[index];
            return <LogRow key={row.game_id} row={row} currentId={game.id} results={results[index]} marketsPending={market.isPending}
              retryMarkets={market.isError ? () => void market.refetch() : undefined}/>;
          })}</tbody></table>
        </div>
      </>}
      {rows.length > 0 && <footer className="preview-log-footer">{rows.length} {rows.length === 1 ? 'game' : 'games'} · newest first</footer>}
      {rows.length > 0 && <details className="log-sources"><summary>Data &amp; methodology</summary>
        <p>Passing yards are net of sacks. Dated games appear first. Spread and total results are provisional comparisons with source reference lines. Pushes count toward games with results. Yardage averages and highs use recorded values.</p>
        <p>✓ Win · ✕ Loss · P Push · ? Undetermined · — Unavailable</p>
        {[...new Map(rows.map(row => [row.provenance.documented_source_url, row.provenance])).values()].map(source => <p key={source.documented_source_url}>{source.attribution ?? 'nflverse / nflfastR'} · <SourceLink url={source.documented_source_url}>Statistics source</SourceLink> · <SourceLink url={source.license_url}>Data license</SourceLink></p>)}
      </details>}
    </>}
  </article>;
}

export function PreviewTeamLogs({ game }: { game: Game }) {
  const [activeTab, setActiveTab] = useState(0);
  const teams = [game.away_team, game.home_team];
  const tabId = (index: number) => `team-log-tab-${index}`;
  const panelId = (index: number) => `team-log-panel-${index}`;
  function handleTabKey(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let next: number;
    switch (event.key) {
      case 'ArrowLeft':
      case 'ArrowRight':
        next = (index + 1) % teams.length;
        break;
      case 'Home':
        next = 0;
        break;
      case 'End':
        next = teams.length - 1;
        break;
      default:
        return;
    }
    event.preventDefault();
    setActiveTab(next);
    document.getElementById(tabId(next))?.focus();
  }

  return <section id="team-game-logs" tabIndex={-1} className="preview-team-logs" aria-labelledby="team-logs-title">
    <div className="section-heading"><div><h2 id="team-logs-title">Team Game Logs</h2>
      <p className="subtitle">{game.season} · {stageLabels[game.season_type]}</p></div></div>
    <div className="preview-log-tabs" role="tablist" aria-label="Team game logs">
      {teams.map((team, index) => <button key={team.id} id={tabId(index)} type="button" role="tab"
        aria-selected={index === activeTab} aria-controls={panelId(index)} tabIndex={index === activeTab ? 0 : -1}
        onClick={() => setActiveTab(index)} onKeyDown={event => handleTabKey(event, index)}>
        <TeamLogo team={team}/>
      </button>)}
    </div>
    {teams.map((team, index) => <div key={team.id} id={panelId(index)} role="tabpanel"
      aria-labelledby={tabId(index)} hidden={index !== activeTab} tabIndex={0}>
      {index === activeTab && <TeamLogCard team={team} game={game}/>}
    </div>)}
  </section>;
}
