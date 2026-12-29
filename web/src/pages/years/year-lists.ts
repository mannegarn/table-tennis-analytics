// The order of the lists of one year. The export has one line per player, with all their numbers.

import { hasRise } from "@/components/fact-rows";
import type { YearPlayer } from "@/data/types";

/** Matches without a winner do not count. */
export const winShare = ({ wins, losses }: YearPlayer): number => wins / (wins + losses || 1);

/** A rating that went up, from a sure one before the first match of the year. */
export type Riser = YearPlayer & { before: number; after: number };
const isRiser = (player: YearPlayer): player is Riser => player.before !== undefined && player.after !== undefined;

const sorted = <T>(players: readonly T[], compare: (a: T, b: T) => number): T[] => [...players].sort(compare);

/** With as many wins, fewer losses is better. */
export const mostWins = (players: readonly YearPlayer[]): YearPlayer[] =>
  sorted(players, (a, b) => b.wins - a.wins || a.losses - b.losses);

export const mostMatches = (players: readonly YearPlayer[]): YearPlayer[] =>
  sorted(players, (a, b) => b.matches - a.matches || b.wins - a.wins);

export const bestRates = (players: readonly YearPlayer[]): YearPlayer[] =>
  sorted(
    players.filter(({ wins, losses }) => wins + losses > 0),
    (a, b) => winShare(b) - winShare(a) || b.wins - a.wins,
  );

export const biggestRises = (players: readonly YearPlayer[]): Riser[] =>
  sorted(players.filter(isRiser).filter(hasRise), (a, b) => b.after - b.before - (a.after - a.before));
