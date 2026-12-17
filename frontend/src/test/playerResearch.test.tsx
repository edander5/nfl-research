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


function logRows() {
  return within(screen.getByRole('table')).getAllByRole('row').slice(1);
}

function expectSample(count: number) {
  expect(logRows()).toHaveLength(count);
  expect(within(screen.getByRole('region', { name: 'Player history chart' })).getAllByRole('img')).toHaveLength(count);
}


function stubLive(data: PlayerGame[], status = 200, searchHits: PlayerSearchHit[] = [], hasMore = false) {
  const payload: PlayerGameLog = {
    data,
    meta: { player_id: liveId, season: 2026, season_type: 'REG', returned_count: data.length,
      statistics_semantics: 'Current accepted recorded statistics only. Missing games do not establish participation.' },
  };
  const fetchMock = vi.fn(async (url: string) => {
    const searching = url.startsWith('/api/players?');
    const body = searching ? { data: searchHits, meta: { limit: 20, returned_count: searchHits.length, has_more: hasMore } } : payload;
    return new Response(JSON.stringify(body), {
      status: searching ? 200 : status, headers: { 'content-type': 'application/json' },
    });
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

describe('Player research',()=>{
  const player = {player_id:liveId,display_name:'Example Player',gsis_id:'00-9999999',display_label_available:true};
  it.each([['QB',8,'Passing yards'],['WR',4,'Receiving yards'],['TE',4,'Receiving yards'],['RB',7,'Rushing yards'],['FB',7,'Rushing yards']] as const)('limits stats for %s',async(position,count,label)=>{
    stubLive([liveGame],200,[{...player,position}]);
    mount('/players?player='+liveId);
    expect(await screen.findByRole('heading',{name:'Example Player · '+position})).toBeVisible();
    expect(within(screen.getByLabelText('Statistic')).getAllByRole('option')).toHaveLength(count);
    expect(screen.getByLabelText('Statistic')).toHaveDisplayValue(label);
    expect(screen.queryByText(/GSIS|UUID|00-9999999/)).toBeNull();
    expect(screen.queryByLabelText('Data source')).toBeNull();
  });
  it('searches by keyboard and counts pushes and zeroes but excludes missing values',async()=>{
    stubLive([liveGame,{...liveGame,game_id:'zero',passing_yards:0},{...liveGame,game_id:'missing',passing_yards:null}],200,[{...player,position:'QB'}]);
    mount();
    choose('Player','exam');
    await screen.findByRole('option',{name:'Example Player · QB'});
    fireEvent.keyDown(screen.getByLabelText('Player'),{key:'Enter'});
    await screen.findByRole('table');
    expectSample(3);
    choose('Prop line','12');
    expect(screen.getByText('1 push')).toBeVisible();
    expect(screen.getByText('50%')).toBeVisible();
    choose('Statistic','attempts');
    expect(screen.getByLabelText('Prop line')).toHaveValue(null);
  });
  it.each(['DE', 'K'])('resolves a case-insensitive exact %s name on a complete result set', async position => {
    const fetcher = stubLive([], 200, [
      { ...player, display_name: 'Another Example Player', player_id: 'another-player' },
      { ...player, position },
    ]);
    mount('/players?name=eXample+player');
    expect(await screen.findByRole('heading', { name: `Example Player · ${position}` })).toBeVisible();
    expect(fetcher).toHaveBeenCalledWith('/api/players?search=eXample+player&offense_only=false', expect.anything());
    expect(fetcher).toHaveBeenCalledWith(expect.stringContaining(`/api/players/${liveId}/games`), expect.anything());
    expect(screen.getByLabelText('Player')).toHaveValue('');
  });

  it('keeps ambiguous names in the picker for keyboard selection', async () => {
    const fetcher = stubLive([], 200, [
      { ...player, position: 'DE' },
      { ...player, player_id: 'another-player', position: 'K' },
    ]);
    mount('/players?name=Example+Player');
    await screen.findByRole('option', { name: 'Example Player · DE' });
    expect(screen.getByLabelText('Player')).toHaveValue('Example Player');
    expect(fetcher).toHaveBeenCalledTimes(1);
    fireEvent.keyDown(screen.getByLabelText('Player'), { key: 'Enter' });
    expect(await screen.findByRole('heading', { name: 'Example Player · DE' })).toBeVisible();
  });

  it('keeps a unique exact match for manual selection when results are incomplete', async () => {
    const fetcher = stubLive([], 200, [{ ...player, position: 'K' }], true);
    mount('/players?name=Example+Player');
    await screen.findByRole('option', { name: 'Example Player · K' });
    expect(screen.getByLabelText('Player')).toHaveValue('Example Player');
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it('keeps a missing name prefilled after the picker loses focus', async () => {
    const fetcher = stubLive([]);
    mount('/players?name=Missing+Player');
    expect(await screen.findByText('No players found')).toBeVisible();
    const picker = screen.getByLabelText('Player');
    fireEvent.blur(picker, { relatedTarget: screen.getByLabelText('Season') });
    expect(picker).toHaveValue('Missing Player');
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it('handles empty results',async()=>{
    stubLive([]);
    mount();
    choose('Player','unknown');
    expect(await screen.findByText('No players found')).toBeVisible();
  });
  it('shows the historical team and opponent logos in the focused chart detail', async () => {
    stubLive([{
      ...liveGame,
      team: { ...liveGame.team, code: 'KC', name: 'Kansas City Chiefs' },
      opponent: { ...liveGame.opponent, code: 'LV', name: 'Las Vegas Raiders' },
    }], 200, [{ ...player, position: 'QB' }]);
    mount('/players?player=' + liveId);
    const chart = await screen.findByRole('region', { name: 'Player history chart' });
    fireEvent.focus(within(chart).getByRole('img'));

    const detail = screen.getByText(/Passing yards: 12/, { selector: 'p' });
    expect(detail).toHaveTextContent(/Kansas City Chiefs (vs|at) Las Vegas Raiders/);
    expect([...detail.querySelectorAll('img')].map(image => image.getAttribute('src'))).toEqual([
      expect.stringMatching(/KC\.png/), expect.stringMatching(/LV\.png/),
    ]);
  });
  it('shows empty logs',async()=>{
    stubLive([],200,[{...player,position:'WR'}]);
    mount('/players?player='+liveId);
    expect(await screen.findByText('No games found')).toBeVisible();
  });
  it('offers retry',async()=>{
    stubLive([],503,[{...player,position:'QB'}]);
    mount('/players?player='+liveId);
    expect(await screen.findByRole('button',{name:'Retry'})).toBeVisible();
  });
});
