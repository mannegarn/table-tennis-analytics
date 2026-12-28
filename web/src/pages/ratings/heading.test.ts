import { describe, expect, it } from "vitest";
import { leadText, shortLead, titleText } from "./heading";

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
  it("says what the ratings are, and up to which day the matches count", () => {
    expect(leadText("2026-12-20", null)).toBe(
      "Our own ratings, not the official world ranking, from singles matches up to 20 December 2026. Men and women are rated separately.",
    );
    expect(leadText(null, null)).toContain("from singles matches. Men");
    expect(leadText("2026-12-20", may)).toBe(
      "As they stood on 31 May 2023, from matches up to then. Men and women are rated separately.",
    );
  });

  it("is shorter on a phone, with the same day", () => {
    expect(shortLead("2026-12-20", null)).toBe("Our own ratings, not the official ranking. Matches up to 20 Dec 2026.");
    expect(shortLead(null, null)).toBe("Our own ratings, not the official ranking.");
    expect(shortLead("2026-12-20", may)).toBe("As they stood on 31 May 2023.");
  });
});
