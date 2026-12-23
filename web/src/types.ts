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
  /** Source ID, e.g. "wtt". Names are in src/leagues.ts. */
  league: string;
  /** A singles match inside a team match, e.g. in the Bundesliga. */
  team: boolean;
  round: string | null;
  expected_win: number | null;
  /** The higher of the two players' RDs before this match. */
  match_rd: number | null;
  /** Only on a singles match inside a team match. The same number for all singles of one team match. */
  team_match?: number;
  /** Did this player's team win that team match? D is a draw, null is not known. */
  team_result?: "W" | "L" | "D" | null;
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

/** One event with senior singles matches (about.json). */
export interface AboutEvent {
  name: string;
  /** Source ID, e.g. "wtt" or "ttbl". Names and flags are in src/leagues.ts. */
  league: string;
  /** e.g. "Grand Smash" or "Champions League". */
  competition: string;
  /** ISO dates. A league season runs to its planned end, which can be in the future. */
  start: string;
  end: string;
  city: string | null;
  country: string | null;
  /** flagcdn code of the host country, e.g. "de". */
  iso: string | null;
  /** Senior singles matches. */
  men: number;
  women: number;
}

/** Matches grouped by the favourite's win chance, e.g. from 70 to 80%. */
export interface AccuracyBand {
  from: number;
  to: number;
  matches: number;
  /** Average win chance of the favourites, in %. */
  expected: number;
  /** How often they won, in %. */
  won: number;
}

export interface Accuracy {
  matches: number;
  expected: number;
  won: number;
  /** Matches with no favourite or no winner. */
  left_out: number;
  bands: AccuracyBand[];
}

export interface AboutData {
  latest_match_date: string | null;
  rated_players: number;
  accuracy: Accuracy;
  /** Newest first. */
  events: AboutEvent[];
}

/** Just enough of a player for a name, flag and photo. */
export type RecentPlayer = Pick<Player, "player_sk" | "name" | "flag_url" | "photo_url">;

export interface RecentRise {
  player: RecentPlayer;
  before: number;
  after: number;
  rise: number;
  matches: number;
}

export interface RecentUpset {
  winner: RecentPlayer;
  loser: RecentPlayer;
  /** The winner's chance before the match, 0 to 1. */
  chance: number;
  /** Winner's sets first, e.g. "3-1". */
  score: string | null;
  date: string;
  event: string;
}

interface RecentFinal {
  winner: RecentPlayer;
  loser: RecentPlayer;
  /** null after a walkover or an injury. */
  score: string | null;
}

export interface RecentTitle {
  event: string;
  start: string;
  end: string;
  city: string | null;
  /** flagcdn code of the host country. */
  iso: string | null;
  men: RecentFinal | null;
  women: RecentFinal | null;
}

/** The last 30 days (recent.json). */
export interface RecentData {
  from: string;
  to: string;
  days: number;
  max_rd: number;
  min_rise_matches: number;
  matches: number;
  players: number;
  men: { rises: RecentRise[]; upsets: RecentUpset[] };
  women: { rises: RecentRise[]; upsets: RecentUpset[] };
  /** Newest event first. */
  titles: RecentTitle[];
}

export interface LeaderboardData {
  snapshot: Snapshot;
  min_matches: number;
  trend_days: number;
  men: GenderBoard;
  women: GenderBoard;
}
