import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router';
import { gameAvailability } from '../api/availability';
import type { DepthPlayer, DepthSlot, DepthUnit, PlayerAvailability, TeamAvailability } from '../api/availability';
import { kickoff } from '../api/client';
import type { Game, Team } from '../api/types';
import { Failure, Loading, SourceLink } from './shared';
import { TeamLogo } from './TeamLogo';

const units: [DepthUnit, string][] = [
  ['offense', 'Offense'],
  ['defense', 'Defense'],
  ['special_teams', 'Special Teams'],
];
const statuses = { Out: 'O', Doubtful: 'D', Questionable: 'Q', Unknown: '?' };
const emptyMessages = {
  no_snapshot: 'Depth charts and injury reports have not been imported for this season.',
  past_game: 'Depth charts and injury reports are available for upcoming games.',
  unknown_kickoff: 'A scheduled kickoff is needed to show matchup availability.',
};
const rosterLabels: Record<string, string> = {
  RES: 'Reserve list', PUP: 'Physically unable to perform', RSN: 'Non-football injury reserve',
  SUS: 'Suspended', EXE: 'Exempt list', CUT: 'Released', RET: 'Retired',
  DEV: 'Practice squad', INA: 'Roster inactive', ACT: 'On active roster',
};

function SourceTime({ value }: { value: string | null }) {
  return value ? <time dateTime={value}>{kickoff(value)}</time> : <>Time unavailable</>;
}

function PlayerEntry({ player }: { player: PlayerAvailability | DepthPlayer }) {
  const designation = player.designation ?? 'Unknown';
  const unavailable = 'unavailable' in player && player.unavailable && designation !== 'Out';
  const replacement = 'potential_replacement' in player && player.potential_replacement;
  return <div className="depth-player">
    {player.name && <Link className="text-link" to={'/players?' + new URLSearchParams({ name: player.name })}>{player.name}</Link>}
    <details className="depth-player-details">
      <summary className={'depth-status depth-status-' + designation.toLowerCase()}
        aria-label={`${player.name} · Game designation ${designation} · Report details`}>{statuses[designation]}</summary>
      <div className="depth-report">
        <div>Game designation {designation}</div>
        <div>Practice {player.practice_status ?? 'not reported'}</div>
        {player.injuries.length > 0 && <div>{player.injuries.join(' · ')}</div>}
        {player.roster_status && <div>Roster designation {rosterLabels[player.roster_status] ?? player.roster_status}</div>}
        {unavailable && <div>Unavailable on weekly roster</div>}
      </div>
    </details>
    {replacement && <span className="depth-replacement"><span aria-hidden="true">↳</span><span className="sr-only">Potential replacement</span></span>}
  </div>;
}

function RankGap({ from, to = from }: { from: number; to?: number }) {
  return <span className="depth-gap" title={`No player reported at rank ${from === to ? from : `${from}–${to}`}`}>
    <span aria-hidden="true">—</span>
    <span className="sr-only">No player reported at rank {from === to ? from : `${from}–${to}`}</span>
  </span>;
}

function PositionRow({ slot, repeated, hasDepth }: { slot: DepthSlot; repeated: boolean; hasDepth: boolean }) {
  const players = [...slot.players].sort((a, b) => a.rank - b.rank);
  const deep = players.filter(player => player.rank >= 4);
  return <tr>
    <th scope="row">{slot.position_name || slot.position}{repeated && <small>Slot {slot.slot}</small>}</th>
    {[1, 2, 3].map(rank => {
      const player = players.find(entry => entry.rank === rank);
      return <td key={rank}>{player ? <PlayerEntry player={player} /> : <RankGap from={rank} />}</td>;
    })}
    {hasDepth && <td>{deep.length ? <ul className="depth-extra">
      {deep.map((player, index) => {
        const nextRank = (deep[index - 1]?.rank ?? 3) + 1;
        return <li key={player.rank}>
          {nextRank < player.rank && <RankGap from={nextRank} to={player.rank - 1} />}
          <PlayerEntry player={player} />
        </li>;
      })}
    </ul> : <RankGap from={4} />}</td>}
  </tr>;
}

