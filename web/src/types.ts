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
  /** Rank on the default leaderboard (active, 5+ matches), or null if unranked. */
  defaultRank?: number | null;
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

/**
 * One pair on the surprise list (surprises.json). Player A is the one who did
 * better than Glicko-2 expected, even if they lost more matches.
 */
export interface SurpriseRow {
  /** 1 is the rarest record on that gender's list. */
  rank: number;
  a_sk: string;
  a_name: string;
  b_sk: string;
  b_name: string;
  /** Matches with a winner. */
  meetings: number;
  wins_a: number;
  wins_b: number;
  /** Matches with no winner, left out of the sums. */
  no_winner: number;
  expected_a: number;
  expected_b: number;
  /** If Glicko-2 were right, the chance of a record at least this one-sided. */
  chance: number;
  z: number | null;
  last_meeting: string | null;
}

export interface SurprisesData {
  min_meetings: number;
  men: SurpriseRow[];
  women: SurpriseRow[];
}

export interface LeaderboardData {
  snapshot: Snapshot;
  min_matches: number;
  trend_days: number;
  men: GenderBoard;
  women: GenderBoard;
}
