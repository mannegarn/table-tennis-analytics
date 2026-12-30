// The order of the lists of one year. The export has one line per player, with all their numbers.

import { hasDrop, hasRise } from "@/components/fact-rows";
import type { YearPlayer } from "@/data/types";

/** Matches without a winner do not count. */
export const winShare = ({ wins, losses }: YearPlayer): number => wins / (wins + losses || 1);

/** With a rating that was sure before the first match of the year. */
export type RatedPlayer = YearPlayer & { before: number; after: number };
const isRated = (player: YearPlayer): player is RatedPlayer =>
  player.before !== undefined && player.after !== undefined;
const change = ({ before, after }: RatedPlayer): number => after - before;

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

export const biggestRises = (players: readonly YearPlayer[]): RatedPlayer[] =>
  sorted(players.filter(isRated).filter(hasRise), (a, b) => change(b) - change(a));

export const biggestDrops = (players: readonly YearPlayer[]): RatedPlayer[] =>
  sorted(players.filter(isRated).filter(hasDrop), (a, b) => change(a) - change(b));
