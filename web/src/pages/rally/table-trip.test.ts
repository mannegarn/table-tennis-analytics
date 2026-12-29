import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
import { arriving, goingAway, PULL_OUT, ROLL_OVER, WHOLE_WAY } from "./table-trip";

it("the table sets off from its place, faster and faster", () => {
  expect(goingAway(0)).toBe(0);
  expect(goingAway(1) - goingAway(0.5)).toBeGreaterThan(goingAway(0.5));
});

it.each([PULL_OUT, WHOLE_WAY])("the way in is the way out backwards, in %s seconds", (way) => {
  for (let part = 0; part <= 1; part += 0.1) {
    expect(arriving(part * way, way)).toBeCloseTo(goingAway((1 - part) * way), 9);
  }
  // Before it starts it waits at the far end, and then it stays in its place.
  expect(arriving(-1, way)).toBe(goingAway(way));
  expect(arriving(way + 5, way)).toBe(0);
});

it("the styles roll it over the other page in the same time", () => {
  for (const [file, name] of [
    ["../../styles/base.css", "table-away"],
    ["./rally.css", "table-near"],
  ] as const) {
    const css = readFileSync(new URL(file, import.meta.url), "utf8");
    expect(css).toContain(`animation: ${name} ${ROLL_OVER}s`);
  }
});
