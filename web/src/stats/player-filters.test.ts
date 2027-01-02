import { describe, expect, it } from "vitest";
import { activeFilterCount, filtersFromQuery, filtersToQuery, noFilters } from "./player-filters";

/** The lists of Stats start with everyone, Ratings with 5 matches or more. */
const EVERYONE = 1;

describe("filters in an address that has other things too", () => {
  it("only touch their own", () => {
    const q = new URLSearchParams("list=upsets&hand=Left&year=2025");
    const filters = filtersFromQuery(q, EVERYONE);
    expect(filters).toEqual({ ...noFilters(EVERYONE), hands: ["Left"] });
    filtersToQuery(q, { ...filters, hands: [], orgs: ["JPN", "CHN"], ageMin: 18, minMatches: 20 }, EVERYONE);
    expect(Object.fromEntries(q)).toEqual({ list: "upsets", year: "2025", org: "JPN,CHN", age: "18-", min: "20" });
    filtersToQuery(q, noFilters(EVERYONE), EVERYONE);
    expect(q.toString()).toBe("list=upsets&year=2025");
  });

  it("count and write the fewest matches when it is not what the page starts with", () => {
    const five = { ...noFilters(EVERYONE), minMatches: 5 };
    expect(activeFilterCount(five, EVERYONE)).toBe(1);
    expect(activeFilterCount(five)).toBe(0);
    const q = new URLSearchParams();
    filtersToQuery(q, five, EVERYONE);
    expect(filtersFromQuery(q, EVERYONE)).toEqual(five);
  });

  it("round-trips minimum rating in the address and ignores broken values", () => {
    const strong = { ...noFilters(EVERYONE), minRating: 2000 };
    expect(activeFilterCount(strong, EVERYONE)).toBe(1);
    const q = new URLSearchParams("dir=up");
    filtersToQuery(q, strong, EVERYONE);
    expect(Object.fromEntries(q)).toEqual({ dir: "up", rating: "2000" });
    expect(filtersFromQuery(q, EVERYONE)).toEqual(strong);
    for (const bad of ["0", "-100", "2000.5", "high", ""]) {
      expect(filtersFromQuery(new URLSearchParams(`rating=${bad}`), EVERYONE)).toEqual(noFilters(EVERYONE));
    }
  });
});
