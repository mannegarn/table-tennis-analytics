import { describe, expect, it } from "vitest";
import { tabFromQuery, tabToQuery } from "./player-tabs";

describe("tabFromQuery", () => {
  it.each([
    ["?player=1", "overview"],
    ["?player=1&tab=stats", "stats"],
    ["?player=1&tab=matches&year=2025", "matches"],
    ["?player=1&tab=nonsense", "overview"],
    ["?player=1&tab=toString", "overview"],
    // From before the tabs.
    ["?player=1&league=Bundesliga", "matches"],
    ["?player=1&order=first", "matches"],
  ])("%s opens %s", (search, tab) => {
    expect(tabFromQuery(search)).toBe(tab);
  });
});

describe("tabToQuery", () => {
  const change = (search: string, tab: Parameters<typeof tabToQuery>[1]): string => {
    const params = new URLSearchParams(search);
    tabToQuery(params, tab);
    return params.toString();
  };

  it("leaves Overview out, and the choice of matches with it", () => {
    expect(change("player=1&tab=matches&league=Bundesliga&round=Finals&year=2025&order=first", "overview")).toBe(
      "player=1",
    );
  });

  it("keeps the choice of matches on their own tab", () => {
    expect(change("player=1&year=2025", "matches")).toBe("player=1&year=2025&tab=matches");
  });
});
