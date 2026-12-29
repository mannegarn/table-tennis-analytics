import { expect, it } from "vitest";
import { STRAIGHT, type Turn, towards, turned } from "./turn";

/** How far apart two turns are: the largest difference in any direction. */
const apart = (a: Turn, b: Turn): number =>
  Math.max(...a.flatMap((v, i) => [v.x - b[i]!.x, v.y - b[i]!.y, v.z - b[i]!.z].map(Math.abs)));

it("a ball turns to where it should be, from any turn", () => {
  for (const spin of [
    { x: 0.4, y: -1.1, z: 0.6 },
    { x: 0, y: 0, z: 3 },
    { x: 2, y: 2, z: -1 },
  ]) {
    const start = turned(STRAIGHT, spin, 1);
    expect(apart(towards(start, STRAIGHT, 1), STRAIGHT)).toBeLessThan(1e-6);
    // Half way twice is nearer each time.
    const half = towards(start, STRAIGHT, 0.5);
    expect(apart(half, STRAIGHT)).toBeLessThan(apart(start, STRAIGHT));
    expect(apart(half, STRAIGHT)).toBeGreaterThan(0.01);
  }
});

it("a ball that is there already stays as it is", () => {
  expect(towards(STRAIGHT, STRAIGHT, 0.3)).toBe(STRAIGHT);
});
