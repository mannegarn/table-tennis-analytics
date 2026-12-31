import { expect, it } from "vitest";
import type { BestRow } from "@/data/types";
import { LIST_ADDRESS } from "@/stats/match-kinds";
import { byDifference, byStrength, differenceOf, LIST_GROUPS, listOf, withoutOwn } from "./lists";

it("finds every list by its own address", () => {
  for (const { key } of LIST_GROUPS.flatMap(({ lists }) => lists)) expect(listOf(LIST_ADDRESS[key])).toBe(key);
});

it("puts the strongest first, and leaves out who has no rating", () => {
  const row = (player: string, played: number, extra: Partial<BestRow>): BestRow => ({
    ...{ player, played, won: 5, rate: 50, other_played: 50, other_rate: 50 },
    ...extra,
  });
  const names = (rows: BestRow[]): string[] => byStrength(rows).map(({ player }) => player);
  expect(
    names([
      row("weak", 90, { rating: 1500, rd: 60 }),
      row("strong", 30, { rating: 1900, rd: 90 }),
      row("strong, more matches", 40, { rating: 1900, rd: 80 }),
      row("no rating", 90, {}),
    ]),
  ).toEqual(["strong, more matches", "strong", "weak"]);
});

it("starts with the first list for an address it does not know", () => {
  expect(listOf("robots")).toBe("left_handers");
  expect(listOf(null)).toBe("left_handers");
});

it("can leave out the players of the group itself", () => {
  const rows = ["1", "2", "3"].map((player, i): BestRow => {
    const row = { player, played: 30, won: 20, rate: 66.7, other_played: 90, other_rate: 60 };
    return i === 0 ? { ...row, own_group: true } : row;
  });
  expect(withoutOwn(rows, false)).toEqual(rows);
  expect(withoutOwn(rows, true).map(({ player }) => player)).toEqual(["2", "3"]);
});

it("puts the biggest difference first, without players who met too few others", () => {
  const row = (player: string, rate: number, other_rate: number, other_played = 50, played = 10): BestRow => ({
    player,
    played,
    won: 5,
    rate,
    other_played,
    other_rate,
  });
  const rows = [
    row("worse", 50, 60),
    row("same", 55.5, 55.5),
    row("few others", 90, 40, 7),
    row("better", 60.3, 60),
    row("much better", 70, 50),
    row("as much, more matches", 80, 60, 50, 20),
  ];
  const names = (side: "better" | "worse", all = false): string[] =>
    byDifference(rows, 8, side, all).map(({ player }) => player);
  expect(names("better")).toEqual(["as much, more matches", "much better", "better"]);
  expect(names("worse")).toEqual(["worse"]);
  expect(names("worse", true)).toEqual(["worse", "same", "better", "as much, more matches", "much better"]);
  expect(names("better", true)).toEqual(["as much, more matches", "much better", "better", "same", "worse"]);
  expect(differenceOf(row("", 60.3, 60))).toBe(0.3);
});

it("says above every list of ratings if it is a rating or an adjusted rating", () => {
  const types = LIST_GROUPS.flatMap(({ lists }) => lists).map((list) => {
    const intro = "intro" in list ? list.intro : list.strongest?.intro;
    return [list.key, intro?.split(":")[0]];
  });
  expect(Object.fromEntries(types)).toEqual({
    left_handers: "Rating",
    choppers: "Rating",
    chinese: "Rating",
    finals: "Rating",
    deciders: "Rating",
    deuce: "Rating",
    serve: "Adjusted rating",
    receive: "Adjusted rating",
    sets: "Rating",
    points: "Rating",
  });
});