function UnitChart({ label, team, slots, hasDepth }: { label: string; team: Team; slots: DepthSlot[]; hasDepth: boolean }) {
  const formations = new Map<string, DepthSlot[]>();
  for (const slot of slots) {
    const group = formations.get(slot.formation) ?? [];
    group.push(slot);
    formations.set(slot.formation, group);
  }
  const tableLabel = `${team.name} ${label}`;
  return <div className="depth-unit">
    <h4>{label}</h4>
    {slots.length === 0 ? <p className="coverage-note">No positions reported for this unit.</p> :
      <div className="depth-table-wrap" role="region" aria-label={tableLabel + ' depth chart'} tabIndex={0}>
        <table className="depth-table" aria-label={tableLabel}>
          <thead><tr>
            {['Position', 'Starter', '2nd', '3rd', ...(hasDepth ? ['Depth'] : [])].map(column =>
              <th key={column} scope="col">{column}</th>)}
          </tr></thead>
          {[...formations].map(([formation, group]) => <tbody key={formation}>
            <tr className="depth-formation"><th scope="rowgroup" colSpan={hasDepth ? 5 : 4}>{formation}</th></tr>
            {group.map(slot => <PositionRow key={`${slot.position}-${slot.slot}`} slot={slot} hasDepth={hasDepth}
              repeated={group.some(other => other !== slot && other.position === slot.position)} />)}
          </tbody>)}
        </table>
      </div>}
  </div>;
}

function TeamChart({ team, chart, extraUnits }: { team: Team; chart?: TeamAvailability; extraUnits: Set<DepthUnit> }) {
  return <article className="depth-team">
    <header>
      <h3><TeamLogo team={team} /></h3>
      {!chart ? <p className="coverage-note">No availability data for this team.</p> : <>
        {!chart.has_injury_report && <p className="coverage-note">No injury report rows for this matchup week.</p>}
        {!chart.has_weekly_roster && <p className="coverage-note">No roster for this matchup week.</p>}
      </>}
    </header>
    {units.map(([unit, label]) => <UnitChart key={unit} label={label} team={team} hasDepth={extraUnits.has(unit)}
      slots={chart?.slots.filter(slot => slot.unit === unit) ?? []} />)}
    {!!chart?.other_injuries.length && <details className="policy">
      <summary>Other players on the injury report ({chart.other_injuries.length})</summary>
      <ul>{chart.other_injuries.map((player, index) => <li key={`${player.name}-${index}`}><PlayerEntry player={player} /></li>)}</ul>
    </details>}
  </article>;
}

export function DepthCharts({ game }: { game: Game }) {
  const query = useQuery({
    queryKey: ['game-availability', game.id],
    queryFn: ({ signal }) => gameAvailability(game.id, signal),
  });
  const data = query.data;
  const extraUnits = new Set(data?.state === 'available' ? data.teams.flatMap(team => team.slots
    .filter(slot => slot.players.some(player => player.rank >= 4)).map(slot => slot.unit)) : []);
  return <section className="depth-charts" id="depth-charts-injuries" tabIndex={-1} aria-labelledby="depth-charts-title">
    <div className="section-heading"><h2 id="depth-charts-title">Depth Charts &amp; Injuries</h2></div>
    {query.isPending && <Loading label="Loading depth charts and injuries…" />}
    {query.isError && <Failure stale={data !== undefined} retry={() => void query.refetch()} />}
    {data && (data.state !== 'available' ? <p className="coverage-note">{emptyMessages[data.state]}</p> : <>
      <p className="coverage-note">Last updated <SourceTime value={data.updated_at} /> · Depth chart observed <SourceTime value={data.depth_observed_at} /></p>
      <ul className="depth-legend" aria-label="Injury status legend">
        {Object.entries(statuses).map(([label, code]) => <li key={label}>
          <span className={'depth-status depth-status-' + label.toLowerCase()} aria-hidden="true">{code}</span> {label}
        </li>)}
        <li><span className="depth-replacement" aria-hidden="true">↳</span> Potential replacement</li>
      </ul>
      <div className="depth-teams">
        {[game.away_team, game.home_team].map(team => <TeamChart key={team.id} team={team} extraUnits={extraUnits}
          chart={data.teams.find(chart => chart.team_id === team.id)} />)}
      </div>
      <details className="policy"><summary>Sources and update times</summary>
        <ul>{data.sources.map(source => <li key={source.label}>
          <SourceLink url={source.url}>{source.label}</SourceLink> · {source.attribution} · <SourceTime value={source.updated_at} />
          {source.license_url && <> · <SourceLink url={source.license_url}>Data license</SourceLink></>}
        </li>)}</ul>
      </details>
    </>)}
  </section>;
}
