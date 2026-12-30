// The order of the competitions on the Leagues page. Pure functions, so they can be tested.

import type { LeagueStrength } from "@/data/types";
import { formatWhole } from "@/lib/format";

interface Sort {
  /** Short, so all three buttons fit on a phone. */
  label: string;
  /** How the order reads in words. */
  order: string;
}

/** Each key is the field to sort by, highest first. */
export const SORTS = {
  match_average: { label: "Matches", order: "strongest matches first" },
  average: { label: "Average", order: "highest average first" },
  highest: { label: "Best", order: "highest first" },
} satisfies Partial<Record<keyof LeagueStrength, Sort>>;
export type SortKey = keyof typeof SORTS;
export const SORT_KEYS = Object.keys(SORTS) as SortKey[];

export function sortLeagues(rows: readonly LeagueStrength[], key: SortKey): LeagueStrength[] {
  return [...rows].sort((a, b) => b[key] - a[key]);
}

/** "184 of 185 matches": how many had two sure ratings. "21 matches" if all of them did. */
export function matchesText({ matches, played }: Pick<LeagueStrength, "matches" | "played">): string {
  const all = formatWhole(played);
  return matches === played ? `${all} matches` : `${formatWhole(matches)} of ${all} matches`;
}
