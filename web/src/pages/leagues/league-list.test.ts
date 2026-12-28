import { expect, it } from "vitest";
import type { LeagueStrength } from "@/data/types";
import { matchesText, sortLeagues } from "./league-list";

const row = (competition: string, match_average: number, average: number): LeagueStrength => ({
  league: "wtt",
  competition,
  matches: 40,
  played: 50,
  players: 20,
  match_average,
  average,
  lowest: 1400,
  highest: 2500,
});

it("sorts by the chosen number, highest first, and leaves the data as it is", () => {
  const rows = [row("A", 1900, 1850), row("B", 1950, 1800)];
  expect(sortLeagues(rows, "match_average").map((r) => r.competition)).toEqual(["B", "A"]);
  expect(sortLeagues(rows, "average").map((r) => r.competition)).toEqual(["A", "B"]);
  expect(rows.map((r) => r.competition)).toEqual(["A", "B"]);
});

it("says how many of the matches count", () => {
  expect(matchesText({ matches: 43, played: 137 })).toBe("43 of 137 matches");
  expect(matchesText({ matches: 1020, played: 2329 })).toBe("1,020 of 2,329 matches");
  expect(matchesText({ matches: 21, played: 21 })).toBe("21 matches");
});
