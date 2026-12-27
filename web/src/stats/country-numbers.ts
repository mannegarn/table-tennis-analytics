// The sums of one country (pages/ratings/country-summary.ts).

import type { Player } from "@/data/types";

/** With fewer players an average says more about one player than about the country. */
export const MIN_FOR_AVERAGE = 5;
/** Best players in the second average. */
const TOP = 5;

export interface CountryNumbers {
  players: number;
  wins: number;
  losses: number;
  /** Of all their matches together, without draws, as everywhere on the site. Null without a match. */
  winPct: number | null;
  highest: number | null;
  /** The rest is null with fewer than MIN_FOR_AVERAGE players. */
  average: number | null;
  /** Fair between countries: weak players on the list do not pull it down. */
  topAverage: number | null;
  lowest: number | null;
  /** Null too when fewer than MIN_FOR_AVERAGE ages are known. */
  age: { youngest: number; oldest: number; median: number } | null;
  /** Players without a known age. */
  unknownAges: number;
}

const sum = (values: number[]): number => values.reduce((total, value) => total + value, 0);

/** The middle one, or halfway between the middle two. sorted is low to high. */
function median(sorted: number[]): number {
  const middle = sorted.slice(Math.ceil(sorted.length / 2) - 1, Math.floor(sorted.length / 2) + 1);
  return sum(middle) / middle.length;
}

export function countryNumbers(players: Player[]): CountryNumbers {
  const ratings = players.map((p) => p.rating).sort((a, b) => b - a);
  const ages = players.flatMap((p) => (p.age === null ? [] : [p.age])).sort((a, b) => a - b);
  const wins = sum(players.map((p) => p.wins));
  const losses = sum(players.map((p) => p.losses));
  const enough = players.length >= MIN_FOR_AVERAGE;
  const [youngest, oldest] = [ages[0], ages.at(-1)];
  return {
    players: players.length,
    wins,
    losses,
    winPct: wins + losses > 0 ? (100 * wins) / (wins + losses) : null,
    highest: ratings[0] ?? null,
    average: enough ? sum(ratings) / ratings.length : null,
    topAverage: enough ? sum(ratings.slice(0, TOP)) / TOP : null,
    lowest: enough ? (ratings.at(-1) ?? null) : null,
    age:
      ages.length >= MIN_FOR_AVERAGE && youngest !== undefined && oldest !== undefined
        ? { youngest, oldest, median: median(ages) }
        : null,
    unknownAges: players.length - ages.length,
  };
}
