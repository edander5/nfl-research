import { useId, useState } from 'react';
import type { KeyboardEvent } from 'react';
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
const statuses = { Out: 'O', Doubtful: 'D', Questionable: 'Q', 'Injured reserve': 'IR' };
const positionOrder: Record<string, number> = { QB: 0, RB: 1, WR: 2 };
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

function PlayerEntry({ player, projectedRank }: { player: PlayerAvailability | DepthPlayer; projectedRank?: number }) {
  const designation = player.designation === 'Unknown' ? undefined : player.designation;
  const status = player.injured_reserve ? 'Injured reserve' : designation;
  const code = status && statuses[status];
  const unavailable = 'unavailable' in player && player.unavailable && designation !== 'Out';
  const replacement = 'potential_replacement' in player && player.potential_replacement;
  const roster = player.injured_reserve ? 'Injured reserve' :
    player.roster_status && player.roster_status !== 'ACT' ? rosterLabels[player.roster_status] ?? player.roster_status : null;
  const hasDetails = status || player.practice_status || player.injuries.length > 0 || roster || unavailable || projectedRank;
  return <div className="depth-player">
    {player.name && <Link className="text-link" to={'/players?' + new URLSearchParams({ name: player.name })}>{player.name}</Link>}
    {hasDetails && <details className="depth-player-details">
      <summary className={code ? 'depth-status depth-status-' + code.toLowerCase() : 'depth-details-label'}
        aria-label={`${player.name}${status ? ' · ' + status : ''} · Report details`}>{code || 'Details'}</summary>
      <div className="depth-report">
        {projectedRank && <div>Projected starter · Source rank {projectedRank}</div>}
        {designation && <div>Game designation {designation}</div>}
        {player.practice_status && <div>Practice {player.practice_status}</div>}
        {player.injuries.length > 0 && <div>{player.injuries.join(' · ')}</div>}
        {roster && <div>Roster designation {roster}</div>}
        {unavailable && !player.injured_reserve && <div>Unavailable on weekly roster</div>}
      </div>
    </details>}
    {replacement && <span className="depth-replacement"><span aria-hidden="true">↳</span><span className="sr-only">Potential replacement</span></span>}
  </div>;
}

function RankGap({ from, to = from }: { from?: number; to?: number }) {
  const label = from === undefined ? 'No additional player reported' :
    `No player reported at rank ${from === to ? from : `${from}–${to}`}`;
  return <span className="depth-gap" title={label}>
    <span aria-hidden="true">—</span>
    <span className="sr-only">{label}</span>
  </span>;
}

function PositionRow({ slot, repeated, hasDepth }: { slot: DepthSlot; repeated: boolean; hasDepth: boolean }) {
  const ordered = [...slot.players].sort((a, b) => a.rank - b.rank);
  const compact = ordered[0]?.rank > 1;
  const players = ordered.map((player, index) => ({ player, rank: compact ? index + 1 : player.rank }));
  const deep = players.filter(entry => entry.rank >= 4);
  return <tr>
    <th scope="row">{slot.position_name || slot.position}{repeated && <small>Slot {slot.slot}</small>}</th>
    {[1, 2, 3].map(rank => {
      const entry = players.find(entry => entry.rank === rank);
      return <td key={rank}>{entry ? <PlayerEntry player={entry.player}
        projectedRank={compact && rank === 1 ? entry.player.rank : undefined} /> : <RankGap from={compact ? undefined : rank} />}</td>;
    })}
    {hasDepth && <td>{deep.length ? <ul className="depth-extra">
      {deep.map(({ player, rank }, index) => {
        const nextRank = (deep[index - 1]?.rank ?? 3) + 1;
        return <li key={player.rank}>
          {nextRank < rank && <RankGap from={nextRank} to={rank - 1} />}
          <PlayerEntry player={player} />
        </li>;
      })}
    </ul> : <RankGap from={compact ? undefined : 4} />}</td>}
  </tr>;
}

