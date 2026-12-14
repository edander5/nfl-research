import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router';
import { ApiError } from '../api/client';
import { playerGames, playerMetrics, playerSeasons, searchPlayers } from '../api/playerGames';
import type { PlayerCategory, PlayerGameLog, PlayerMetric, PlayerSearchHit } from '../api/playerGames';
import type { SeasonType } from '../api/types';
import { BettingLineControl } from '../components/gameResearch/ResearchControls';
import { Loading } from '../components/shared';
import { Card, CardContent } from '../components/ui/card';
import { demoPlayerGames, demoPlayers } from '../playerResearch/demo';
import { playerWindow, playerWindows } from '../playerResearch/history';
import type { PlayerWindow } from '../playerResearch/history';
import { PlayerHistory } from '../playerResearch/PlayerHistory';

const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const categories = Object.keys(playerMetrics) as PlayerCategory[];

export function PlayerResearch() {
  const [params, setParams] = useSearchParams();
  const [demo, setDemo] = useState(false);
  const [playerId, setPlayerId] = useState(demoPlayers[0].id);
  const [search, setSearch] = useState('');
  const [selectedPlayer, setSelectedPlayer] = useState<PlayerSearchHit>();
  const liveId = params.get('player')?.toLowerCase() ?? '';
  const selected = selectedPlayer?.player_id === liveId ? selectedPlayer : undefined;
  const linkedPlayer = useQuery({
    queryKey: ['live-player-search', liveId],
    queryFn: ({ signal }) => searchPlayers(liveId, signal),
    enabled: !demo && uuid.test(liveId) && !selected,
    retry: false,
  });
  const currentPlayer = selected ?? linkedPlayer.data?.data.find(hit => hit.player_id === liveId);
  const [season, setSeason] = useState<number>(playerSeasons[0]);
  const [stage, setStage] = useState<SeasonType>('REG');
  const activeDemo = demoPlayers.find(player => player.id === playerId)!;
  const matches = demoPlayers.filter(player => player.name.toLowerCase().includes(search.trim().toLowerCase()));
  const selectionKey = `${demo ? 'demo-' + playerId : 'live-' + liveId}-${season}`;
  return <>
    <div className="page-heading"><div>
      <h1>Player Research</h1>
      <p className="subtitle">Explore recorded game statistics and compare them with a custom line.</p>
    </div></div>
    <p className="coverage-note">Player names from <a href="https://github.com/nflverse/nflverse-data/releases/tag/stats_player">nflverse weekly statistics</a> · NFL GSIS · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></p>
    <Card className="player-selection">
      <CardContent className="p-4 sm:p-6">
        <div className="season-control">
          <label htmlFor="player-mode">Data source</label>
          <select id="player-mode" value={demo ? 'demo' : 'live'} onChange={event => setDemo(event.target.value === 'demo')}>
            <option value="live">Live player records</option><option value="demo">Synthetic demo</option>
          </select>
        </div>
        {demo ? <>
          <p className="coverage-note player-demo-note">Synthetic demo · Fictional players, teams, dates, and statistics.</p>
          <div className="game-research-controls">
            <div className="season-control">
              <label htmlFor="demo-player-search">Search demo players</label>
              <input id="demo-player-search" type="search" value={search} onChange={event => setSearch(event.target.value)} />
            </div>
            <div className="season-control">
              <label htmlFor="demo-player">Demo player</label>
              <select id="demo-player" value={playerId} disabled={!matches.length} onChange={event => setPlayerId(event.target.value)}>
                {!matches.some(player => player.id === playerId) && <option value={playerId} disabled>{activeDemo.name} (selected)</option>}
                {matches.map(player => <option key={player.id} value={player.id}>{player.name}</option>)}
              </select>
            </div>
          </div>
          {!matches.length && <p className="coverage-note" role="status">No demo players match your search.</p>}
        </> : <LivePlayerPicker selectedId={liveId} onSelect={player => {
          setSelectedPlayer(player);
          setParams(current => {
            const next = new URLSearchParams(current);
            next.set('player', player.player_id);
            return next;
          });
        }} />}
        <div className="game-research-controls player-scope">
          <div className="season-control">
            <label htmlFor="player-season">Season</label>
            <select id="player-season" value={season} onChange={event => setSeason(Number(event.target.value))}>
              {playerSeasons.map(year => <option key={year}>{year}</option>)}
            </select>
          </div>
          <div className="season-control">
            <label htmlFor="player-stage">Season type</label>
            <select id="player-stage" value={stage} onChange={event => setStage(event.target.value as SeasonType)}>
              <option value="REG">REG — Regular season</option><option value="POST">POST — Postseason</option>
            </select>
          </div>
        </div>
      </CardContent>
    </Card>
    {demo ? <PlayerResults key={selectionKey} response={demoPlayerGames(playerId, season, stage)} season={season}
      stage={stage} title={activeDemo.name} demo /> :
      uuid.test(liveId) ? <LivePlayerResults key={selectionKey} id={liveId} season={season} stage={stage}
          title={playerDisplayLabel(currentPlayer, liveId)} /> :
        <div className="state"><h2>Select a player to open a game log</h2>
          <p>Search by full or partial name, GSIS ID, or canonical UUID.</p></div>}
  </>;
}

function playerDisplayLabel(player: PlayerSearchHit | undefined, id: string) {
  const identifier = player?.gsis_id ? `GSIS ${player.gsis_id}` : `UUID ${id}`;
  return player?.display_label_available && player.display_name
    ? `${player.display_name} · ${identifier}`
    : `Player · ${identifier}`;
}

