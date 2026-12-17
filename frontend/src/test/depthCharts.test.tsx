import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { expect, it, vi } from 'vitest';
import type { AvailabilityResponse, TeamAvailability } from '../api/availability';
import { DepthCharts } from '../components/DepthCharts';
import { game } from './fixtures';

it('shows one team, prioritizes skill positions, fills unranked starters, and displays reported badges', async () => {
  const matchup = game();
  const unknown = { designation: 'Unknown' as const, practice_status: null, roster_status: 'ACT', injuries: [] };
  const offenseSlot = (position: string, position_name: string, slot: number, players: TeamAvailability['slots'][number]['players']) =>
    ({ unit: 'offense' as const, formation: '3WR 1TE', position, position_name, slot, players });
  const receiver = (rank: number, name: string) =>
    ({ ...unknown, rank, name, unavailable: false, potential_replacement: false });
  const team: TeamAvailability = {
    team_id: matchup.away_team.id,
    starter_summary: { unavailable: 1, doubtful: 0, questionable: 0, unknown: 2 },
    has_injury_report: true,
    has_weekly_roster: true,
    other_injuries: [],
    slots: [
      offenseSlot('LT', 'Left Tackle', 1, [receiver(1, 'Synthetic Tackle')]),
      offenseSlot('WR', 'Wide Receiver', 8, [receiver(6, 'Receiver Reserve'), receiver(3, 'Receiver Three')]),
      offenseSlot('WR', 'Wide Receiver', 2, [{ ...receiver(2, 'Receiver Two'), designation: 'Questionable' }]),
      offenseSlot('WR', 'Wide Receiver', 1, [receiver(1, 'Receiver One')]),
      offenseSlot('RB', 'Running Back', 1, [receiver(1, 'Synthetic Runner')]),
      { unit: 'offense', formation: '3WR 1TE', position: 'QB', position_name: 'Quarterback', slot: 1, players: [
        { name: 'Synthetic Starter', rank: 1, designation: 'Out', practice_status: 'Did Not Participate In Practice',
          injuries: ['Knee'], roster_status: 'ACT', unavailable: true, potential_replacement: false },
        { ...unknown, name: 'Synthetic Sixth', rank: 6, unavailable: false, potential_replacement: false },
        { ...unknown, name: 'Synthetic Backup', rank: 3, practice_status: 'Full Participation in Practice', unavailable: false, potential_replacement: true },
        { ...unknown, name: 'Synthetic Fourth', rank: 4, unavailable: false, potential_replacement: false },
      ] },
      { unit: 'defense', formation: 'Base 4-3 D', position: 'DE', position_name: 'Defensive End', slot: 1, players: [
        { ...unknown, name: 'Synthetic End', rank: 1, designation: 'Out', roster_status: 'RES', injured_reserve: true, unavailable: false, potential_replacement: false },
      ] },
      { unit: 'special_teams', formation: 'Special Teams', position: 'K', position_name: 'Kicker', slot: 1, players: [
        { ...unknown, name: 'Synthetic Kicker', rank: 1, designation: 'Doubtful', unavailable: false, potential_replacement: false },
      ] },
    ],
  };
  const response: AvailabilityResponse = {
    state: 'available', updated_at: '2026-12-17T17:15:00Z', depth_observed_at: '2026-12-17T17:01:00Z',
    teams: [team, { ...team, team_id: matchup.home_team.id,
      slots: team.slots.map(slot => ({ ...slot, players: slot.players.slice(0, 1) })) }], sources: [{ label: 'Depth charts', attribution: 'ESPN via nflverse',
      updated_at: '2026-12-17T17:01:00Z', url: 'https://github.com/nflverse/nflverse-data/releases/tag/depth_charts',
      license_url: null }],
  };
  const fetcher = vi.fn(() => Promise.resolve(new Response(JSON.stringify(response), {
    headers: { 'Content-Type': 'application/json' },
  })));
  vi.stubGlobal('fetch', fetcher);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><MemoryRouter><DepthCharts game={matchup} /></MemoryRouter></QueryClientProvider>);

  const offense = await screen.findByRole('table', { name: 'Synthetic Away Offense' });
  expect(fetcher).toHaveBeenCalledWith(`/api/games/${matchup.id}/availability`, expect.anything());
  const columns = (table: HTMLElement) => within(table).getAllByRole('columnheader').map(header => header.textContent);
  expect(columns(offense)).toEqual(['Position', 'Starter', '2nd', '3rd', 'Depth']);
  const tabs = within(screen.getByRole('tablist', { name: 'Depth chart teams' }));
  const awayTab = tabs.getByRole('tab', { name: 'Synthetic Away' });
  const homeTab = tabs.getByRole('tab', { name: 'Synthetic Home' });
  expect(awayTab).toHaveAttribute('aria-selected', 'true');
  expect(screen.getAllByRole('tabpanel')).toHaveLength(1);
  expect(screen.queryByRole('table', { name: 'Synthetic Home Offense' })).not.toBeInTheDocument();
  expect(screen.getAllByRole('table').map(table => table.getAttribute('aria-label'))).toEqual([
    'Synthetic Away Offense', 'Synthetic Away Defense', 'Synthetic Away Special Teams',
  ]);
  expect(columns(screen.getByRole('table', { name: 'Synthetic Away Defense' }))).toEqual(['Position', 'Starter', '2nd', '3rd']);
  const rows = within(offense).getAllByRole('row').slice(2);
  expect(rows.map(row => within(row).getByRole('rowheader').textContent)).toEqual([
    'Quarterback', 'Running Back', 'Wide ReceiverSlot 1', 'Wide ReceiverSlot 2', 'Wide ReceiverSlot 8', 'Left Tackle',
  ]);
  const [wrOne, wrTwo, wrThree] = rows.slice(2, 5).map(row => within(row).getAllByRole('cell'));
  expect(wrOne[0]).toHaveTextContent('Receiver One');
  expect(wrTwo[0]).toHaveTextContent('Receiver Two');
  expect(within(wrTwo[0]).getByLabelText('Receiver Two · Questionable · Report details')).toHaveTextContent('Q');
  expect(wrTwo[0]).toHaveTextContent('Projected starter · Source rank 2');
  expect(wrThree[0]).toHaveTextContent('Receiver Three');
  expect(wrThree[0]).toHaveTextContent('Projected starter · Source rank 3');
  expect(wrThree[1]).toHaveTextContent('Receiver Reserve');
  const [starter, second, third, depth] = within(rows[0]).getAllByRole('cell');
  expect(within(starter).getByRole('link', { name: 'Synthetic Starter' })).toHaveAttribute('href', '/players?name=Synthetic+Starter');
  expect(starter.querySelector('details')).not.toHaveAttribute('open');
  expect(within(starter).getByLabelText('Synthetic Starter · Out · Report details')).toHaveTextContent('O');
  expect(within(starter).getByText('Practice Did Not Participate In Practice')).toBeInTheDocument();
  expect(within(starter).getByText('Knee')).toBeInTheDocument();
  expect(second).toHaveTextContent('No player reported at rank 2');
  expect(within(third).getByLabelText('Synthetic Backup · Report details')).toHaveTextContent('Details');
  expect(within(third).getByText('Practice Full Participation in Practice')).toBeInTheDocument();
  expect(third.querySelector('.depth-status')).toBeNull();
  expect(screen.getByLabelText('Synthetic End · Injured reserve · Report details')).toHaveTextContent('IR');
  expect(screen.getByLabelText('Synthetic Kicker · Doubtful · Report details')).toHaveTextContent('D');
  expect(third).toHaveTextContent('Potential replacement');
  expect(depth).toHaveTextContent(/Synthetic Fourth.*No player reported at rank 5.*Synthetic Sixth/);
  expect(within(screen.getByRole('table', { name: 'Synthetic Away Defense' })).getByRole('link', { name: 'Synthetic End' }))
    .toHaveAttribute('href', '/players?name=Synthetic+End');
  expect(within(screen.getByRole('table', { name: 'Synthetic Away Special Teams' })).getByRole('link', { name: 'Synthetic Kicker' }))
    .toHaveAttribute('href', '/players?name=Synthetic+Kicker');
  expect(screen.getByRole('list', { name: 'Injury status legend' })).not.toHaveTextContent(/Unknown|\?/);
  awayTab.focus();
  fireEvent.keyDown(awayTab, { key: 'ArrowRight' });
  expect(homeTab).toHaveFocus();
  expect(homeTab).toHaveAttribute('aria-selected', 'true');
  expect(screen.queryByRole('table', { name: 'Synthetic Away Offense' })).not.toBeInTheDocument();
  expect(columns(screen.getByRole('table', { name: 'Synthetic Home Offense' }))).toEqual([
    'Position', 'Starter', '2nd', '3rd', 'Depth',
  ]);
  fireEvent.keyDown(homeTab, { key: 'Home' });
  expect(awayTab).toHaveFocus();
  expect(screen.getByRole('tabpanel', { name: 'Synthetic Away' })).toBeVisible();
  fireEvent.click(homeTab);
  expect(screen.getByRole('tabpanel', { name: 'Synthetic Home' })).toBeVisible();
  expect(fetcher).toHaveBeenCalledTimes(1);
  expect(screen.getByText(/Last updated/)).toHaveTextContent('12:15 PM EST');
  expect(screen.getByText('Sources and update times').closest('details')).not.toHaveAttribute('open');
  fireEvent.click(screen.getByText('Sources and update times'));
  expect(screen.getByRole('link', { name: /Depth charts/ })).toHaveAttribute('href', response.sources[0].url);
});
