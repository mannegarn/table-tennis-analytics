// The order of the lists of players in a period (a year, the last 30 days), an event or a series. The export has
// one line per player with all their numbers, so a list and its opposite always come from the same players.

/** The matches of one player there. */
export interface Counts {
  matches: number;
  wins: number;
  losses: number;
}

/** Matches without a winner do not count. */
export const winShare = ({ wins, losses }: Counts): number => wins / (wins + losses || 1);

const sorted = <T>(players: readonly T[], compare: (a: T, b: T) => number): T[] => [...players].sort(compare);

/** With as many wins, fewer losses is better. */
export const mostWins = <T extends Counts>(players: readonly T[]): T[] =>
  sorted(players, (a, b) => b.wins - a.wins || a.losses - b.losses);

export const mostMatches = <T extends Counts>(players: readonly T[]): T[] =>
  sorted(players, (a, b) => b.matches - a.matches || b.wins - a.wins);

/** For a tournament series: who came back most often. */
export const mostEvents = <T extends Counts & { events: number }>(players: readonly T[]): T[] =>
  sorted(players, (a, b) => b.events - a.events || b.wins - a.wins);

export const bestRates = <T extends Counts>(players: readonly T[]): T[] =>
  sorted(
    players.filter(({ wins, losses }) => wins + losses > 0),
    (a, b) => winShare(b) - winShare(a) || b.wins - a.wins,
  );

/** With a rating that was sure before the first match of the period. */
export type Rated<T> = T & { before: number; after: number };
export const ratedOnly = <T extends { before?: number | undefined; after?: number | undefined }>(
  players: readonly T[],
): Rated<T>[] => players.filter((p): p is Rated<T> => p.before !== undefined && p.after !== undefined);

/** How far the rating of a player moved. */
export interface ChangeOf<T> {
  /** For the order. */
  exact: (item: T) => number;
  /** As on the page. Someone who shows as 0 is on neither list. */
  shown: (item: T) => number;
}

export const biggestRises = <T>(items: readonly T[], { exact, shown }: ChangeOf<T>): T[] =>
  sorted(
    items.filter((item) => shown(item) > 0),
    (a, b) => exact(b) - exact(a),
  );

export const biggestDrops = <T>(items: readonly T[], { exact, shown }: ChangeOf<T>): T[] =>
  sorted(
    items.filter((item) => shown(item) < 0),
    (a, b) => exact(a) - exact(b),
  );
