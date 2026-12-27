// Which players a board shows, and in what order. Pure functions with no
// page code, so they can be tested (board-view.test.ts).
//
// The pipeline for each board: keep eligible players (active if asked, and
// at least minMatches) and give them their rating rank, then filter, then
// sort, then cut to Top N.

import type { GenderBoard, Player } from "@/data/types";
import { DEFAULT_MIN_MATCHES, isActive } from "@/stats/players";

// The choices on the page. The buttons and the address bar both read these lists,
// so a new choice is added here and nowhere else.

export const LIMITS = [10, 20, 50, 100, "all"] as const;
export type Limit = (typeof LIMITS)[number];

/** Which boards are on screen: both side by side, or just one. */
export const SHOWS = ["both", "men", "women"] as const;
export type BoardShow = (typeof SHOWS)[number];

export type SortDir = "asc" | "desc";

interface Sort {
  label: string;
  /** The order it starts in: youngest first for age, highest first otherwise. */
  first: SortDir;
  /** How each order reads in words. */
  desc: string;
  asc: string;
}

/** Each key is the field of Player to sort by. */
export const SORTS = {
  rating: { label: "Rating", first: "desc", desc: "highest rated first", asc: "lowest rated first" },
  peak_rating: { label: "Peak", first: "desc", desc: "highest peak first", asc: "lowest peak first" },
  win_pct: { label: "Win %", first: "desc", desc: "highest win % first", asc: "lowest win % first" },
  matches: { label: "Matches", first: "desc", desc: "most matches first", asc: "fewest matches first" },
  age: { label: "Age", first: "asc", desc: "oldest first", asc: "youngest first" },
  trend: { label: "Form", first: "desc", desc: "biggest risers first", asc: "biggest fallers first" },
} satisfies Partial<Record<keyof Player, Sort>>;
export type SortKey = keyof typeof SORTS;
export const SORT_KEYS = Object.keys(SORTS) as SortKey[];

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
  /** The highest ± allowed, as shown on the row, or null for any. */
  maxRd: number | null;
}

export interface ViewState {
  show: BoardShow;
  limit: Limit;
  hideInactive: boolean;
  sort: SortKey;
  dir: SortDir;
  filters: Filters;
  /** The list as it stood at the end of this month, e.g. "2024-05". Null is today. */
  month: string | null;
}

/** The filters that are a list of picked values. */
const LIST_FILTERS = ["styles", "hands", "grips", "continents", "orgs"] as const;

/** Drop values nobody has, e.g. from a mistyped address. No button could switch them off. */
export function dropUnknown(
  filters: Filters,
  options: Readonly<Record<(typeof LIST_FILTERS)[number], readonly { value: string }[]>>,
): void {
  for (const key of LIST_FILTERS) {
    filters[key] = filters[key].filter((value) => options[key].some((option) => option.value === value));
  }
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
    maxRd: null,
  };
}

/**
 * The view as the lists can show it. A past month has no ages, so there an age filter and the
 * order by age wait: they stay in the view (and in the address) and are back with today.
 */
export function shownView(view: ViewState): ViewState {
  if (view.month === null) return view;
  const filters = { ...view.filters, ageMin: null, ageMax: null };
  if (view.sort !== "age") return { ...view, filters };
  return { ...view, filters, sort: "rating", dir: SORTS.rating.first };
}

/** True for the normal order: rating, highest first. */
export function isRatingOrder(view: ViewState): boolean {
  return view.sort === "rating" && view.dir === "desc";
}

/** How many filters are on, for the badge on the Filters button. */
export function activeFilterCount(f: Filters): number {
  const lists = [f.styles, f.hands, f.grips, f.continents, f.orgs].filter((l) => l.length > 0).length;
  const age = f.ageMin !== null || f.ageMax !== null ? 1 : 0;
  return lists + age + (f.minMatches !== DEFAULT_MIN_MATCHES ? 1 : 0) + (f.maxRd !== null ? 1 : 0);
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
  // As the row shows it: a player with ±80 on their row passes "± 80 or less".
  if (f.maxRd !== null && Math.round(p.rd) > f.maxRd) return false;
  return p.matches >= f.minMatches;
}

/** A player as shown, with their rating rank in the shown pool. */
export interface RankedPlayer {
  player: Player;
  /** 1 = highest rated in the pool, whatever the sort order is. */
  ratingRank: number;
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
 * The players a board shows. pool has everyone who passes the filters (before
 * Top N), for the "20 of 120" text and the country summary.
 *
 * The rating rank is taken before filtering, so a filtered list still shows
 * each player's real rank: "Top 10 left-handers" shows 4, 12, 15, ...
 */
export function boardView(board: GenderBoard, view: ViewState): { pool: Player[]; shown: RankedPlayer[] } {
  // The JSON is in rating order, so the index is the rating rank.
  // Both activity and minMatches define the ranked pool (matching Streamlit),
  // so default ranks start at #1 with no gaps from 1-4 match players.
  const ranked = board.players
    .filter((p) => p.matches >= view.filters.minMatches && (!view.hideInactive || isActive(p, board.latest_match_date)))
    .map((player, index) => ({ player, ratingRank: index + 1 }));
  const pool = ranked.filter((r) => matchesFilters(r.player, view.filters));
  const sorted = sortPlayers(pool, view.sort, view.dir);
  const shown = view.limit === "all" ? sorted : sorted.slice(0, view.limit);
  return { pool: pool.map((r) => r.player), shown };
}
