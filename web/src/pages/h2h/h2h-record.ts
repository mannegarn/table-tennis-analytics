// Head-to-head record of two players, built from player A's history file.
// A's file lists every rated match A played, so the matches against B are all there.

import type { HistoryPoint } from "@/data/types";

/** One match between A and B, seen from A's side. */
export interface H2HMatch {
  date: string | null;
  event: string;
  round: string | null;
  /** Games, A's first, e.g. "4-2". null when the source has no score. */
  score: string | null;
  /** The points of every set, A's first. */
  sets: string | null;
  result: "W" | "L" | "D";
  /** A's win chance from Glicko-2 just before this match. */
  chanceA: number | null;
  /** The ratings before the match, A's first. */
  before: HistoryPoint["before"];
}

export interface H2HRecord {
  /** Newest match first. */
  matches: H2HMatch[];
  winsA: number;
  winsB: number;
  draws: number;
  /**
   * Wins Glicko-2 expected for A and B, the sum of the pre-match chances.
   * Draws are left out, so expectedA + expectedB = winsA + winsB.
   * null when there are no decided matches or a chance is missing.
   */
  expectedA: number | null;
  expectedB: number | null;
}

export function headToHead(pointsA: HistoryPoint[], skB: string): H2HRecord {
  const against = pointsA.filter((p) => p.opponent_sk === skB);

  let winsA = 0;
  let winsB = 0;
  let draws = 0;
  let expectedA: number | null = 0;
  for (const point of against) {
    if (point.result === "D") {
      draws += 1;
      continue;
    }
    if (point.result === "W") winsA += 1;
    else winsB += 1;
    expectedA = point.expected_win === null || expectedA === null ? null : expectedA + point.expected_win;
  }

  const decided = winsA + winsB;
  if (decided === 0) expectedA = null;
  const expectedB = expectedA === null ? null : decided - expectedA;

  // History files are oldest first; the list shows the newest first.
  const matches = against
    .map(
      (p): H2HMatch => ({
        date: p.date,
        event: p.event,
        round: p.round,
        score: p.score,
        sets: p.sets ?? null,
        result: p.result,
        chanceA: p.expected_win,
        before: p.before,
      }),
    )
    .reverse();

  return { matches, winsA, winsB, draws, expectedA, expectedB };
}
