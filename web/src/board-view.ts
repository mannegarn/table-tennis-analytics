// Which players a board shows, and in what order. Pure functions with no
// page code, so they can be tested (board-view.test.ts).
//
// The pipeline for each board: keep eligible players (active if asked, and
// at least minMatches) and give them their rating rank, then filter, then
// sort, then cut to Top N.

import type { GenderBoard, Player } from "./types";

export type Limit = 10 | 20 | 50 | 100 | "all";
export type SortKey = "rating" | "peak_rating" | "win_pct" | "matches" | "age" | "trend";
export type SortDir = "asc" | "desc";

/**
 * Filters. An empty list means "any". When a list has values, players with
 * an unknown value (e.g. style "Unknown") do not match it.
 */
export interface Filters {
  styles: string[];
  hands: string[];
  grips: string[];
  continents: string[];
  /** Organisation codes, e.g. "JPN". */
  orgs: string[];
  ageMin: number | null;
  ageMax: number | null;
  /** Fewest rated matches required to appear on the board (default 5). */
  minMatches: number;
}

export const DEFAULT_MIN_MATCHES = 5;

/** Which boards are on screen: both side by side, or just one. */
export type BoardShow = "both" | "men" | "women";

export interface ViewState {
  show: BoardShow;
  limit: Limit;
  hideInactive: boolean;
  sort: SortKey;
  dir: SortDir;
  filters: Filters;
}

export function noFilters(): Filters {
  return {
    styles: [],
    hands: [],
    grips: [],
    continents: [],
    orgs: [],
    ageMin: null,
    ageMax: null,
    minMatches: DEFAULT_MIN_MATCHES,
  };
}

/** How many filters are on, for the badge on the Filters button. */
export function activeFilterCount(f: Filters): number {
  const lists = [f.styles, f.hands, f.grips, f.continents, f.orgs].filter((l) => l.length > 0).length;
  const age = f.ageMin !== null || f.ageMax !== null ? 1 : 0;
  return lists + age + (f.minMatches !== DEFAULT_MIN_MATCHES ? 1 : 0);
}

/** True when the player passes every filter that is on. */
export function matchesFilters(p: Player, f: Filters): boolean {
  const inList = (list: string[], value: string | null): boolean =>
    list.length === 0 || (value !== null && list.includes(value));
  if (!inList(f.styles, p.style)) return false;
  if (!inList(f.hands, p.hand)) return false;
  if (!inList(f.grips, p.grip)) return false;
  if (!inList(f.continents, p.continent)) return false;
  if (!inList(f.orgs, p.org)) return false;
  if (f.ageMin !== null || f.ageMax !== null) {
    if (p.age === null) return false;
    if (f.ageMin !== null && p.age < f.ageMin) return false;
    if (f.ageMax !== null && p.age > f.ageMax) return false;
  }
  return p.matches >= f.minMatches;
}

/** A player as shown, with their rating rank in the shown pool. */
export interface RankedPlayer {
  player: Player;
  /** 1 = highest rated in the pool, whatever the sort order is. */
  ratingRank: number;
}

export const INACTIVE_DAYS = 365;
const DAY_MS = 24 * 60 * 60 * 1000;

/** The order each sort starts in: youngest first for age, highest first otherwise. */
export const DEFAULT_DIR: Record<SortKey, SortDir> = {
  rating: "desc",
  peak_rating: "desc",
  win_pct: "desc",
  matches: "desc",
  age: "asc",
  trend: "desc",
};

/** Active = a match within INACTIVE_DAYS of the latest match in the data. */
export function isActive(player: Player, latestMatchDate: string | null): boolean {
  if (!latestMatchDate) return true;
  if (!player.last_match_date) return false;
  const cutoff = Date.parse(latestMatchDate) - INACTIVE_DAYS * DAY_MS;
  return Date.parse(player.last_match_date) >= cutoff;
}

/**
 * Sort a copy of the list. Equal values keep their incoming order, which is
 * rating order, so ties are broken by rating. Missing values go last in both
 * directions.
 */
export function sortPlayers<T extends { player: Player }>(items: T[], sort: SortKey, dir: SortDir): T[] {
  const sign = dir === "asc" ? 1 : -1;
  return [...items].sort((a, b) => {
    const x = a.player[sort];
    const y = b.player[sort];
    if (x === y) return 0;
    if (x === null) return 1;
    if (y === null) return -1;
    return (x - y) * sign;
  });
}

/**
 * The players a board shows. poolSize counts the players who pass the
 * filters (before Top N), for the "20 of 120" text.
 *
 * The rating rank is taken before filtering, so a filtered list still shows
 * each player's real rank: "Top 10 left-handers" shows 4, 12, 15, ...
 */
export function boardView(board: GenderBoard, view: ViewState): { poolSize: number; shown: RankedPlayer[] } {
  // The JSON is in rating order, so the index is the rating rank.
  // Both activity and minMatches define the ranked pool (matching Streamlit),
  // so default ranks start at #1 with no gaps from 1-4 match players.
  const ranked = board.players
    .filter((p) => p.matches >= view.filters.minMatches && (!view.hideInactive || isActive(p, board.latest_match_date)))
    .map((player, index) => ({ player, ratingRank: index + 1 }));
  const pool = ranked.filter((r) => matchesFilters(r.player, view.filters));
  const sorted = sortPlayers(pool, view.sort, view.dir);
  const shown = view.limit === "all" ? sorted : sorted.slice(0, view.limit);
  return { poolSize: pool.length, shown };
}
