import { expect, it } from "vitest";
import type { Final } from "@/data/types";
import { byYear, finalsOf, mostLost, mostWon } from "./tally";

const final = (winner: string, loser: string, date = "2026-01-10"): Final => ({
  gender: "men",
  event: "Event",
  date,
  winner,
  loser,
  score: "4-1",
  chance: 0.5,
  before: [2000, 2000],
});

it("puts who won most first, and with as many won the one who needed fewer finals", () => {
  const finals = [final("1", "2"), final("1", "3"), final("2", "3"), final("4", "2")];
  expect(mostWon(finals)).toEqual([
    { player_sk: "1", won: 2, played: 2 },
    { player_sk: "4", won: 1, played: 1 },
    { player_sk: "2", won: 1, played: 3 },
    { player_sk: "3", won: 0, played: 2 },
  ]);
});

it("puts who lost most first, without players who never lost one", () => {
  const finals = [final("1", "2"), final("1", "3"), final("2", "3"), final("4", "2"), final("5", "6")];
  expect(mostLost(finals).map(({ player_sk }) => player_sk)).toEqual(["3", "2", "6"]);
});

it("finds the finals a player won and lost, and no others", () => {
  const finals = [final("1", "2"), final("3", "4"), final("2", "1")];
  expect(finalsOf(finals, "1")).toEqual([finals[0], finals[2]]);
});

it("keeps the order inside a year", () => {
  const finals = [final("1", "2", "2026-05-01"), final("2", "1", "2026-02-01"), final("1", "3", "2024-02-01")];
  expect(byYear(finals)).toEqual([
    ["2026", [finals[0], finals[1]]],
    ["2024", [finals[2]]],
  ]);
});
