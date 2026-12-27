import { expect, it } from "vitest";
import type { Player } from "@/data/types";
import { countryNumbers } from "./country-numbers";

const player = (rating: number, age: number | null, wins = 1, losses = 1): Player =>
  ({ rating, age, wins, losses }) as Player;

it("adds up the matches, and averages everyone and the best five", () => {
  const players = [
    player(2000, 20, 9, 1),
    player(1900, 30),
    player(1800, 25),
    player(1700, 19),
    player(1600, 40),
    player(1000, 22),
  ];
  expect(countryNumbers(players)).toEqual({
    players: 6,
    wins: 14,
    losses: 6,
    winPct: 70,
    highest: 2000,
    average: 10000 / 6,
    topAverage: 1800,
    lowest: 1000,
    age: { youngest: 19, oldest: 40, median: 23.5 },
    unknownAges: 0,
  });
});

it("takes the middle age of an odd number of players, and leaves out unknown ages", () => {
  const ages = [31, null, 18, 24, 20, 45];
  const { age, unknownAges } = countryNumbers(ages.map((age) => player(1500, age)));
  expect(age).toEqual({ youngest: 18, oldest: 45, median: 24 });
  expect(unknownAges).toBe(1);
});

it("gives no averages for fewer than five players", () => {
  const few = countryNumbers([player(1500, 20), player(1400, 21), player(1300, 22), player(1200, 23)]);
  expect(few).toMatchObject({ players: 4, winPct: 50, highest: 1500 });
  expect([few.average, few.topAverage, few.lowest, few.age]).toEqual([null, null, null, null]);
});

it("has nothing to show for a country without players", () => {
  expect(countryNumbers([])).toMatchObject({ players: 0, winPct: null, highest: null, age: null });
});
