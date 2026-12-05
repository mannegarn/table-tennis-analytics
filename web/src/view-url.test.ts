import { describe, expect, it } from "vitest";

import { noFilters, type ViewState } from "./board-view";
import { DEFAULT_VIEW, viewFromQuery, viewToQuery } from "./view-url";

describe("view in the address bar", () => {
  it("writes nothing for the default view", () => {
    expect(viewToQuery(DEFAULT_VIEW)).toBe("");
    expect(viewFromQuery("")).toEqual(DEFAULT_VIEW);
  });

  it("round-trips a busy view", () => {
    const view: ViewState = {
      show: "women",
      limit: "all",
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
      },
    };
    const query = viewToQuery(view);
    expect(query).toBe(
      "show=women&top=all&inactive=show&sort=age&dir=desc&style=Defender&hand=Left&cont=Asia&org=JPN,CHN&age=18-&min=20",
    );
    expect(viewFromQuery(`?${query}`)).toEqual(view);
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

  it("ignores broken values", () => {
    const view = viewFromQuery("?show=kids&top=7&sort=height&age=old&min=-3&hand=,,");
    expect(view).toEqual(DEFAULT_VIEW);
  });
});
