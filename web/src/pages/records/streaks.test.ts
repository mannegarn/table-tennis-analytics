import { describe, expect, it } from "vitest";
import { byEvent, longestStreak } from "./streaks";

describe("byEvent", () => {
  it("keeps the order, also when an event comes back later", () => {
    const matches = ["League", "League", "Cup", "League"].map((event, id) => ({ event, event_sk: event, id }));
    expect(byEvent(matches).map(({ event, matches: own }) => [event, own.map((m) => m.id)])).toEqual([
      ["League", [0, 1]],
      ["Cup", [2]],
      ["League", [3]],
    ]);
    expect(byEvent([])).toEqual([]);
  });
});

describe("longestStreak", () => {
  const points = (results: string) => [...results].map((result, id) => ({ result: result as "W" | "L" | "D", id }));
  const ids = (results: string) => {
    const { wins, end } = longestStreak(points(results));
    return [wins.map(({ id }) => id), end?.id ?? null];
  };

  it("is the most wins in a row, with the match that ended it", () => {
    expect(ids("WLWWWLWW")).toEqual([[2, 3, 4], 5]);
    expect(ids("WWDW")).toEqual([[0, 1], 2]);
  });

  it("has no end while it still runs, and is the first of two as long", () => {
    expect(ids("LWW")).toEqual([[1, 2], null]);
    expect(ids("WWLWW")).toEqual([[0, 1], 2]);
    expect(ids("")).toEqual([[], null]);
  });
});
