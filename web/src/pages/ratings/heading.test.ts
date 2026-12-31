import { describe, expect, it } from "vitest";
import { noFilters } from "@/stats/player-filters";
import { leadText, titleText } from "./heading";

const may = { month: "2023-05", end: "2023-05-31" };

describe("titleText", () => {
  it("names the country and the month, if there are any", () => {
    expect(titleText(null, null)).toBe("Table tennis player ratings");
    expect(titleText(null, may)).toBe("Ratings in May 2023");
    expect(titleText("China", null)).toBe("Players from China");
    expect(titleText("China", may)).toBe("Players from China in May 2023");
  });
});

describe("leadText", () => {
  const usual = { filters: noFilters(), hideInactive: true };
  const day = "2026-12-20";

  it("says up to which day the matches count, and who is on the lists", () => {
    expect(leadText(usual, day, null, false)).toBe(
      " from singles matches up to 20\u00a0December\u00a02026\nMin 5 matches | players active in the last year",
    );
    expect(leadText(usual, day, may, false)).toBe(
      " from singles matches up to 31\u00a0May\u00a02023\nMin 5 matches | players active in the year before",
    );
    expect(leadText(usual, null, null, false)).toContain(" from singles matches\n");
  });

  it("follows the filter and the switch", () => {
    const min = (minMatches: number) => ({ ...noFilters(), minMatches });
    expect(leadText({ filters: min(1), hideInactive: false }, day, null, false)).toMatch(
      /\nMin 1 match \| all players$/,
    );
    expect(leadText({ filters: min(50), hideInactive: false }, day, may, true)).toMatch(
      /\nMin 50 matches \| all players$/,
    );
  });

  it("is shorter on a phone", () => {
    expect(leadText(usual, day, null, true)).toBe(
      ", singles up to 20\u00a0Dec\u00a02026\nMin 5 matches | active in the last year",
    );
  });
});
