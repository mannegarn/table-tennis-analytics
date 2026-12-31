// Which players a board shows, and in what order. Pure functions with no
// page code, so they can be tested (board-view.test.ts).
//
// The pipeline for each board: keep eligible players (active if asked, and
// at least minMatches) and give them their rating rank, then filter, then
// sort.

import type { GenderBoard, Player } from "@/data/types";
import { type Filters, matchesFilters } from "@/stats/player-filters";
import { isActive, type Show } from "@/stats/players";

// The choices on the page. The buttons and the address bar both read these lists,
// so a new choice is added here and nowhere else.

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

export interface ViewState {
  show: Show;
  hideInactive: boolean;
  sort: SortKey;
  dir: SortDir;
  filters: Filters;
  /** The list as it stood at the end of this month, e.g. "2024-05". Null is today. */
  month: string | null;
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
 * The players a board shows: everyone who passes the filters, in the chosen order.
 *
 * The rating rank is taken before filtering, so a filtered list still shows
 * each player's real rank: the left-handers are number 4, 12, 15, ...
 */
export function boardView(board: GenderBoard, view: ViewState): RankedPlayer[] {
  // The JSON is in rating order, so the index is the rating rank.
  // Both activity and minMatches define the ranked pool (matching Streamlit),
  // so default ranks start at #1 with no gaps from 1-4 match players.
  const ranked = board.players
    .filter((p) => p.matches >= view.filters.minMatches && (!view.hideInactive || isActive(p, board.latest_match_date)))
    .map((player, index) => ({ player, ratingRank: index + 1 }));
  const pool = ranked.filter((r) => matchesFilters(r.player, view.filters));
  return sortPlayers(pool, view.sort, view.dir);
}
