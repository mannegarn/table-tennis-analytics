import { expect, it } from "vitest";
import { nextTop } from "./top-choice";

it("goes to the next number that does not show the whole list yet", () => {
  expect(nextTop("10", 1000)).toBe("20");
  expect(nextTop("20", 1000)).toBe("50");
  expect(nextTop("50", 1000)).toBe("all");
  // 20 of 45 is a step. 50 of 45 is all of them.
  expect(nextTop("10", 45)).toBe("20");
  expect(nextTop("20", 45)).toBe("all");
  expect(nextTop("10", 20)).toBe("all");
});

it("stops when everything shows", () => {
  expect(nextTop("10", 10)).toBeNull();
  expect(nextTop("50", 43)).toBeNull();
  expect(nextTop("all", 1000)).toBeNull();
  expect(nextTop("10", 0)).toBeNull();
});
