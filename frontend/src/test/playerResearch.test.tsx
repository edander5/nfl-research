import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { describe, expect, it, vi } from 'vitest';
import { App } from '../App';
import type { PlayerGame, PlayerGameLog, PlayerSearchHit } from '../api/playerGames';
import { demoPlayerGames, demoPlayers } from '../playerResearch/demo';

const liveId = 'af135107-d1a2-45df-8a7c-aeaae838f72f';
const liveGame: PlayerGame = {
  ...demoPlayerGames(demoPlayers[0].id, 2026, 'REG').data[0],
  provider: 'fixture',
  passing_yards: 12,
  team: { id: 'team-1', code: 'T1', name: 'API Fixture Team' },
  opponent: { id: 'team-2', code: 'T2', name: 'API Fixture Opponent' },
};

function mount(path = '/players') {
  const client = new QueryClient({ defaultOptions: { queries: { gcTime: 0 } } });
  render(<QueryClientProvider client={client}><MemoryRouter initialEntries={[path]}><App /></MemoryRouter></QueryClientProvider>);
}

function choose(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

function demo() {
  choose('Data source', 'demo');
}

function logRows() {
  return within(screen.getByRole('table')).getAllByRole('row').slice(1);
}

function expectSample(count: number) {
  expect(screen.getByText(new RegExp(`· ${count} games? included$`))).toBeVisible();
  expect(logRows()).toHaveLength(count);
  expect(within(screen.getByRole('region', { name: 'Player history chart' })).getAllByRole('img')).toHaveLength(count);
}

function setLine(value: string) {
  fireEvent.change(screen.getByRole('spinbutton'), { target: { value } });
  fireEvent.click(screen.getByRole('button', { name: 'Apply line' }));
}

function stubLive(data: PlayerGame[], status = 200, searchHits: PlayerSearchHit[] = []) {
  const payload: PlayerGameLog = {
    data,
    meta: { player_id: liveId, season: 2026, season_type: 'REG', returned_count: data.length,
      statistics_semantics: 'Current accepted recorded statistics only. Missing games do not establish participation.' },
  };
  const fetchMock = vi.fn(async (url: string) => {
    const searching = url.startsWith('/api/players?');
    const body = searching ? { data: searchHits, meta: { limit: 20, returned_count: searchHits.length, has_more: false } } : payload;
    return new Response(JSON.stringify(body), {
      status: searching ? 200 : status, headers: { 'content-type': 'application/json' },
    });
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

describe('Player Research', () => {
  it('opens the full SEASON window from NFL navigation and keeps chart and log in sync across windows', () => {
    mount('/players?from=test');
    expect(screen.getByRole('link', { name: 'Player Research' })).toHaveAttribute('aria-current', 'page');
    demo();
    expect(screen.getByLabelText('Game window')).toHaveValue('SEASON');
    expectSample(14);
    expect(logRows().some(row => within(row).queryByText(/Demo Harbors/))).toBe(true);
    expect(logRows().some(row => within(row).queryByText(/Demo Summits/))).toBe(true);
    for (const [window, count] of [['L3', 3], ['L5', 5], ['L10', 10], ['SEASON', 14]] as const) {
      choose('Game window', window);
      expectSample(count);
      expect(logRows().at(-1)).toHaveTextContent(demoPlayerGames(demoPlayers[0].id, 2026, 'REG').data[14 - count].source_gameday!);
    }
  });

  it('searches the demo selector and resets the window when changing players or seasons', () => {
    mount();
    demo();
    choose('Game window', 'L3');
    choose('Search demo players', 'morg');
    choose('Demo player', demoPlayers[1].id);
    expect(screen.getByRole('heading', { name: 'Demo Morgan' })).toBeVisible();
    expect(screen.getByLabelText('Game window')).toHaveValue('SEASON');
    expectSample(14);
    choose('Game window', 'L10');
    choose('Season', '2025');
    expect(screen.getByLabelText('Game window')).toHaveValue('SEASON');
    expectSample(12);
    choose('Season type', 'POST');
    expectSample(2);
    expect(logRows()[0]).toHaveTextContent('2026-01-13');
    choose('Season type', 'REG');
    expectSample(12);
  });

  it('includes zeroes and pushes in the denominator and updates results when the line changes', () => {
    mount();
    demo();
    setLine('200');
    expect(screen.getByText('Hit-rate denominator: 14 recorded values, including pushes.', { exact: false })).toBeVisible();
    expect(screen.getByText('42.9%')).toBeVisible();
    expect(screen.getByText('28.6%')).toBeVisible();
    expect(screen.getByText('195')).toBeVisible();
    expect(screen.getByText('4 pushes')).toBeVisible();
    expect(within(screen.getByRole('table')).getAllByText('Push')).toHaveLength(4);
    fireEvent.click(screen.getByRole('button', { name: 'Increase passing yards line by 0.5' }));
    expect(screen.getByText('57.1%')).toBeVisible();
    expect(screen.getByText('0 pushes')).toBeVisible();
    choose('Game window', 'L3');
    expect(screen.getByText(/Hit-rate denominator: 3 recorded values/)).toBeVisible();
    choose('Category', 'Rushing');
    expect(screen.getByLabelText('Statistic')).toHaveValue('rushing_yards');
    choose('Category', 'Receiving');
    choose('Statistic', 'targets');
    expect(screen.getByRole('columnheader', { name: 'Targets' })).toBeVisible();
  });

  it('handles an empty live response without falling back to synthetic observations', async () => {
    const fetchMock = stubLive([], 200, [
      { player_id: liveId, gsis_id: '00-9999003', display_name: null, display_label_available: false },
    ]);
    mount();
    choose('Search admitted players', '00-9999003');
    fireEvent.click(screen.getByRole('button', { name: 'Search' }));
    const match = await screen.findByRole('button', { name: 'Player · GSIS 00-9999003' });
    expect(fetchMock).toHaveBeenCalledExactlyOnceWith('/api/players?search=00-9999003', expect.anything());
    fireEvent.click(match);
    expect(screen.getByRole('status')).toHaveTextContent('Loading player records');
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
    expect(await screen.findByText(/No recorded player statistics/)).toBeVisible();
    expect(screen.getByLabelText('Game window')).toHaveValue('SEASON');
    expect(fetchMock).toHaveBeenCalledWith(`/api/players/${liveId}/games?season=2026&season_type=REG`, expect.anything());
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
  });

  it('distinguishes duplicate approved names and opens only the selected UUID', async () => {
    const fetchMock = stubLive([liveGame], 200, [
      { player_id: '11111111-1111-4111-8111-111111111111', gsis_id: '00-9999002', display_name: 'Synthetic Name', display_label_available: true },
      { player_id: liveId, gsis_id: null, display_name: 'Synthetic Name', display_label_available: true },
    ]);
    mount();
    choose('Search admitted players', 'Synthetic Name');
    fireEvent.click(screen.getByRole('button', { name: 'Search' }));
    expect(await screen.findByRole('button', { name: 'Synthetic Name · GSIS 00-9999002' })).toBeVisible();
    const label = `Synthetic Name · UUID ${liveId}`;
    fireEvent.click(screen.getByRole('button', { name: label }));
    expect(await screen.findByRole('heading', { name: label })).toBeVisible();
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock).toHaveBeenLastCalledWith(`/api/players/${liveId}/games?season=2026&season_type=REG`, expect.anything());
    expect(screen.getByLabelText('Game window')).toHaveValue('SEASON');
    expectSample(1);
  });

  it('restores the matching display name when opening a saved player link', async () => {
    const requests = stubLive([liveGame], 200, [
      { player_id: liveId, gsis_id: '00-9999003', display_name: 'Synthetic Receiver', display_label_available: true },
    ]);
    mount(`/players?player=${liveId}`);
    expect(await screen.findByRole('heading', { name: 'Synthetic Receiver · GSIS 00-9999003' })).toBeVisible();
    expect(requests).toHaveBeenCalledWith(`/api/players?search=${liveId}`, expect.anything());
    expectSample(1);
  });

  it('reports empty search without opening any game log', async () => {
    const fetchMock = stubLive([]);
    mount();
    choose('Search admitted players', 'Unknown');
    fireEvent.click(screen.getByRole('button', { name: 'Search' }));
    expect(await screen.findByText('No admitted players match your search.')).toBeVisible();
    expect(fetchMock).toHaveBeenCalledExactlyOnceWith('/api/players?search=Unknown', expect.anything());
  });

  it('keeps live and demo records separate and excludes missing metric values from rates', async () => {
    const fetchMock = stubLive([
      liveGame,
      { ...liveGame, game_id: 'missing', passing_yards: null, scheduled_kickoff_utc: null, source_gameday: null },
      { ...liveGame, game_id: 'zero', passing_yards: 0, team: { id: 'team-3', code: 'T3', name: 'Other Fixture Team' } },
      { ...liveGame, game_id: 'wrong-stage', season_type: 'POST' },
    ]);
    mount(`/players?player=${liveId}`);
    await screen.findByRole('cell', { name: 'Other Fixture Team (T3)' });
    expectSample(3);
    setLine('12');
    expect(screen.getByText(/Hit-rate denominator: 2 recorded values/)).toBeVisible();
    expect(screen.getByText('1 push')).toBeVisible();
    expect(within(logRows()[2]).getByText('Date unavailable')).toBeVisible();
    choose('Game window', 'L3');
    expectSample(2);
    expect(screen.getByText(/1 undated game is available in SEASON only/)).toBeVisible();
    const beforeDemo = fetchMock.mock.calls.length;
    demo();
    expectSample(14);
    expect(screen.queryByText(/API Fixture Team/)).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(beforeDemo);
    choose('Data source', 'live');
    await screen.findAllByRole('cell', { name: 'API Fixture Team (T1)' });
    expectSample(3);
    expect(screen.queryByText(/Demo Harbors/)).not.toBeInTheDocument();
  });

  it('shows a player-specific live error and offers retry', async () => {
    stubLive([], 404);
    mount(`/players?player=${liveId}`);
    expect(await screen.findByRole('alert')).toHaveTextContent('Player UUID was not found.');
    expect(screen.getByRole('button', { name: 'Retry player records' })).toBeEnabled();
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
  });
});
