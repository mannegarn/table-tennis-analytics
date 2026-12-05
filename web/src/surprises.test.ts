import { describe, expect, it } from "vitest";

import { chanceText, indexSurprises, pairKey } from "./surprises";
import type { SurpriseRow } from "./types";

function row(rank: number, a: string, b: string, chance: number): SurpriseRow {
  return {
    rank,
    a_sk: a,
    a_name: `Player ${a}`,
    b_sk: b,
    b_name: `Player ${b}`,
    meetings: 5,
    wins_a: 5,
    wins_b: 0,
    no_winner: 0,
    expected_a: 2.4,
    expected_b: 2.6,
    chance,
    z: 2.4,
    last_meeting: "2025-12-12",
  };
}

describe("surprise list helpers", () => {
  it("gives a pair the same key in either order", () => {
    expect(pairKey("10", "20")).toBe(pairKey("20", "10"));
    expect(pairKey("10", "20")).not.toBe(pairKey("10", "21"));
  });

  it("finds a pair from either player, with its gender and list size", () => {
    const index = indexSurprises({
      min_meetings: 5,
      men: [row(1, "1", "2", 0.02), row(2, "3", "4", 0.03)],
      women: [row(1, "20", "10", 0.019)],
    });
    expect(index.get(pairKey("10", "20"))).toMatchObject({
      gender: "women",
      listSize: 1,
      row: { rank: 1, a_sk: "20" },
    });
    expect(index.get(pairKey("4", "3"))).toMatchObject({ gender: "men", listSize: 2 });
    expect(index.get(pairKey("1", "3"))).toBeUndefined();
  });

  it("says how rare a record is", () => {
    // KUAI Man 5-0 Satsuki ODO.
    expect(chanceText(0.019411)).toBe("about 1 in 52");
    expect(chanceText(0.0005)).toBe("about 1 in 2,000");
    expect(chanceText(0.34)).toBe("a 34% chance");
    // Rounded to 0 on export, and very likely records.
    expect(chanceText(0)).toBe("less than 1 in a million");
    expect(chanceText(0.996)).toBe("a 99% chance");
    expect(chanceText(1)).toBe("a 99% chance");
  });
});
