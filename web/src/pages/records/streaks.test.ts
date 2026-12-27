import { describe, expect, it } from "vitest";
import { byEvent } from "./streaks";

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