function LivePlayerPicker({ selectedId, onSelect }: {
  selectedId: string;
  onSelect: (player: PlayerSearchHit) => void;
}) {
  const [draft, setDraft] = useState('');
  const [submitted, setSubmitted] = useState('');
  const search = draft.trim();
  const query = useQuery({
    queryKey: ['live-player-search', submitted],
    queryFn: ({ signal }) => searchPlayers(submitted, signal),
    enabled: Boolean(submitted),
    retry: false,
    refetchOnWindowFocus: false,
  });

  return <>
    <form className="game-research-controls" onSubmit={event => {
      event.preventDefault();
      if (!search) return;
      if (search === submitted) void query.refetch();
      else setSubmitted(search);
    }}>
      <div className="season-control">
        <label htmlFor="live-player-search">Search admitted players</label>
        <input id="live-player-search" type="search" value={draft} maxLength={128} spellCheck={false}
          placeholder="Full or partial name, GSIS ID, or UUID" onChange={event => setDraft(event.target.value)} />
      </div>
      <button className="button self-start sm:self-auto" disabled={!search || (search === submitted && query.isFetching)}>Search</button>
    </form>
    {submitted && search === submitted && <>
      {query.isFetching && <Loading label="Searching admitted players…" />}
      {query.isError && <p role="alert" className="error-panel">Player search could not be loaded. Submit the search again to retry.</p>}
      {query.data && (query.data.data.length ? <>
        <ul aria-label="Player search results" className="game-research-controls">
          {query.data.data.map(player => <li key={player.player_id}>
            <button type="button" className="button secondary" aria-pressed={player.player_id === selectedId}
              onClick={() => onSelect(player)}>{playerDisplayLabel(player, player.player_id)}</button>
          </li>)}
        </ul>
        {query.data.meta.has_more && <p className="coverage-note" role="status">Showing the first {query.data.meta.returned_count} matches. Refine your search for more specific results.</p>}
      </> : <p role="status" className="coverage-note">No admitted players match your search.</p>)}
    </>}
  </>;
}

function LivePlayerResults({ id, season, stage, title }: { id: string; season: number; stage: SeasonType; title: string }) {
  const query = useQuery({
    queryKey: ['live-player-games', id, season, stage],
    queryFn: ({ signal }) => playerGames(id, season, stage, signal),
    retry: false,
    refetchOnWindowFocus: false,
  });
  return <>
    {query.isError && <div role="alert" className="error-panel">
      <strong>{query.data ? 'Reload failed. Showing previously loaded records for this selection.'
        : query.error instanceof ApiError && query.error.status === 404 ? 'Player UUID was not found.'
          : 'Player records could not be loaded.'}</strong>
      <p><button className="button secondary" disabled={query.isFetching} onClick={() => void query.refetch()}>Retry player records</button></p>
    </div>}
    {query.isPending && <Loading label="Loading player records…" />}
    <PlayerResults response={query.data} season={season} stage={stage} title={title} />
  </>;
}

function PlayerResults({ response, season, stage, title, demo = false }: {
  response: PlayerGameLog | undefined; season: number; stage: SeasonType; title: string; demo?: boolean;
}) {
  const [window, setWindow] = useState<PlayerWindow>('SEASON');
  const [category, setCategory] = useState<PlayerCategory>('Passing');
  const [metric, setMetric] = useState<PlayerMetric>('passing_yards');
  const [line, setLine] = useState<string | null>(null);
  if (!response) return null;
  const columns = Object.entries(playerMetrics[category]) as [PlayerMetric, string][];
  const label = columns.find(([key]) => key === metric)![1];
  const { games, undatedExcluded } = playerWindow(response.data, season, stage, window);
  return <section aria-labelledby="player-results-heading">
    <div className="section-heading"><div>
      <h2 id="player-results-heading">{title}</h2>
      <p className="subtitle">{season} · {stage} · {window} · {games.length} {games.length === 1 ? 'game' : 'games'} included</p>
    </div></div>
    <p className="coverage-note">{response.meta.statistics_semantics}</p>
    <div className="game-research-controls">
      <div className="season-control">
        <label htmlFor="player-window">Game window</label>
        <select id="player-window" value={window} onChange={event => setWindow(event.target.value as PlayerWindow)}>
          {playerWindows.map(option => <option key={option}>{option}</option>)}
        </select>
      </div>
      <div className="season-control">
        <label htmlFor="player-category">Category</label>
        <select id="player-category" value={category} onChange={event => {
          const next = event.target.value as PlayerCategory;
          setCategory(next);
          setMetric(Object.keys(playerMetrics[next])[0] as PlayerMetric);
          setLine(null);
        }}>
          {categories.map(option => <option key={option}>{option}</option>)}
        </select>
      </div>
      <div className="season-control">
        <label htmlFor="player-metric">Statistic</label>
        <select id="player-metric" value={metric} onChange={event => { setMetric(event.target.value as PlayerMetric); setLine(null); }}>
          {columns.map(([key, name]) => <option value={key} key={key}>{name}</option>)}
        </select>
      </div>
      <BettingLineControl key={metric} label={label.toLowerCase()} line={line} onChange={setLine} signed
        help="Enter a manual threshold for this statistic. An equal value counts as a push." />
    </div>
    {undatedExcluded > 0 && <p className="coverage-note">{undatedExcluded} undated {undatedExcluded === 1 ? 'game is' : 'games are'} available in SEASON only.</p>}
    {games.length ? <PlayerHistory games={games} metric={metric} label={label} columns={columns} line={line === null ? null : Number(line)} demo={demo} />
      : <div className="state" role="status">No recorded player statistics for this season, season type, and window.</div>}
  </section>;
}
