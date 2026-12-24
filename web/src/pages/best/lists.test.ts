import { expect, it } from "vitest";
import { AGAINST, UNDER_PRESSURE, viewFromQuery, viewToQuery } from "./lists";

it("keeps every list and both genders in the address", () => {
  for (const { key } of [...AGAINST, ...UNDER_PRESSURE]) {
    for (const show of ["men", "women"] as const) {
      const view = { list: key, show };
      expect(viewFromQuery(`?${viewToQuery(view)}`)).toEqual(view);
    }
  }
});

it("starts with a plain address, and ignores what it does not know", () => {
  expect(viewToQuery({ list: "left_handers", show: "men" })).toBe("");
  expect(viewToQuery({ list: "choppers", show: "women" })).toBe("list=defenders&show=women");
  expect(viewFromQuery("?list=robots&show=all")).toEqual({ list: "left_handers", show: "men" });
});
