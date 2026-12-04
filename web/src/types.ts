// Shapes of the JSON written by app/export_web_data.py (`make web-data`).

export type Gender = "men" | "women";

export interface Player {
  rank: number;
  /** Text, not a number: the ID can be larger than JavaScript numbers hold exactly. */
  player_sk: string;
  name: string;
  org: string | null;
  country: string;
  /** e.g. "Asia", "Europe", "Neutral / Other" or "Unknown". */
  continent: string;
  flag_url: string | null;
  /** null when the player has no photo. The page shows a placeholder instead. */
  photo_url: string | null;
  rating: number;
  rd: number;
  trend: number;
  peak_rating: number;
  peak_date: string | null;
  matches: number;
  wins: number;
  losses: number;
  win_pct: number;
  style: string;
  grip: string;
  hand: string;
  age: number | null;
  /** ISO date, e.g. "2026-11-05". */
  last_match_date: string | null;
}

export interface GenderBoard {
  latest_match_date: string | null;
  players: Player[];
}

export interface Snapshot {
  marts_built_at_utc?: string;
  last_collected_at_utc?: string;
  exported_at_utc?: string;
}

/** A listed player plus which list they are on. */
export interface PlayerEntry extends Player {
  gender: Gender;
}

/** One match in a player's rating history (history/<player_sk>.json). */
export interface HistoryPoint {
  date: string | null;
  /** Rating and RD after this match. */
  rating: number;
  rd: number;
  delta: number;
  result: "W" | "L" | "D";
  score: string | null;
  opponent: string;
  opponent_org: string | null;
  opponent_sk: string;
  event: string;
  round: string | null;
  expected_win: number | null;
}

export interface HistoryFile {
  player_sk: string;
  points: HistoryPoint[];
}

export interface LeaderboardData {
  snapshot: Snapshot;
  min_matches: number;
  trend_days: number;
  men: GenderBoard;
  women: GenderBoard;
}
