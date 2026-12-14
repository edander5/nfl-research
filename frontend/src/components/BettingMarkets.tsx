import { useQuery } from '@tanstack/react-query';
import type { MarketSide } from '../api/markets';
import { markets } from '../api/markets';
import { SourceLink } from './shared';
import { TeamLogo } from './TeamLogo';

function marketValue(row: MarketSide | undefined) {
  const value = row?.market === 'MONEYLINE' ? row.price : row?.line;
  if (value == null) return '—';
  return row?.market !== 'TOTAL' && !/^[+-]/.test(value) ? `+${value}` : value;
}

const resultReasons: Record<string, string> = {
  moneyline_tie_rules_unknown: 'Tie rules unknown',
  scores_unavailable: 'Scores unavailable',
  market_value_unavailable: 'Market value unavailable',
};

export function BettingMarkets({ gameId }: { gameId: string }) {
  const query = useQuery({ queryKey: ['game-markets', gameId], queryFn: ({ signal }) => markets(gameId, signal),
    staleTime: 60_000, retry: false, refetchOnWindowFocus: false });
  const data = query.data?.data;
  return <section id="betting-markets" tabIndex={-1} className="betting-markets" aria-labelledby="markets-title">
    <h2 id="markets-title">Game Betting Markets</h2>
    {query.isError && <div role="alert" className="market-state">
      <p>{data ? 'Refresh failed. Previously loaded references are shown.' : 'Market references could not be loaded.'}</p>
      <button className="text-link" onClick={() => void query.refetch()}>Retry market references</button>
    </div>}
    {query.isPending && <p role="status" className="market-state">Loading market references…</p>}
    {data && !data.references.length && <p className="market-state">Market data unavailable</p>}
    {data?.references.map(reference => {
      const teamFor = (side: 'AWAY' | 'HOME') => side === 'AWAY' ? data.game.away_team : data.game.home_team;
      const sideFor = (market: MarketSide['market'], side: MarketSide['side']) =>
        reference.sides.find(row => row.market === market && row.side === side);
      return <div key={reference.snapshot_id} className="market-reference">
        <div className="sportsbook-scroll" role="region" aria-label="Team market references" tabIndex={0}>
          <table className="sportsbook-table"><caption>Reference lines</caption>
            <thead><tr><th scope="col">Team</th><th scope="col">Spread</th><th scope="col">Moneyline</th><th scope="col">Game total</th></tr></thead>
            <tbody>{(['AWAY', 'HOME'] as const).map((side, index) => <tr key={side}>
              <th scope="row"><TeamLogo team={teamFor(side)} label="abbreviation"/></th>
              <td>{marketValue(sideFor('SPREAD', side))}</td>
              <td>{marketValue(sideFor('MONEYLINE', side))}</td>
              <td>{index === 0 ? 'Over' : 'Under'} {marketValue(sideFor('TOTAL', index === 0 ? 'OVER' : 'UNDER'))}</td>
            </tr>)}</tbody>
          </table>
        </div>
        <details className="market-grading">
          <summary>Results &amp; sources</summary>
          <p>Provisional results compare source-reported scores with nflverse reference lines.</p>
          <div className="sportsbook-scroll" role="region" aria-label="Provisional market results" tabIndex={0}>
            <table className="sportsbook-table"><caption className="sr-only">Provisional market results</caption>
              <thead><tr><th scope="col">Market / side</th><th scope="col">Reference</th><th scope="col">Result</th></tr></thead>
              <tbody>{reference.sides.map(row => <tr key={`${row.market}-${row.side}`}>
                <th scope="row">{row.market === 'MONEYLINE' ? 'Moneyline' : row.market === 'SPREAD' ? 'Spread' : 'Game total'} · {row.side === 'AWAY' || row.side === 'HOME' ? teamFor(row.side).code : row.side === 'OVER' ? 'Over' : 'Under'}</th>
                <td>{marketValue(row)}</td>
                <td>{row.result === 'UNDETERMINED' ? <>Undetermined {resultReasons[row.reason] && <small>{resultReasons[row.reason]}</small>}</> : `Provisional ${row.result.toLowerCase()}`}</td>
              </tr>)}</tbody>
            </table>
          </div>
          <div className="source-links">
            <SourceLink url={reference.source_url}>Source</SourceLink>
            <SourceLink url={reference.license_url}>Data license</SourceLink>
          </div>
          {reference.attribution && <p>{reference.attribution}</p>}
        </details>
      </div>;
    })}
    {data && <button className="text-link market-reload" disabled={query.isFetching} onClick={() => void query.refetch()}>
      {query.isFetching ? 'Refreshing…' : 'Reload market references'}
    </button>}
  </section>;
}
