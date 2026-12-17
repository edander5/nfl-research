import { read } from './client';
import type { Round, SeasonType, Team } from './types';

export const playerMetrics = {
  Passing: {
    passing_yards: 'Passing yards',
    attempts: 'Passing attempts',
    completions: 'Passing completions',
    passing_tds: 'Passing touchdowns',
    passing_interceptions: 'Passing interceptions',
  },
  Rushing: {
    rushing_yards: 'Rushing yards',
    carries: 'Rushing attempts',
    rushing_tds: 'Rushing touchdowns',
  },
  Receiving: {
    receiving_yards: 'Receiving yards',
    receptions: 'Receptions',
    receiving_tds: 'Receiving touchdowns',
    targets: 'Targets',
  },
};
export type PlayerCategory = keyof typeof playerMetrics;
type CategoryMetrics = typeof playerMetrics;
export type PlayerMetric = { [C in PlayerCategory]: keyof CategoryMetrics[C] }[PlayerCategory];

export type PlayerGame = Record<PlayerMetric, number | null> & {
  game_id: string;
  provider: string;
  source_game_id: string;
  season: number;
  season_type: SeasonType;
  game_type: 'REG' | Round;
  week: number;
  scheduled_kickoff_utc: string | null;
  source_gameday: string | null;
  status: 'UNKNOWN' | 'FINAL';
  team: Team;
  opponent: Team;
  side: 'HOME' | 'AWAY';
  accepted_revision_id: string;
  selection_generation: number;
  definition_version: string;
};

export interface PlayerGameLog {
  data: PlayerGame[];
  meta: {
    player_id: string;
    season: number | null;
    season_type: SeasonType | null;
    returned_count: number;
    statistics_semantics: string;
  };
}

export const playerSeasons = [2026, 2025, 2024] as const;

export function playerGames(id: string, season: number, stage: SeasonType, signal?: AbortSignal) {
  const params = new URLSearchParams({ season: String(season), season_type: stage });
  return read<PlayerGameLog>(`/api/players/${encodeURIComponent(id)}/games?${params}`, signal);
}

export interface PlayerSearchHit {
  player_id: string;
  gsis_id: string | null;
  position?: string | null;
  display_name: string | null;
  display_label_available: boolean;
}

interface PlayerSearchResponse {
  data: PlayerSearchHit[];
  meta: { limit: number; returned_count: number; has_more: boolean };
}

export function searchPlayers(search: string, signal?: AbortSignal, offenseOnly = true) {
  const params = new URLSearchParams({ search, offense_only: String(offenseOnly) });
  return read<PlayerSearchResponse>(`/api/players?${params}`, signal);
}