function UnitChart({ unit, label, team, slots, hasDepth }: { unit: DepthUnit; label: string; team: Team; slots: DepthSlot[]; hasDepth: boolean }) {
  const formations = new Map<string, DepthSlot[]>();
  for (const slot of slots) {
    const group = formations.get(slot.formation) ?? [];
    group.push(slot);
    formations.set(slot.formation, group);
  }
  if (unit === 'offense') {
    for (const group of formations.values()) {
      group.sort((a, b) => (positionOrder[a.position] ?? 3) - (positionOrder[b.position] ?? 3)
        || (a.position === 'WR' && b.position === 'WR' ? a.slot - b.slot : 0));
    }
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
      {!chart ? <p className="coverage-note">No availability data for this team.</p> : <>
        {!chart.has_injury_report && <p className="coverage-note">No injury report rows for this matchup week.</p>}
        {!chart.has_weekly_roster && <p className="coverage-note">No roster for this matchup week.</p>}
      </>}
    </header>
    {units.map(([unit, label]) => <UnitChart key={unit} unit={unit} label={label} team={team} hasDepth={extraUnits.has(unit)}
      slots={chart?.slots.filter(slot => slot.unit === unit) ?? []} />)}
    {!!chart?.other_injuries.length && <details className="policy">
      <summary>Other players on the injury report ({chart.other_injuries.length})</summary>
      <ul>{chart.other_injuries.map((player, index) => <li key={`${player.name}-${index}`}><PlayerEntry player={player} /></li>)}</ul>
    </details>}
  </article>;
}

function TeamTabs({ game, charts }: { game: Game; charts: TeamAvailability[] }) {
  const [active, setActive] = useState(0);
  const id = useId();
  const teams = [game.away_team, game.home_team];
  const tabId = (index: number) => `${id}-tab-${index}`;
  const panelId = (index: number) => `${id}-panel-${index}`;
  const extraUnits = new Set(charts.flatMap(team => team.slots.filter(({ players }) =>
    players.length > 3 || (players.some(player => player.rank === 1) && players.some(player => player.rank >= 4)))
    .map(slot => slot.unit)));
  function handleTabKey(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let next: number;
    switch (event.key) {
      case 'ArrowLeft':
      case 'ArrowRight':
        next = 1 - index;
        break;
      case 'Home':
        next = 0;
        break;
      case 'End':
        next = 1;
        break;
      default:
        return;
    }
    event.preventDefault();
    setActive(next);
    document.getElementById(tabId(next))?.focus();
  }
  return <>
    <div className="preview-log-tabs" role="tablist" aria-label="Depth chart teams">
      {teams.map((team, index) => <button key={team.id} id={tabId(index)} type="button" role="tab"
        aria-selected={index === active} aria-controls={panelId(index)} tabIndex={index === active ? 0 : -1}
        onClick={() => setActive(index)} onKeyDown={event => handleTabKey(event, index)}>
        <TeamLogo team={team} />
      </button>)}
    </div>
    {teams.map((team, index) => <div key={team.id} id={panelId(index)} role="tabpanel"
      aria-labelledby={tabId(index)} hidden={index !== active} tabIndex={0}>
      {index === active && <TeamChart team={team} extraUnits={extraUnits} chart={charts.find(chart => chart.team_id === team.id)} />}
    </div>)}
  </>;
}

export function DepthCharts({ game }: { game: Game }) {
  const query = useQuery({
    queryKey: ['game-availability', game.id],
    queryFn: ({ signal }) => gameAvailability(game.id, signal),
  });
  const data = query.data;
  return <section className="depth-charts" id="depth-charts-injuries" tabIndex={-1} aria-labelledby="depth-charts-title">
    <div className="section-heading"><h2 id="depth-charts-title">Depth Charts &amp; Injuries</h2></div>
    {query.isPending && <Loading label="Loading depth charts and injuries…" />}
    {query.isError && <Failure stale={data !== undefined} retry={() => void query.refetch()} />}
    {data && (data.state !== 'available' ? <p className="coverage-note">{emptyMessages[data.state]}</p> : <>
      <p className="coverage-note">Last updated <SourceTime value={data.updated_at} /> · Depth chart observed <SourceTime value={data.depth_observed_at} /></p>
      <ul className="depth-legend" aria-label="Injury status legend">
        {Object.entries(statuses).map(([label, code]) => <li key={label}>
          <span className={'depth-status depth-status-' + code.toLowerCase()} aria-hidden="true">{code}</span> {label}
        </li>)}
        <li><span className="depth-replacement" aria-hidden="true">↳</span> Potential replacement</li>
      </ul>
      <TeamTabs key={game.id} game={game} charts={data.teams} />
      <details className="policy"><summary>Sources and update times</summary>
        <ul>{data.sources.map(source => <li key={source.label}>
          <SourceLink url={source.url}>{source.label}</SourceLink> · {source.attribution} · <SourceTime value={source.updated_at} />
          {source.license_url && <> · <SourceLink url={source.license_url}>Data license</SourceLink></>}
        </li>)}</ul>
      </details>
    </>)}
  </section>;
}
