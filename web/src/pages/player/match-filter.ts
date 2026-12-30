// Which of a player's matches the list shows: those of one league, one tournament series, one round, one kind (such
// as against left-handers), one table brand, one year, or a mix. It is kept in the address bar: ?player=...&league=Bundesliga&year=2025
// Pure functions, tested in match-filter.test.ts.

import type { HistoryPoint } from "@/data/types";
import { leagueOf } from "@/stats/leagues";
import { kindNames } from "@/stats/match-kinds";
import { highlights, roundGroup } from "./player-record";

/** Null means any. The values are the words on the page. */
export interface MatchFilter {
  league: string | null;
  /** A tournament series: "WTT Champions". The lists on the Events page open with it. */
  series: string | null;
  round: string | null;
  /** Who the opponent is, or what sort of match: "Left-handers", "Deciding sets". */
  kind: string | null;
  /** The brand of the table: "DHS". */
  table: string | null;
  year: string | null;
}

export const ANY_MATCH: Readonly<MatchFilter> = {
  league: null,
  series: null,
  round: null,
  kind: null,
  table: null,
  year: null,
};

const yearOf = (point: HistoryPoint): string | null => point.date?.slice(0, 4) ?? null;
/** Does a match have this value? It can be of more than one kind. */
const HAS: Record<keyof MatchFilter, (point: HistoryPoint, value: string) => boolean> = {
  league: (point, value) => leagueOf(point.league).name === value,
  series: (point, value) => point.competition === value,
  round: (point, value) => roundGroup(point) === value,
  kind: (point, value) => kindNames(point).includes(value),
  table: (point, value) => point.table === value,
  year: (point, value) => yearOf(point) === value,
};
const KEYS = Object.keys(HAS) as (keyof MatchFilter)[];

export const isFiltered = (filter: MatchFilter): boolean => KEYS.some((key) => filter[key] !== null);

export function filterMatches(points: HistoryPoint[], filter: MatchFilter): HistoryPoint[] {
  return points.filter((point) =>
    KEYS.every((key) => {
      const value = filter[key];
      return value === null || HAS[key](point, value);
    }),
  );
}

/** The years with a match, newest first. */
export function yearsOf(points: HistoryPoint[]): string[] {
  const years = new Set(points.map(yearOf).filter((year) => year !== null));
  return [...years].sort().reverse();
}

/** Read the filter from the address bar. A mix without a match, e.g. from a mistyped address, counts as none. */
export function filterFromQuery(search: string, points: HistoryPoint[]): MatchFilter {
  const params = new URLSearchParams(search);
  const filter: MatchFilter = {
    league: params.get("league"),
    series: params.get("series"),
    round: params.get("round"),
    kind: params.get("kind"),
    table: params.get("table"),
    year: params.get("year"),
  };
  return filterMatches(points, filter).length > 0 ? filter : { ...ANY_MATCH };
}

/** Write the filter into an address. The rest of the address stays. */
export function filterToQuery(params: URLSearchParams, filter: MatchFilter): void {
  for (const key of KEYS) {
    const value = filter[key];
    if (value === null) params.delete(key);
    else params.set(key, value);
  }
}

/** What stands out in these matches. */
export interface MatchFacts {
  wins: number;
  losses: number;
  /** Rating points won and lost in them together, with one decimal. */
  change: number;
  /** By the same rule as on the stand-out cards. Null when every win was expected. */
  surprise: HistoryPoint | null;
}

export function matchFacts(points: HistoryPoint[]): MatchFacts {
  return {
    wins: points.filter((p) => p.result === "W").length,
    losses: points.filter((p) => p.result === "L").length,
    // Rounded, because 0.1 + 0.2 - 0.3 is not quite 0: it would show as a red "−0.0". || 0 drops the sign of -0.
    change: Math.round(points.reduce((sum, p) => sum + p.delta, 0) * 10) / 10 || 0,
    surprise: highlights(points).upsetWin,
  };
}
