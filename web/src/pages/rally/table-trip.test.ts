import { expect, it } from "vitest";
import { ARRIVE, arriving, goingAway } from "./table-trip";

it("the table comes from far away, only ever nearer, and stands still in its place", () => {
  const way = Array.from({ length: 21 }, (_, i) => arriving((i / 20) * ARRIVE));
  expect(way[0]).toBeGreaterThan(10);
  for (let i = 1; i < way.length; i++) expect(way[i]!).toBeLessThan(way[i - 1]!);
  expect(way.at(-1)).toBe(0);
  expect(arriving(ARRIVE + 5)).toBe(0);
  // Braked softly: the last tenth of the time is less than 10 cm.
  expect(arriving(0.9 * ARRIVE)).toBeLessThan(0.1);
});

it("the table sets off from its place, faster and faster", () => {
  expect(goingAway(0)).toBe(0);
  expect(goingAway(1) - goingAway(0.5)).toBeGreaterThan(goingAway(0.5));
});
