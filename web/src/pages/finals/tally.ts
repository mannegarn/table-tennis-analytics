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

/** Everyone with a final. */
function tallies(finals: Final[]): Tally[] {
  const found = new Map<string, Tally>();
  const add = (player_sk: string, won: number): void => {
    const tally = found.get(player_sk) ?? { player_sk, won: 0, played: 0 };
    tally.won += won;
    tally.played += 1;
    found.set(player_sk, tally);
  };
  for (const { winner, loser } of finals) {
    add(winner, 1);
    add(loser, 0);
  }
  return [...found.values()];
}

/** Everyone with a final. Most won first; with as many won, the one who needed fewer finals. */
export const mostWon = (finals: Final[]): Tally[] =>
  tallies(finals).sort((a, b) => b.won - a.won || a.played - b.played);

const lost = ({ played, won }: Tally): number => played - won;
/** Everyone who lost a final. Most lost first; with as many lost, the one who won fewer. */
export const mostLost = (finals: Final[]): Tally[] =>
  tallies(finals)
    .filter((tally) => lost(tally) > 0)
    .sort((a, b) => lost(b) - lost(a) || a.won - b.won);

/** Finals in groups of one year, in the order they come in. */
export function byYear(finals: Final[]): [year: string, finals: Final[]][] {
  const years = new Map<string, Final[]>();
  for (const final of finals) {
    const year = final.date.slice(0, 4);
    years.set(year, [...(years.get(year) ?? []), final]);
  }
  return [...years];
}
