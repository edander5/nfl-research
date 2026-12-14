import type { PlayerGame, PlayerGameLog } from '../api/playerGames';
import type { SeasonType } from '../api/types';

const demoUuid = (value: number) => `00000000-0000-4000-8000-${String(value).padStart(12, '0')}`;

export const demoPlayers = [
  { id: demoUuid(1), name: 'Demo Avery' },
  { id: demoUuid(2), name: 'Demo Morgan' },
];

const team = (id: number, code: string, name: string) => ({ id: demoUuid(id), code, name });
const harbors = team(11, 'HBR', 'Demo Harbors');
const summits = team(12, 'SUM', 'Demo Summits');
const opponents = [team(13, 'GRV', 'Demo Groves'), team(14, 'RIV', 'Demo Rivers'), team(15, 'PNE', 'Demo Pines')];

export function demoPlayerGames(playerId: string, season: number, stage: SeasonType): PlayerGameLog {
  const playerIndex = demoPlayers.findIndex(player => player.id === playerId);
  const count = stage === 'POST' ? 2 : season === 2026 ? 14 : season === 2025 ? 12 : 8;
  const data = Array.from({ length: count }, (_, index): PlayerGame => {
    const week = index + 1;
    const gameKey = season * 100 + (stage === 'POST' ? 50 : 0) + week;
    const kickoff = new Date(Date.UTC(season, stage === 'REG' ? 8 : 12, 6 + index * 7, 18)).toISOString();
    return {
      game_id: demoUuid(gameKey),
      provider: 'synthetic-demo',
      source_game_id: `demo-${season}-${stage}-${week}`,
      season, season_type: stage, game_type: stage === 'REG' ? 'REG' : index === 0 ? 'WC' : 'DIV',
      week, scheduled_kickoff_utc: kickoff, source_gameday: kickoff.slice(0, 10), status: 'UNKNOWN',
      team: index < 7 ? harbors : summits,
      opponent: opponents[index % opponents.length],
      side: index % 2 ? 'HOME' : 'AWAY',
      accepted_revision_id: demoUuid(gameKey * 10 + playerIndex),
      selection_generation: 1,
      definition_version: 'synthetic-demo',
      passing_yards: [0, 180, 200, 230, 260, 295, 200][index % 7] + playerIndex * 10,
      attempts: index === 0 && playerIndex === 0 ? 0 : 24 + index % 11,
      completions: index === 0 && playerIndex === 0 ? 0 : 13 + index % 9,
      passing_tds: index % 4,
      passing_interceptions: index % 3,
      rushing_yards: index % 8 * 4 - 3,
      carries: index % 8 + 1,
      rushing_tds: index % 2,
      receiving_yards: index % 4 * 7,
      receptions: index % 4,
      targets: index % 4 + 1,
      receiving_tds: index % 5 === 0 && index > 0 ? 1 : 0,
    };
  });
  return {
    data,
    meta: { player_id: playerId, season, season_type: stage, returned_count: data.length,
      statistics_semantics: 'Synthetic demo statistics and game details.' },
  };
}
