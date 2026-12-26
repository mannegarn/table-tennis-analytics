// Counts of finals won and lost, from the list in finals.json.

import type { Final } from "@/data/types";

export interface Tally {
  player_sk: string;
  won: number;
  played: number;
}

/** The finals of one player, in the same order. */
export function finalsOf(finals: Final[], playerSk: string): Final[] {
  return finals.filter((final) => final.winner === playerSk || final.loser === playerSk);
}

/** Everyone with a final. Most won first; with as many won, the one who needed fewer finals. */
export function mostWon(finals: Final[]): Tally[] {
  const tallies = new Map<string, Tally>();
  const add = (player_sk: string, won: number): void => {
    const tally = tallies.get(player_sk) ?? { player_sk, won: 0, played: 0 };
    tally.won += won;
    tally.played += 1;
    tallies.set(player_sk, tally);
  };
  for (const { winner, loser } of finals) {
    add(winner, 1);
    add(loser, 0);
  }
  return [...tallies.values()].sort((a, b) => b.won - a.won || a.played - b.played);
}

/** Finals in groups of one year, in the order they come in. */
export function byYear(finals: Final[]): [year: string, finals: Final[]][] {
  const years = new Map<string, Final[]>();
  for (const final of finals) {
    const year = final.date.slice(0, 4);
    years.set(year, [...(years.get(year) ?? []), final]);
  }
  return [...years];
}
