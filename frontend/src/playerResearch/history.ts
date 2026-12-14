import type { PlayerGame, PlayerMetric } from '../api/playerGames';
import type { SeasonType } from '../api/types';

const recentCounts = { L3: 3, L5: 5, L10: 10 };
export type PlayerWindow = keyof typeof recentCounts | 'SEASON';
export const playerWindows: PlayerWindow[] = ['L3', 'L5', 'L10', 'SEASON'];

export function gameDate(game: PlayerGame) {
  return game.source_gameday ?? (game.scheduled_kickoff_utc
    ? new Date(game.scheduled_kickoff_utc).toISOString().slice(0, 10)
    : null);
}

export function playerWindow(games: PlayerGame[], season: number, stage: SeasonType, window: PlayerWindow) {
  const matching = games.filter(game => game.season === season && game.season_type === stage);
  const chronology = (game: PlayerGame) => game.scheduled_kickoff_utc
    ? Date.parse(game.scheduled_kickoff_utc)
    : game.source_gameday ? Date.parse(game.source_gameday) : null;
  const dated = matching.flatMap(game => {
    const time = chronology(game);
    return time === null ? [] : [{ game, time }];
  }).sort((a, b) => a.time - b.time);
  const undated = matching.filter(game => chronology(game) === null);
  const recent = window === 'SEASON' ? dated : dated.slice(-recentCounts[window]);
  return {
    games: [...recent.map(row => row.game), ...(window === 'SEASON' ? undated : [])],
    undatedExcluded: window === 'SEASON' ? 0 : undated.length,
  };
}

function lineResult(value: number | null, threshold: number | null): keyof typeof resultColors {
  if (value === null) return 'Unavailable';
  if (threshold === null) return 'No line';
  if (value > threshold) return 'Over';
  if (value < threshold) return 'Under';
  return 'Push';
}

export function playerHistory(games: PlayerGame[], metric: PlayerMetric, threshold: number | null) {
  const rows = games.map(game => ({ game, value: game[metric], result: lineResult(game[metric], threshold) }));
  const values = rows.flatMap(row => row.value === null ? [] : [row.value]);
  return {
    rows,
    recorded: values.length,
    average: values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : null,
    over: rows.filter(row => row.result === 'Over').length,
    under: rows.filter(row => row.result === 'Under').length,
    push: rows.filter(row => row.result === 'Push').length,
  };
}

export type PlayerHistoryRow = ReturnType<typeof playerHistory>['rows'][number];

export const resultColors = {
  Over: 'research-outcome-hit',
  Under: 'research-outcome-miss',
  Push: 'research-outcome-push',
  Unavailable: 'research-outcome-unavailable',
  'No line': 'player-unclassified',
};
