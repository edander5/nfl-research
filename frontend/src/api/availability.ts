import { read } from './client';

export type DepthUnit = 'offense' | 'defense' | 'special_teams';

export interface PlayerAvailability {
  name: string;
  designation: 'Out' | 'Doubtful' | 'Questionable' | 'Unknown';
  practice_status: string | null;
  injuries: string[];
  roster_status: string | null;
  injured_reserve?: boolean;
}

export interface DepthPlayer extends PlayerAvailability {
  rank: number;
  potential_replacement: boolean;
  unavailable: boolean;
}

export interface DepthSlot {
  unit: DepthUnit;
  formation: string;
  position: string;
  position_name: string;
  slot: number;
  players: DepthPlayer[];
}

export interface TeamAvailability {
  team_id: string;
  starter_summary: { unavailable: number; doubtful: number; questionable: number; unknown: number };
  has_injury_report: boolean;
  has_weekly_roster: boolean;
  slots: DepthSlot[];
  other_injuries: PlayerAvailability[];
}

export interface AvailabilityResponse {
  state: 'available' | 'no_snapshot' | 'past_game' | 'unknown_kickoff';
  updated_at: string | null;
  depth_observed_at: string | null;
  sources: { label: string; attribution: string | null; url: string | null; updated_at: string | null; license_url: string | null }[];
  teams: TeamAvailability[];
}

export function gameAvailability(id: string, signal?: AbortSignal) {
  return read<AvailabilityResponse>(`/api/games/${encodeURIComponent(id)}/availability`, signal);
}
