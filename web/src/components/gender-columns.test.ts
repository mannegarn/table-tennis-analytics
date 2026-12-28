import { expect, it } from "vitest";
import { mostSeen } from "./gender-columns";

const part = (top: number, bottom: number) => ({ top, bottom });

it("finds the pair that takes the most of the screen", () => {
  expect(mostSeen([part(-900, 200), part(260, 700), part(760, 1500)], 100, 800)).toBe(1);
  // A long one that fills the screen, and one that only starts.
  expect(mostSeen([part(-2000, 790), part(795, 900)], 100, 800)).toBe(0);
});

it("takes the nearest one when none is on the screen", () => {
  expect(mostSeen([part(1500, 1900), part(900, 1200), part(2500, 2600)], 100, 800)).toBe(1);
  expect(mostSeen([part(-900, -500), part(-400, 50)], 100, 800)).toBe(1);
  expect(mostSeen([], 100, 800)).toBe(-1);
});
