import { describe, expect, it } from "vitest";
import type { SurpriseRow } from "@/data/types";
import { chanceText, fairCoinChance, listPlaces, matchUps } from "./surprises";

/** A pair with this score. Expected wins are easy to tell apart, to see them change sides. */
function row(a: string, b: string, winsA: number, winsB: number, last: string | null = "2025-12-12"): SurpriseRow {
  return {
    rank: 1,
    a_sk: a,
    a_name: `Player ${a}`,
    b_sk: b,
    b_name: `Player ${b}`,
    meetings: winsA + winsB,
    wins_a: winsA,
    wins_b: winsB,
    no_winner: 0,
    expected_a: 2.4,
    expected_b: 2.6,
    chance: 0.02,
    z: 2.4,
    last_meeting: last,
  };
}

const scores = (list: "one-sided" | "played", rows: SurpriseRow[]): string[] =>
  matchUps(list, rows).map((pair) => `${pair.a_sk} ${pair.wins_a}-${pair.wins_b} ${pair.b_sk}`);

describe("chances", () => {
  it("computes the exact 50/50 coin-flip tail chance", () => {
    expect(fairCoinChance(1, 1)).toBe(0.5);
    expect(fairCoinChance(3, 3)).toBe(0.125);
    expect(fairCoinChance(5, 5)).toBe(0.03125);
    expect(fairCoinChance(8, 8)).toBe(1 / 256);
    // 11-1: (1 + 12) / 4096 = 13 / 4096.
    expect(fairCoinChance(11, 12)).toBeCloseTo(13 / 4096, 12);
    expect(fairCoinChance(14, 14)).toBe(1 / 16384);
    expect(fairCoinChance(0, 5)).toBe(1);
    expect(fairCoinChance(0, 0)).toBe(1);
    expect(fairCoinChance(6, 5)).toBe(0);
  });

  it("says how rare a record is", () => {
    expect(chanceText(0.019411)).toBe("about 1 in 52");
    expect(chanceText(0.0005)).toBe("about 1 in 2,000");
    expect(chanceText(0.34)).toBe("a 34% chance");
    // Rounded to 0 on export, and very likely records.
    expect(chanceText(0)).toBe("less than 1 in a million");
    expect(chanceText(0.996)).toBe("a 99% chance");
    expect(chanceText(1)).toBe("a 99% chance");
  });
});

describe("most surprising", () => {
  it("keeps the order and the players of the file, also for a player who lost more", () => {
    const rows = [row("1", "2", 2, 5), row("3", "4", 9, 0)];
    expect(matchUps("surprising", rows)).toEqual(rows);
  });
});

describe("most one-sided", () => {
  it("puts the least likely record of two equal players first", () => {
    const rows = [
      row("9", "10", 7, 0),
      row("1", "2", 0, 8, "2026-10-06"),
      row("3", "4", 11, 1),
      row("7", "8", 14, 3),
      row("5", "6", 8, 0, "2026-12-02"),
    ];
    expect(scores("one-sided", rows)).toEqual(["3 11-1 4", "5 8-0 6", "2 8-0 1", "7 14-3 8", "9 7-0 10"]);
  });

  it("puts the higher win rate first when the chance is the same", () => {
    // 3-2, 4-3 and 6-5 are all exactly 50%.
    const rows = [row("30", "31", 6, 5), row("20", "21", 4, 3), row("10", "11", 3, 2)];
    expect(scores("one-sided", rows)).toEqual(["10 3-2 11", "20 4-3 21", "30 6-5 31"]);
  });
});

describe("most played", () => {
  it("puts the pair with the most matches first, and in each pair the player with more wins", () => {
    const rows = [row("1", "2", 5, 0), row("3", "4", 9, 15), row("5", "6", 11, 3)];
    expect(scores("played", rows)).toEqual(["4 15-9 3", "5 11-3 6", "1 5-0 2"]);
    // The names and the expected wins change sides too.
    expect(matchUps("played", rows)[0]).toMatchObject({
      a_name: "Player 4",
      b_name: "Player 3",
      expected_a: 2.6,
      expected_b: 2.4,
      chance: null,
    });
  });

  it("puts the newest last meeting first with as many matches, then always the same order", () => {
    const rows = [
      row("80", "90", 3, 3, null),
      row("1", "2", 6, 0, "2024-01-01"),
      row("70", "60", 3, 3, null),
      row("3", "4", 4, 2, "2026-05-01"),
    ];
    const sorted = ["3 4-2 4", "1 6-0 2", "70 3-3 60", "80 3-3 90"];
    expect(scores("played", rows)).toEqual(sorted);
    expect(scores("played", [...rows].reverse())).toEqual(sorted);
  });
});

describe("the places of one pair", () => {
  const rows = [row("1", "2", 3, 2), row("3", "4", 9, 0), row("5", "6", 8, 8)];

  it("finds a pair on every list, whichever player comes first", () => {
    const places = [
      { list: "played", place: 2 },
      { list: "surprising", place: 2 },
      { list: "one-sided", place: 1 },
    ];
    expect(listPlaces(rows, "3", "4", 20)).toEqual(places);
    expect(listPlaces(rows, "4", "3", 20)).toEqual(places);
  });

  it("leaves out a place below the lines shown, and a pair that is not listed", () => {
    expect(listPlaces(rows, "3", "4", 1)).toEqual([{ list: "one-sided", place: 1 }]);
    expect(listPlaces(rows, "1", "4", 20)).toEqual([]);
  });
});
