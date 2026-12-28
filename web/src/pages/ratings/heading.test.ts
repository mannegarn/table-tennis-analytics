import { describe, expect, it } from "vitest";
import { leadText, shortLead, titleText } from "./heading";
import { noFilters } from "./view/board-view";

const may = { month: "2023-05", end: "2023-05-31" };
const usual = { filters: noFilters(), hideInactive: true };

describe("titleText", () => {
  it("names the country and the month, if there are any", () => {
    expect(titleText(null, null)).toBe("Table tennis player ratings");
    expect(titleText(null, may)).toBe("Ratings in May 2023");
    expect(titleText("China", null)).toBe("Players from China");
    expect(titleText("China", may)).toBe("Players from China in May 2023");
  });
});

describe("leadText", () => {
  it("says up to which day the matches count", () => {
    expect(leadText(usual, "2026-12-20", null)).toBe(
      "Glicko-2 ratings from singles matches up to 20 December 2026. Players with 5 or more matches, the last one within 365 days.",
    );
    expect(leadText(usual, "2026-12-20", may)).toBe(
      "As they stood on 31 May 2023, from matches up to then. Players with 5 or more matches, the last one within 365 days.",
    );
  });

  it("is one short line on a phone, with the same day", () => {
    expect(shortLead("2026-12-20", null)).toBe("Singles matches up to 20 December 2026.");
    expect(shortLead("2026-12-20", may)).toBe("As they stood on 31 May 2023.");
  });

  it("follows the switches", () => {
    const everyone = { filters: { ...noFilters(), minMatches: 1 }, hideInactive: false };
    expect(leadText(everyone, null, null)).toBe("Glicko-2 ratings from singles matches. All rated players.");
  });
});
