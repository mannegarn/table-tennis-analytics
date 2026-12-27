import { expect, it } from "vitest";
import type { PlayerEntry } from "@/data/types";
import { countryRows, sortCountries } from "./country-list";

const player = (org: string | null, rating: number, more: Partial<PlayerEntry> = {}): PlayerEntry =>
  ({
    org,
    rating,
    name: `${org} ${rating}`,
    country: org === "JPN" ? "JAPAN" : "SWEDEN",
    flag_url: null,
    gender: "men",
    defaultRank: 1,
    age: null,
    wins: 1,
    losses: 1,
    ...more,
  }) as PlayerEntry;

const team = (org: string, ratings: number[]): PlayerEntry[] => ratings.map((rating) => player(org, rating));

it("has the average, the top 5 and the best player of a country", () => {
  const { rows } = countryRows(team("JPN", [2000, 1900, 1800, 1700, 1600, 1200]), "men");
  expect(rows).toHaveLength(1);
  expect(rows[0]).toMatchObject({ name: "Japan", players: 6, best: "JPN 2000", topAverage: 1800, average: 1700 });
  expect(rows[0]).toMatchObject({ lowest: 1200, highest: 2000 });
});

it("counts a country with fewer than 5 players, but does not list it", () => {
  const { rows, small } = countryRows([...team("JPN", [5, 4, 3, 2, 1]), ...team("SWE", [9, 8, 7, 6])], "men");
  expect(rows.map((r) => r.org)).toEqual(["JPN"]);
  expect(small).toBe(1);
});

it("leaves out the other gender, players without a rank and players without a country", () => {
  const others = [player("JPN", 1, { gender: "women" }), player("JPN", 1, { defaultRank: null }), player(null, 1)];
  const { rows, small } = countryRows([...team("JPN", [5, 4, 3, 2, 2]), ...others], "men");
  expect(rows[0]?.players).toBe(5);
  expect(small).toBe(0);
});

it("sorts by the chosen number, highest first", () => {
  const { rows } = countryRows([...team("JPN", [9, 9, 9, 9, 9]), ...team("SWE", [8, 8, 8, 8, 8, 8])], "men");
  expect(sortCountries(rows, "topAverage").map((r) => r.org)).toEqual(["JPN", "SWE"]);
  expect(sortCountries(rows, "players").map((r) => r.org)).toEqual(["SWE", "JPN"]);
});
