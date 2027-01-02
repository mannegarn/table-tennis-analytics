// The filters of the lists with players: style, hand, grip, country, age and so on. The menu for them is
// components/filter-sheet.ts. Ratings uses them (pages/ratings/view/board-view.ts), and every list of
// list-tabs.ts that says which players its lines are about (components/player-filter.ts).
// Pure functions, tested in player-filters.test.ts and pages/ratings/view/.

import type { Player } from "@/data/types";
import { DEFAULT_MIN_MATCHES } from "./players";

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
  /** Fewest rated matches. What is usual depends on the page: 5 on Ratings, 1 on the lists of Stats. */
  minMatches: number;
  /** Lowest match-rating allowed (rounded whole number), or null for any. */
  minRating: number | null;
  /** The highest ± allowed, as shown on the row, or null for any. */
  maxRd: number | null;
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

/** Everyone. usualMin: the fewest matches a page starts with. */
export function noFilters(usualMin = DEFAULT_MIN_MATCHES): Filters {
  return {
    styles: [],
    hands: [],
    grips: [],
    continents: [],
    orgs: [],
    ageMin: null,
    ageMax: null,
    minMatches: usualMin,
    minRating: null,
    maxRd: null,
  };
}

/** How many filters are on, for the badge on the Filters button. */
export function activeFilterCount(f: Filters, usualMin = DEFAULT_MIN_MATCHES): number {
  const lists = [f.styles, f.hands, f.grips, f.continents, f.orgs].filter((l) => l.length > 0).length;
  const age = f.ageMin !== null || f.ageMax !== null ? 1 : 0;
  const rating = f.minRating !== null ? 1 : 0;
  return lists + age + rating + (f.minMatches !== usualMin ? 1 : 0) + (f.maxRd !== null ? 1 : 0);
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
  if (f.minRating !== null && Math.round(p.rating) < f.minRating) return false;
  return p.matches >= f.minMatches;
}

// ---------- In the address ----------
// Example: ?hand=Left&org=JPN,CHN&age=18-25&min=20&rating=2000&rd=80

const LIST_KEYS = { styles: "style", hands: "hand", grips: "grip", continents: "cont", orgs: "org" } as const;

/** Writes the filters that are on, and takes away those that are off. */
export function filtersToQuery(q: URLSearchParams, f: Filters, usualMin = DEFAULT_MIN_MATCHES): void {
  const set = (key: string, value: string | null): void => (value === null ? q.delete(key) : q.set(key, value));
  for (const key of LIST_FILTERS) set(LIST_KEYS[key], f[key].length > 0 ? f[key].join(",") : null);
  set("age", f.ageMin === null && f.ageMax === null ? null : `${f.ageMin ?? ""}-${f.ageMax ?? ""}`);
  set("min", f.minMatches === usualMin ? null : String(f.minMatches));
  set("rating", f.minRating === null ? null : String(f.minRating));
  set("rd", f.maxRd === null ? null : String(f.maxRd));
}

/** Anything unknown or broken is ignored. */
export function filtersFromQuery(q: URLSearchParams, usualMin = DEFAULT_MIN_MATCHES): Filters {
  const f = noFilters(usualMin);
  for (const key of LIST_FILTERS) {
    const values = (q.get(LIST_KEYS[key]) ?? "").split(",").map((value) => value.trim());
    f[key] = values.filter((value) => value.length > 0);
  }
  const age = q.get("age")?.match(/^(\d*)-(\d*)$/);
  if (age) {
    const [low, high] = [age[1] ? Number(age[1]) : null, age[2] ? Number(age[2]) : null];
    if (low === null || high === null || low <= high) [f.ageMin, f.ageMax] = [low, high];
  }
  const min = Number(q.get("min"));
  if (Number.isInteger(min) && min >= 1) f.minMatches = min;
  const rating = Number(q.get("rating"));
  if (Number.isInteger(rating) && rating >= 1) f.minRating = rating;
  const rd = Number(q.get("rd"));
  if (Number.isInteger(rd) && rd >= 1) f.maxRd = rd;
  return f;
}
