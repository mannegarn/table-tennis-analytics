import { describe, expect, it } from "vitest";

import {
  chanceText,
  dominantRows,
  fairCoinChance,
  indexDominant,
  indexSurprises,
  pairKey,
} from "./surprises";
import type { SurpriseRow } from "./types";

function row(
  rank: number,
  a: string,
  b: string,
  chance: number,
  overrides: Partial<SurpriseRow> = {},
): SurpriseRow {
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
    ...overrides,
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

  it("computes the exact 50/50 coin-flip tail chance", () => {
    expect(fairCoinChance(1, 1)).toBe(0.5);
    expect(fairCoinChance(3, 3)).toBe(0.125);
    expect(fairCoinChance(4, 4)).toBe(0.0625);
    expect(fairCoinChance(5, 5)).toBe(0.03125);
    expect(fairCoinChance(8, 8)).toBe(1 / 256);
    // 11-1: (1 + 12) / 4096 = 13 / 4096.
    expect(fairCoinChance(11, 12)).toBeCloseTo(13 / 4096, 12);
    expect(fairCoinChance(14, 14)).toBe(1 / 16384);
    expect(fairCoinChance(0, 5)).toBe(1);
    expect(fairCoinChance(0, 0)).toBe(1);
    expect(fairCoinChance(6, 5)).toBe(0);
  });

  it("ranks dominant match-ups by 50/50 chance, putting the winner first", () => {
    const ranked = dominantRows([
      row(1, "1", "2", 0.02, {
        meetings: 8,
        wins_a: 0,
        wins_b: 8,
        expected_a: 3.0,
        expected_b: 5.0,
        last_meeting: "2026-10-06",
      }),
      row(2, "3", "4", 0.22, {
        meetings: 12,
        wins_a: 11,
        wins_b: 1,
        expected_a: 8.8,
        expected_b: 3.2,
        last_meeting: "2025-08-11",
      }),
      row(3, "5", "6", 0.08, {
        meetings: 8,
        wins_a: 8,
        wins_b: 0,
        expected_a: 6.1,
        expected_b: 1.9,
        last_meeting: "2026-12-02",
      }),
      row(4, "7", "8", 0.3, {
        meetings: 17,
        wins_a: 14,
        wins_b: 3,
        expected_a: 12.7,
        expected_b: 4.3,
        last_meeting: "2026-11-01",
      }),
      row(5, "9", "10", 0.1, {
        meetings: 7,
        wins_a: 7,
        wins_b: 0,
        expected_a: 4.5,
        expected_b: 2.5,
        last_meeting: "2026-10-29",
      }),
    ]);

    // 11-1 > 8-0 (newer) > 8-0 (older, flipped) > 14-3 > 7-0.
    expect(ranked.map((r) => [r.rank, r.a_sk, r.wins_a, r.wins_b])).toEqual([
      [1, "3", 11, 1],
      [2, "5", 8, 0],
      [3, "2", 8, 0],
      [4, "7", 14, 3],
      [5, "9", 7, 0],
    ]);
    // The flipped 0-8 row swaps names and expected wins too.
    expect(ranked[2]).toMatchObject({
      a_sk: "2",
      a_name: "Player 2",
      b_sk: "1",
      b_name: "Player 1",
      expected_a: 5.0,
      expected_b: 3.0,
    });
  });

  it("handles dominant tie-breaks, equal records, null dates, and draws", () => {
    const ranked = dominantRows([
      // 3-2, 4-3, 6-5 all have fairCoinChance = 0.5; higher win rate breaks ties.
      row(1, "30", "31", 0.5, { meetings: 11, wins_a: 6, wins_b: 5, last_meeting: "2026-12-01" }),
      row(2, "20", "21", 0.5, { meetings: 7, wins_a: 4, wins_b: 3, last_meeting: "2026-12-01" }),
      row(3, "10", "11", 0.5, { meetings: 5, wins_a: 3, wins_b: 2, no_winner: 1, last_meeting: "2026-12-01" }),
      // Identical 5-0 records with null dates fall back to pairKey order.
      row(4, "80", "90", 0.1, { meetings: 5, wins_a: 5, wins_b: 0, last_meeting: null }),
      row(5, "60", "70", 0.1, { meetings: 5, wins_a: 5, wins_b: 0, last_meeting: null }),
      // Equal record stays unflipped with fairChance > 0.5.
      row(6, "40", "41", 0.6, { meetings: 6, wins_a: 3, wins_b: 3, last_meeting: "2026-10-01" }),
      // Zero decided matches stays safe at the bottom.
      row(7, "50", "51", 1, { meetings: 0, wins_a: 0, wins_b: 0, last_meeting: null }),
    ]);

    expect(ranked.map((r) => [r.a_sk, r.wins_a, r.wins_b])).toEqual([
      ["60", 5, 0],
      ["80", 5, 0],
      ["10", 3, 2],
      ["20", 4, 3],
      ["30", 6, 5],
      ["40", 3, 3],
      ["50", 0, 0],
    ]);
    // Draws (no_winner: 1) are excluded from fairCoinChance: 3-2 is exactly 0.5.
    expect(ranked[2]?.fairChance).toBe(0.5);
    expect(ranked[5]?.fairChance).toBeCloseTo(21 / 32, 12);
    expect(ranked[6]?.fairChance).toBe(1);
  });

  it("indexes dominant pairs from either player ID", () => {
    const index = indexDominant({
      min_meetings: 5,
      men: [
        row(1, "1", "2", 0.02, { meetings: 5, wins_a: 5, wins_b: 0 }),
        row(2, "3", "4", 0.22, { meetings: 12, wins_a: 1, wins_b: 11 }),
      ],
      women: [],
    });
    expect(index.get(pairKey("3", "4"))).toMatchObject({
      gender: "men",
      listSize: 2,
      row: { rank: 1, a_sk: "4", wins_a: 11, wins_b: 1 },
    });
    expect(index.get(pairKey("2", "1"))).toMatchObject({
      gender: "men",
      listSize: 2,
      row: { rank: 2, a_sk: "1", wins_a: 5, wins_b: 0 },
    });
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
