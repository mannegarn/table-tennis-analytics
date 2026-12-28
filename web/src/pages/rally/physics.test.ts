import { describe, expect, it } from "vitest";
import { BALL, type Ball, bounce, fly, positionAt, STEP, type Vec } from "./physics";

const still = { x: 0, y: 0, z: 0 };
const ball = (velocity: Partial<Vec>, spin: Partial<Vec> = {}, z = 0.3): Ball => ({
  position: { x: 0, y: 0.5, z },
  velocity: { ...still, ...velocity },
  spin: { ...still, ...spin },
});
/** Topspin turns the top of the ball forward, away from the viewer. */
const TOPSPIN = { x: -400 };

describe("the flight", () => {
  it("falls like any ball when it is slow, and air holds back a fast one", () => {
    const dropped = positionAt(fly(ball({}, {}, 1), 0.2), 0.2);
    expect(1 - dropped.z).toBeCloseTo((9.81 * 0.2 ** 2) / 2, 2);
    const fast = fly(ball({ y: 15 }, {}, 5), 0.2).balls.at(-1)!;
    expect(fast.velocity.y).toBeLessThan(13);
    expect(fast.velocity.y).toBeGreaterThan(10);
  });

  it("dips with topspin, and bends to the side with sidespin", () => {
    const end = (spin: Partial<Vec>): Vec => positionAt(fly(ball({ y: 5 }, spin, 2), 0.4), 0.4);
    expect(end(TOPSPIN).z).toBeLessThan(end({}).z - 0.03);
    expect(end({ z: 400 }).x).toBeLessThan(-0.05);
    expect(end({ z: -400 }).x).toBeCloseTo(-end({ z: 400 }).x, 6);
  });

  it("gives the same place between two steps, and stops at the last one", () => {
    const flight = fly(ball({ y: 3 }, {}, 2), 0.1);
    const [a, b] = [positionAt(flight, STEP), positionAt(flight, 2 * STEP)];
    expect(positionAt(flight, 1.5 * STEP).y).toBeCloseTo((a.y + b.y) / 2, 9);
    expect(positionAt(flight, 99)).toEqual(flight.balls.at(-1)!.position);
  });
});

describe("the bounce", () => {
  it("comes back up a bit less than three quarters of the way, and touches exactly at the table", () => {
    const { bounces, balls } = fly(ball({}, {}, BALL.radius + 0.3), 0.6);
    expect(bounces).toHaveLength(1);
    expect(bounces[0]!.ball.position.z).toBe(BALL.radius);
    const top = Math.max(...balls.filter((_, i) => i * STEP > bounces[0]!.time).map((b) => b.position.z));
    expect((top - BALL.radius) / 0.3).toBeGreaterThan(0.68);
    expect((top - BALL.radius) / 0.3).toBeLessThan(0.78);
    // Never inside the table.
    expect(Math.min(...balls.map((b) => b.position.z))).toBeGreaterThanOrEqual(BALL.radius - 1e-9);
  });

  it("kicks forward with topspin, and pays for it with spin", () => {
    const flat = bounce(ball({ y: 3, z: -2.5 }));
    const top = bounce(ball({ y: 3, z: -2.5 }, TOPSPIN));
    expect(flat.velocity.y).toBeLessThan(3);
    expect(top.velocity.y).toBeGreaterThan(3.5);
    expect(Math.abs(top.spin.x)).toBeLessThan(400);
  });

  it("never gives the ball more energy than it had", () => {
    const energy = ({ velocity: v, spin: s }: Ball): number =>
      Math.hypot(v.x, v.y, v.z) ** 2 / 2 + (BALL.radius ** 2 * Math.hypot(s.x, s.y, s.z) ** 2) / 3;
    for (const spin of [{}, TOPSPIN, { x: 600, y: 300 }, { x: -900, y: -500, z: 300 }]) {
      const before = ball({ x: 1, y: 4, z: -3 }, spin);
      expect(energy(bounce(before))).toBeLessThan(energy(before));
    }
  });

  it("rolls when the grip is enough: the lowest point then lies still", () => {
    const { velocity, spin } = bounce(ball({ y: 0.5, z: -3 }));
    expect(velocity.y + BALL.radius * spin.x).toBeCloseTo(0, 9);
  });

  it("only happens over the table", () => {
    const beside = { ...ball({ z: -2 }), position: { x: 0.9, y: 0.5, z: 0.1 } };
    expect(fly(beside, 0.4).bounces).toHaveLength(0);
  });
});
