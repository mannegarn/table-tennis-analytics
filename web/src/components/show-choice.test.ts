import { expect, it } from "vitest";
import { visitChoice } from "./show-choice";

it("starts with the choice of this visit", () => {
  expect(visitChoice("", "women", false)).toBe("women");
  expect(visitChoice("?sort=average", "both", false)).toBe("both");
  expect(visitChoice("", null, false)).toBeNull();
  expect(visitChoice("", "robots", false)).toBeNull();
});

it("lets the address win", () => {
  expect(visitChoice("?show=men", "women", false)).toBeNull();
  expect(visitChoice("?show=both", "women", false)).toBeNull();
  expect(visitChoice("?org=JPN&first=women", "men", false)).toBeNull();
  // Not a choice, so it says nothing.
  expect(visitChoice("?show=robots", "women", false)).toBe("women");
});

it("shows a page as it was after Back or Reload", () => {
  expect(visitChoice("", "women", true)).toBeNull();
});
