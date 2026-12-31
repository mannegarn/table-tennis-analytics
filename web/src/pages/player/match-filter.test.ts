import { describe, expect, it } from "vitest";
import type { HistoryPoint } from "@/data/types";
import { ANY_MATCH, filterFromQuery, filterMatches, filterToQuery, matchFacts, yearsOf } from "./match-filter";
import { byKind, byLeague, byRound, played } from "./player-record";

const point = (changes: Partial<HistoryPoint>): HistoryPoint => ({
  date: "2026-01-01",
  rating: 1500,
  rd: 80,
  delta: 0,
  result: "W",
  score: "3-0",
  opponent: "Player",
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
});

const points = [
  point({ date: "2024-02-01", round: "F", result: "L" }),
  point({ date: "2025-02-01", round: "SF", kinds: ["left_handers", "choppers"], deuce: [1, 2], table: "DHS" }),
  point({ date: "2025-03-01", league: "ttbl", team: true, round: null }),
  point({ date: "2026-03-01", league: "ttbl", team: true, round: "F", result: "L" }),
  point({ date: "2026-04-01", league: "results_ittf", round: "R64" }),
  point({ date: "2026-04-02", round: "GROUP", result: "D" }),
];

describe("the filter of the match list", () => {
  it("finds as many matches as each line of the win rates says", () => {
    for (const row of byLeague(points)) {
      expect(filterMatches(points, { ...ANY_MATCH, league: row.label }), row.label).toHaveLength(played(row));
    }
    for (const row of byRound(points)) {
      expect(filterMatches(points, { ...ANY_MATCH, round: row.label }), row.label).toHaveLength(played(row));
    }
    const kinds = byKind(points);
    expect(kinds.map((row) => row.label)).toEqual(["Left-handers", "Defenders"]);
    for (const row of kinds) {
      expect(filterMatches(points, { ...ANY_MATCH, kind: row.label }), row.label).toHaveLength(played(row));
    }
    expect(filterMatches(points, { ...ANY_MATCH, kind: "Sets at deuce" })).toEqual([points[1]]);
  });

  it("finds the matches of one series", () => {
    const champions = point({ competition: "WTT Champions" });
    expect(filterMatches([...points, champions], { ...ANY_MATCH, series: "WTT Champions" })).toEqual([champions]);
  });

  it("can mix a competition and a year", () => {
    expect(filterMatches(points, { ...ANY_MATCH, league: "German competitions", year: "2025" })).toEqual([points[2]]);
  });

  it("goes into the address and comes back out of it", () => {
    const filter = {
      league: "WTT + ITTF",
      series: "WTT Feeder",
      round: "Semi-finals",
      kind: "Left-handers",
      table: "DHS",
      year: "2025",
    };
    const params = new URLSearchParams("player=1&order=first&year=2021");
    filterToQuery(params, filter);
    expect(params.get("player")).toBe("1");
    expect(params.get("order")).toBe("first");
    expect(filterFromQuery(`?${params.toString()}`, points)).toEqual(filter);
    filterToQuery(params, ANY_MATCH);
    expect(params.toString()).toBe("player=1&order=first");
  });

  it("ignores what the player never played", () => {
    expect(filterFromQuery("?league=Nowhere", points)).toEqual(ANY_MATCH);
    expect(filterFromQuery("?league=German+competitions&year=2024", points)).toEqual(ANY_MATCH);
  });

  it("has the years with a match, newest first", () => {
    expect(yearsOf([...points, point({ date: null })])).toEqual(["2026", "2025", "2024"]);
  });
});

describe("the facts about some matches", () => {
  it("adds up the rating points and finds the least expected win", () => {
    const upset = point({ expected_win: 0.2, delta: 12.5 });
    const list = [point({ expected_win: 0.4, delta: 5 }), upset, point({ result: "L", expected_win: 0.1, delta: -2 })];
    expect(matchFacts(list)).toEqual({ wins: 2, losses: 1, change: 15.5, surprise: upset });
  });

  it("never calls no change at all a small loss", () => {
    const { change } = matchFacts([0.1, 0.2, -0.3].map((delta) => point({ delta })));
    expect(Object.is(change, 0)).toBe(true);
    expect(Object.is(matchFacts([-0.1, -0.2, 0.3].map((delta) => point({ delta }))).change, 0)).toBe(true);
  });

  it("has no surprise when the player was the favourite in every win", () => {
    expect(matchFacts([point({ expected_win: 0.8 })]).surprise).toBeNull();
  });
});
