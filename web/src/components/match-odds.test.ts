import { describe, expect, it } from "vitest";
import { oddsText } from "./match-odds";

describe("oddsText", () => {
  it("has both ratings and the chance of the first player", () => {
    expect(oddsText({ before: [2449, 2391], chance: 0.62 })).toBe("2,449 v 2,391 · 62% to win");
  });

  it("leaves out what is not there", () => {
    expect(oddsText({ before: [2449, 2391] })).toBe("2,449 v 2,391");
    expect(oddsText({ before: [2449, 2391], chance: null })).toBe("2,449 v 2,391");
    expect(oddsText({})).toBe("");
  });

  it("shows a chance of 0", () => {
    expect(oddsText({ before: [1200, 2700], chance: 0.001 })).toBe("1,200 v 2,700 · 0% to win");
  });
});
