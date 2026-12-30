import { expect, it } from "vitest";
import { ratingChange } from "./fact-rows";

it("shows a rise that matches the two ratings beside it", () => {
  // 59.5 on its own would round to 60, but the page shows 1,693 to 1,752.
  expect(ratingChange({ before: 1692.7, after: 1752.2 })).toBe("+59");
});

it("shows a drop with a minus sign", () => {
  expect(ratingChange({ before: 1752.2, after: 1692.7 })).toBe("−59");
});
