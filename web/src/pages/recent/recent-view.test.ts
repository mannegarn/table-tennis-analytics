import { expect, it } from "vitest";
import { rise } from "./recent-view";

it("shows a rise that matches the two ratings beside it", () => {
  // 59.5 on its own would round to 60, but the page shows 1,693 to 1,752.
  expect(rise({ before: 1692.7, after: 1752.2 })).toBe("+59");
});
