import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { expect, it, vi } from 'vitest';
import type { AvailabilityResponse, TeamAvailability } from '../api/availability';
import { DepthCharts } from '../components/DepthCharts';
import { game } from './fixtures';

it('shows projected starters, injury details, unknown backups, and all three units', async () => {
  const matchup = game();
  const unknown = { designation: 'Unknown' as const, practice_status: null, roster_status: 'ACT', injuries: [] };
  const team: TeamAvailability = {
    team_id: matchup.away_team.id,
    starter_summary: { unavailable: 1, doubtful: 0, questionable: 0, unknown: 2 },
    has_injury_report: true,
    has_weekly_roster: true,
    other_injuries: [],
    slots: [
      { unit: 'offense', formation: '3WR 1TE', position: 'QB', position_name: 'Quarterback', slot: 1, players: [
        { name: 'Synthetic Starter', rank: 1, designation: 'Out', practice_status: 'Did Not Participate In Practice',
          injuries: ['Knee'], roster_status: 'ACT', unavailable: true, potential_replacement: false },
        { ...unknown, name: 'Synthetic Sixth', rank: 6, unavailable: false, potential_replacement: false },
        { ...unknown, name: 'Synthetic Backup', rank: 3, unavailable: false, potential_replacement: true },
        { ...unknown, name: 'Synthetic Fourth', rank: 4, unavailable: false, potential_replacement: false },
      ] },
      { unit: 'defense', formation: 'Base 4-3 D', position: 'DE', position_name: 'Defensive End', slot: 1, players: [
        { ...unknown, name: 'Synthetic End', rank: 1, unavailable: false, potential_replacement: false },
      ] },
      { unit: 'special_teams', formation: 'Special Teams', position: 'K', position_name: 'Kicker', slot: 1, players: [
        { ...unknown, name: 'Synthetic Kicker', rank: 1, unavailable: false, potential_replacement: false },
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
  expect(columns(screen.getByRole('table', { name: 'Synthetic Home Offense' }))).toEqual(columns(offense));
  expect(screen.getAllByRole('table').map(table => table.getAttribute('aria-label'))).toEqual([
    'Synthetic Away Offense', 'Synthetic Away Defense', 'Synthetic Away Special Teams',
    'Synthetic Home Offense', 'Synthetic Home Defense', 'Synthetic Home Special Teams',
  ]);
  expect(columns(screen.getByRole('table', { name: 'Synthetic Away Defense' }))).toEqual(['Position', 'Starter', '2nd', '3rd']);
  const [starter, second, third, depth] = within(offense).getAllByRole('cell');
  expect(within(starter).getByRole('link', { name: 'Synthetic Starter' })).toHaveAttribute('href', '/players?name=Synthetic+Starter');
  expect(starter.querySelector('details')).not.toHaveAttribute('open');
  expect(within(starter).getByLabelText('Synthetic Starter · Game designation Out · Report details')).toHaveTextContent('O');
  expect(within(starter).getByText('Practice Did Not Participate In Practice')).toBeInTheDocument();
  expect(within(starter).getByText('Knee')).toBeInTheDocument();
  expect(second).toHaveTextContent('No player reported at rank 2');
  expect(within(third).getByLabelText('Synthetic Backup · Game designation Unknown · Report details')).toHaveTextContent('?');
  expect(third).toHaveTextContent('Potential replacement');
  expect(depth).toHaveTextContent(/Synthetic Fourth.*No player reported at rank 5.*Synthetic Sixth/);
  expect(within(screen.getByRole('table', { name: 'Synthetic Away Defense' })).getByRole('link', { name: 'Synthetic End' }))
    .toHaveAttribute('href', '/players?name=Synthetic+End');
  expect(within(screen.getByRole('table', { name: 'Synthetic Away Special Teams' })).getByRole('link', { name: 'Synthetic Kicker' }))
    .toHaveAttribute('href', '/players?name=Synthetic+Kicker');
  expect(screen.getAllByRole('list', { name: 'Injury status legend' })).toHaveLength(1);
  expect(screen.getByText(/Last updated/)).toHaveTextContent('12:15 PM EST');
  expect(screen.getByText('Sources and update times').closest('details')).not.toHaveAttribute('open');
  fireEvent.click(screen.getByText('Sources and update times'));
  expect(screen.getByRole('link', { name: /Depth charts/ })).toHaveAttribute('href', response.sources[0].url);
});
