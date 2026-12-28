import { expect, it } from "vitest";
import { AGAINST, listOf, listText, UNDER_PRESSURE } from "./lists";

it("finds every list by its own address", () => {
  for (const { key } of [...AGAINST, ...UNDER_PRESSURE]) expect(listOf(listText(key).address)).toBe(key);
});

it("starts with the first list for an address it does not know", () => {
  expect(listOf("robots")).toBe("left_handers");
  expect(listOf(null)).toBe("left_handers");
});
