import { describe, expect, it } from "vitest";

import { dropUnknown, noFilters } from "@/stats/player-filters";
import type { ViewState } from "./board-view";
import { DEFAULT_VIEW, viewFromQuery, viewToQuery } from "./view-url";

describe("view in the address bar", () => {
  it("writes nothing for the default view", () => {
    expect(viewToQuery(DEFAULT_VIEW)).toBe("");
    expect(viewFromQuery("")).toEqual(DEFAULT_VIEW);
  });

  it("round-trips a busy view", () => {
    const view: ViewState = {
      show: "women",
      hideInactive: false,
      sort: "age",
      dir: "desc",
      filters: {
        ...noFilters(),
        styles: ["Defender"],
        hands: ["Left"],
        orgs: ["JPN", "CHN"],
        continents: ["Asia"],
        ageMin: 18,
        ageMax: null,
        minMatches: 20,
        minRating: 2000,
        maxRd: 80,
      },
      month: "2024-05",
    };
    const query = viewToQuery(view);
    expect(query).toBe(
      "show=women&inactive=show&sort=age&dir=desc&style=Defender&hand=Left&cont=Asia&org=JPN,CHN&age=18-&min=20&rating=2000&rd=80&month=2024-05",
    );
    expect(viewFromQuery(`?${query}`)).toEqual(view);
  });

  it("ignores ?top=, which old links still have", () => {
    expect(viewFromQuery("?top=50")).toEqual(DEFAULT_VIEW);
  });

  it("leaves out the direction when it is the sort's usual one", () => {
    const query = viewToQuery({ ...DEFAULT_VIEW, sort: "age", dir: "asc" });
    expect(query).toBe("sort=age");
    expect(viewFromQuery(query).dir).toBe("asc");
  });

  it("keeps the peak rating sort in the address", () => {
    const query = viewToQuery({ ...DEFAULT_VIEW, sort: "peak_rating", dir: "desc" });
    expect(query).toBe("sort=peak_rating");
    const view = viewFromQuery(`?${query}`);
    expect(view.sort).toBe("peak_rating");
    expect(view.dir).toBe("desc");
  });

  it("keeps min=1 and min=200 in the address and omits default min=5", () => {
    const allPlayers = { ...DEFAULT_VIEW, filters: { ...noFilters(), minMatches: 1 } };
    expect(viewToQuery(allPlayers)).toBe("min=1");
    expect(viewFromQuery("?min=1")).toEqual(allPlayers);
    expect(viewFromQuery("?min=5")).toEqual(DEFAULT_VIEW);
    expect(viewFromQuery("?min=0")).toEqual(DEFAULT_VIEW);
    const highMin = { ...DEFAULT_VIEW, filters: { ...noFilters(), minMatches: 200 } };
    expect(viewToQuery(highMin)).toBe("min=200");
    expect(viewFromQuery("?min=200")).toEqual(highMin);
  });

  it("ignores broken values", () => {
    const view = viewFromQuery("?show=kids&sort=height&age=old&min=-3&hand=,,");
    expect(view).toEqual(DEFAULT_VIEW);
    expect(viewFromQuery("?age=40-20")).toEqual(DEFAULT_VIEW);
    for (const rd of ["0", "-80", "80.5", "low", ""]) expect(viewFromQuery(`?rd=${rd}`)).toEqual(DEFAULT_VIEW);
    for (const month of ["2024", "2024-13", "2024-5", "May", "2024-05-31", ""]) {
      expect(viewFromQuery(`?month=${month}`)).toEqual(DEFAULT_VIEW);
    }
  });

  it("drops filter values that no player has", () => {
    const { filters } = viewFromQuery("?style=Foo&hand=left,Left&org=GER,XXX");
    const none: { value: string }[] = [];
    dropUnknown(filters, {
      styles: [{ value: "Attacker" }],
      hands: [{ value: "Left" }, { value: "Right" }],
      grips: none,
      continents: none,
      orgs: [{ value: "GER" }],
    });
    expect(filters).toEqual({ ...noFilters(), hands: ["Left"], orgs: ["GER"] });
  });
});

it("starts with the list a country link asks for, only where one list fits", () => {
  expect(viewFromQuery("?org=CHN&first=women", true).show).toBe("women");
  expect(viewFromQuery("?org=CHN&first=women").show).toBe("both");
  expect(viewFromQuery("?show=men&first=women", true).show).toBe("men");
});
