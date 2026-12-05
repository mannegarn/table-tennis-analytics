import { describe, expect, it } from "vitest";

import { winChance } from "./glicko";

// Expected values come from app/lib/glicko.py `glicko2_win_probability`.
describe("Glicko-2 win chance", () => {
  it("matches the Python function", () => {
    expect(winChance(1800, 50, 1600, 60)).toBeCloseTo(0.7535199596374965, 12);
    expect(winChance(2100, 40, 1500, 300)).toBeCloseTo(0.92350246028354, 12);
    expect(winChance(1550, 80, 1500, 80)).toBeCloseTo(0.5673113610783279, 12);
  });

  it("gives 50% for equal ratings, whatever the RDs", () => {
    expect(winChance(1500, 350, 1500, 350)).toBe(0.5);
    expect(winChance(1700, 30, 1700, 200)).toBe(0.5);
  });

  it("adds up to 1 for both players", () => {
    expect(winChance(1600, 60, 1800, 50)).toBeCloseTo(0.24648004036250346, 12);
    expect(winChance(1800, 50, 1600, 60) + winChance(1600, 60, 1800, 50)).toBeCloseTo(1, 12);
  });

  it("moves towards 50% when the ratings are less sure", () => {
    const sure = winChance(1800, 40, 1600, 40);
    const unsure = winChance(1800, 300, 1600, 300);
    expect(sure).toBeGreaterThan(unsure);
    expect(unsure).toBeGreaterThan(0.5);
  });
});
