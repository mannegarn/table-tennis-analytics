import { describe, expect, it } from "vitest";
import type { HistoryPoint } from "@/data/types";
import { opponents, topOpponents } from "./opponents";

function point(changes: Partial<HistoryPoint>): HistoryPoint {
  return {
    date: "2026-01-01",
    rating: 1500,
    rd: 80,
    delta: 0,
    result: "W",
    score: "3-0",
    opponent: `Player ${changes.opponent_sk ?? "x"}`,
    opponent_org: null,
    opponent_sk: "x",
    event: "Event",
    event_sk: "1",
    league: "wtt",
    competition: "WTT Feeder",
    team: false,
    round: "R32",
    expected_win: 0.5,
    match_rd: 80,
    before: [1500, 1500],
    ...changes,
  };
}

/** Several matches against one opponent, e.g. series("a", "WWL", 0.5). */
function series(sk: string, results: string, chance: number): HistoryPoint[] {
  return [...results].map((r) => point({ opponent_sk: sk, result: r as HistoryPoint["result"], expected_win: chance }));
}

describe("topOpponents", () => {
  const list = opponents([
    ...series("often", "WLWL", 0.5),
    ...series("easy", "WW", 0.5),
    ...series("hard", "LLL", 0.5),
    ...series("once", "W", 0.5),
  ]);

  it("ranks by matches, wins or losses, and skips opponents met once", () => {
    expect(topOpponents(list, "matches", 5).map((o) => o.sk)).toEqual(["often", "hard", "easy"]);
    // Two wins each: the one with no losses comes first.
    expect(topOpponents(list, "wins", 5).map((o) => o.sk)).toEqual(["easy", "often"]);
    expect(topOpponents(list, "losses", 1).map((o) => o.sk)).toEqual(["hard"]);
  });

  it("can include opponents met once", () => {
    expect(topOpponents(list, "matches", 5, 1).map((o) => o.sk)).toEqual(["often", "hard", "easy", "once"]);
  });

  it("counts a match with no winner as a match only", () => {
    const [rival] = opponents(series("d", "WD", 0.4));
    expect(rival).toMatchObject({ matches: 2, wins: 1, losses: 0, expected: 0.4 });
  });
});
