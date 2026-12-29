import { expect, it } from "vitest";
import type { YearPlayer } from "@/data/types";
import { bestRates, biggestRises, mostMatches, mostWins } from "./year-lists";

const player = (id: string, wins: number, losses: number, rest: Partial<YearPlayer> = {}): YearPlayer => ({
  player: id,
  matches: wins + losses,
  wins,
  losses,
  ...rest,
});
const ids = (players: readonly YearPlayer[]): string => players.map((p) => p.player).join("");

it("puts the most wins first, and with as many wins the fewest losses", () => {
  expect(ids(mostWins([player("a", 20, 15), player("b", 25, 20), player("c", 20, 12)]))).toBe("bca");
});

it("puts the most matches first, also those without a winner", () => {
  expect(ids(mostMatches([player("a", 20, 15), player("b", 20, 12, { matches: 40 }), player("c", 30, 5)]))).toBe("bca");
});

it("counts a win rate without the matches that nobody won", () => {
  expect(ids(bestRates([player("a", 30, 10), player("b", 20, 5, { matches: 60 }), player("c", 0, 0)]))).toBe("ba");
});

it("lists only ratings that rose, the biggest rise first", () => {
  const players = [
    player("a", 20, 10, { before: 1500, after: 1550 }),
    player("b", 20, 10),
    player("c", 20, 10, { before: 1900, after: 1990 }),
    player("d", 20, 10, { before: 1600.1, after: 1600.3 }),
  ];
  expect(ids(biggestRises(players))).toBe("ca");
});
