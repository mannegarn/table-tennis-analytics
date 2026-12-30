import { describe, expect, it } from "vitest";
import { NET, netClearance, positionAt, TABLE, type Vec } from "./physics";
import { serve, serveSpin } from "./serve";

/** Chance that is the same on every run. */
function chance(seed: number): () => number {
  let state = seed;
  return () => {
    state = (state * 16807) % 2147483647;
    return state / 2147483647;
  };
}
const spinning = (spin: Partial<Vec>) => serve({ x: 0, y: 0, z: 0, ...spin }, () => 0.5);
const speedAfter = (spin: Partial<Vec>, bounce: 0 | 1): Vec => {
  const { flight } = spinning(spin);
  const at = flight.bounces[bounce]!.time + 0.004;
  const [a, b] = [positionAt(flight, at), positionAt(flight, at + 0.01)];
  return { x: (b.x - a.x) / 0.01, y: (b.y - a.y) / 0.01, z: (b.z - a.z) / 0.01 };
};

/** 400 serves take a few seconds, and longer than the usual limit of five on a busy computer. */
const MANY_SERVES_MS = 30_000;

describe("the serve", () => {
  it("bounces once on each half, inside the lines, clears the net, and keeps its spin", {
    timeout: MANY_SERVES_MS,
  }, () => {
    for (let seed = 1; seed <= 400; seed++) {
      const random = chance(seed * 7919);
      const spin = serveSpin(random);
      const { flight, end } = serve(spin, random);
      const label = JSON.stringify({ seed, spin });
      const [first, second] = flight.bounces.map(({ ball }) => ball.position);
      expect(flight.balls[0]!.spin, label).toEqual(spin);
      expect(first!.y, label).toBeGreaterThan(NET.y + 0.3);
      expect(first!.y, label).toBeLessThan(TABLE.length - 0.02);
      expect(second!.y, label).toBeGreaterThan(0.5);
      expect(second!.y, label).toBeLessThan(NET.y - 0.3);
      for (const { x } of [first!, second!]) expect(Math.abs(x), label).toBeLessThan(TABLE.width / 2 - 0.05);
      expect(netClearance(flight), label).toBeGreaterThan(0.04);
      // Caught after two bounces, over the table, and not after a long wait.
      expect(
        flight.bounces.filter(({ time }) => time < end),
        label,
      ).toHaveLength(2);
      const caught = positionAt(flight, end);
      expect(caught.y, label).toBeGreaterThan(0);
      expect(Math.abs(caught.x), label).toBeLessThan(TABLE.width / 2);
      expect(end, label).toBeLessThan(1.3);
    }
  });

  it("comes on faster after the bounce with topspin, and is held back by backspin", () => {
    const [top, flat, back] = [300, 0, -300].map((x) => -speedAfter({ x }, 1).y);
    expect(top!).toBeGreaterThan(flat! + 0.2);
    expect(back!).toBeLessThan(flat! - 0.2);
  });

  it("bends in the air and kicks off the table to the side of its sidespin", () => {
    const [right, left] = [1, -1].map((way) => {
      const { flight } = spinning({ y: way * 200, z: way * 300 });
      const [from, to] = flight.bounces.map(({ time }) => time) as [number, number];
      const [a, b] = [positionAt(flight, from), positionAt(flight, to)];
      // Compared with the straight line between the bounces: it swings out first and comes back.
      return { bend: positionAt(flight, (from + to) / 2).x - (a.x + b.x) / 2 };
    });
    expect(right!.bend).toBeLessThan(-0.01);
    expect(left!.bend).toBeGreaterThan(0.01);
    expect(speedAfter({ y: 200, z: 300 }, 1).x).toBeGreaterThan(speedAfter({ y: -200, z: -300 }, 1).x + 0.5);
  });
});
