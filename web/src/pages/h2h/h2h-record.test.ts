import { describe, expect, it } from "vitest";
import type { HistoryPoint } from "@/data/types";
import { headToHead } from "./h2h-record";

function point(over: Partial<HistoryPoint>): HistoryPoint {
  return {
    date: "2025-01-01",
    rating: 1600,
    rd: 60,
    delta: 0,
    result: "W",
    score: "3-1",
    opponent: "Player B",
    opponent_org: "GER",
    opponent_sk: "B",
    event: "WTT Contender",
    event_sk: "1",
    league: "wtt",
    competition: "WTT Feeder",
    team: false,
    round: "R16",
    expected_win: 0.5,
    match_rd: 80,
    before: [1500, 1500],
    ...over,
  };
}

describe("head-to-head record", () => {
  // Same chances as KUAI Man vs Satsuki ODO, where KUAI Man won all 5.
  const chances = [0.2751, 0.3665, 0.4849, 0.6231, 0.6372];

  it("counts wins and expected wins from A's history", () => {
    const history = [
      ...chances.map((c, i) => point({ date: `2025-0${i + 1}-01`, expected_win: c })),
      point({ opponent_sk: "C", result: "L", expected_win: 0.9 }),
    ];
    const record = headToHead(history, "B");
    expect(record.winsA).toBe(5);
    expect(record.winsB).toBe(0);
    expect(record.draws).toBe(0);
    expect(record.expectedA).toBeCloseTo(2.3868, 10);
    expect(record.expectedB).toBeCloseTo(5 - 2.3868, 10);
    expect(record.matches).toHaveLength(5);
  });

  it("lists the newest match first, seen from A's side", () => {
    const history = [
      point({ date: "2024-03-01", result: "L", score: "1-4", event: "Old", expected_win: 0.4 }),
      point({ date: "2025-06-01", result: "W", score: "4-2", event: "New", expected_win: 0.55 }),
    ];
    const record = headToHead(history, "B");
    expect(record.matches.map((m) => m.event)).toEqual(["New", "Old"]);
    expect(record.matches[0]).toMatchObject({ result: "W", score: "4-2", chanceA: 0.55 });
    expect(record.winsA).toBe(1);
    expect(record.winsB).toBe(1);
  });

  it("lists draws but leaves them out of expected wins", () => {
    const history = [point({ result: "W", expected_win: 0.6 }), point({ result: "D", score: null, expected_win: 0.7 })];
    const record = headToHead(history, "B");
    expect(record.draws).toBe(1);
    expect(record.matches).toHaveLength(2);
    expect(record.expectedA).toBeCloseTo(0.6, 10);
    expect(record.expectedB).toBeCloseTo(0.4, 10);
  });

  it("gives no expected wins when a chance is missing or nothing was decided", () => {
    expect(headToHead([point({ expected_win: null })], "B").expectedA).toBeNull();
    expect(headToHead([point({ result: "D" })], "B").expectedA).toBeNull();
    const never = headToHead([point({ opponent_sk: "C" })], "B");
    expect(never.matches).toEqual([]);
    expect(never.expectedA).toBeNull();
    expect(never.expectedB).toBeNull();
  });
});
