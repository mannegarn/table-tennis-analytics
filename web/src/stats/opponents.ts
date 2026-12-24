// Everyone a player met, from that player's history file.
// Used by the player page and by head to head.

import type { HistoryPoint } from "@/data/types";

/** Everything against one opponent. */
export interface Opponent {
  sk: string;
  name: string;
  /** All matches, also those with no winner recorded. */
  matches: number;
  wins: number;
  losses: number;
  /** Wins Glicko-2 expected, from the chance before each match. Null if a chance is missing. */
  expected: number | null;
  /** The chances behind `expected`. */
  chances: number[];
  /** Position of their latest match in the history. Higher is more recent. */
  latest: number;
}

export function opponents(points: HistoryPoint[]): Opponent[] {
  const bySk = new Map<string, Opponent>();
  points.forEach((point, index) => {
    let entry = bySk.get(point.opponent_sk);
    if (!entry) {
      entry = {
        sk: point.opponent_sk,
        name: point.opponent,
        matches: 0,
        wins: 0,
        losses: 0,
        expected: 0,
        chances: [],
        latest: index,
      };
      bySk.set(point.opponent_sk, entry);
    }
    entry.matches += 1;
    entry.latest = index;
    if (point.result === "D") return; // No winner: left out of the sums.
    if (point.result === "W") entry.wins += 1;
    else entry.losses += 1;
    if (point.expected_win === null || entry.expected === null) {
      entry.expected = null;
    } else {
      entry.expected += point.expected_win;
      entry.chances.push(point.expected_win);
    }
  });
  return [...bySk.values()];
}

/**
 * Opponents with the most matches, wins or losses. Only those met at least
 * twice, unless fewest says else. Ties: the more one-sided record first, then
 * the latest meeting.
 */
export function topOpponents(
  list: Opponent[],
  by: "matches" | "wins" | "losses",
  count: number,
  fewest = 2,
): Opponent[] {
  const against = (o: Opponent): number => (by === "wins" ? o.losses : by === "losses" ? o.wins : 0);
  return list
    .filter((o) => o.matches >= fewest && o[by] > 0)
    .sort((a, b) => b[by] - a[by] || against(a) - against(b) || b.latest - a.latest)
    .slice(0, count);
}
