// The countries on the Countries page and their order. Pure functions, so they can be tested.
// It counts the same players as the usual lists on the Ratings page: active, with 5+ matches.

import type { Gender, PlayerEntry } from "@/data/types";
import { titleCase } from "@/lib/format";
import { countryNumbers } from "@/stats/country-numbers";

export interface CountryRow {
  /** Organisation code, e.g. "JPN". */
  org: string;
  name: string;
  flag_url: string | null;
  players: number;
  best: string;
  topAverage: number;
  average: number;
  lowest: number;
  highest: number;
}

interface Sort {
  label: string;
  /** How the order reads in words. */
  order: string;
}

/** Each key is the field to sort by, highest first. */
export const SORTS = {
  topAverage: { label: "Top 5", order: "best top 5 first" },
  average: { label: "Average player", order: "highest average player first" },
  players: { label: "Players", order: "most players first" },
} satisfies Partial<Record<keyof CountryRow, Sort>>;
export type SortKey = keyof typeof SORTS;
export const SORT_KEYS = Object.keys(SORTS) as SortKey[];

/** Countries with enough players for an average, and how many have fewer. entries is in rating order. */
export function countryRows(entries: readonly PlayerEntry[], gender: Gender): { rows: CountryRow[]; small: number } {
  const byOrg = new Map<string, PlayerEntry[]>();
  for (const player of entries) {
    if (player.gender !== gender || player.defaultRank == null || !player.org) continue;
    const known = byOrg.get(player.org);
    if (known) known.push(player);
    else byOrg.set(player.org, [player]);
  }
  const rows = [...byOrg].flatMap(([org, players]): CountryRow[] => {
    const [best] = players;
    const { average, topAverage, lowest, highest } = countryNumbers(players);
    if (!best || average === null || topAverage === null || lowest === null || highest === null) return [];
    const { country, flag_url, name } = best;
    return [
      {
        org,
        name: titleCase(country),
        flag_url,
        players: players.length,
        best: name,
        topAverage,
        average,
        lowest,
        highest,
      },
    ];
  });
  return { rows, small: byOrg.size - rows.length };
}

/** With the same number, the better top 5 is first. */
export function sortCountries(rows: readonly CountryRow[], key: SortKey): CountryRow[] {
  return [...rows].sort((a, b) => b[key] - a[key] || b.topAverage - a.topAverage);
}
