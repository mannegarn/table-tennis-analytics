import { describe, expect, it } from "vitest";
import { cameraFor } from "./camera";
import { heldAt, home } from "./hand";
import { NET, netClearance, positionAt, TABLE, type Vec } from "./physics";
import { aimOf, flightTime, landingDepth, shoot, spinOf } from "./shot";

const none = { x: 0, y: 0 };
const flick = (x: number, y: number) => aimOf({ speed: { x, y }, moved: none });

describe("the aim of a flick", () => {
  it("goes where the hand was going, and a faster hand gives a harder shot", () => {
    expect(flick(0, -1000)?.side).toBeCloseTo(0);
    expect(flick(500, -1000)?.side).toBe(0.5);
    expect(flick(-500, -1000)?.side).toBe(-0.5);
    expect(flick(0, -2000)!.power).toBeGreaterThan(flick(0, -800)!.power);
    expect(flick(0, -9000)!.power).toBe(1);
  });

  it("holds back a flick to the side or down, and keeps its side", () => {
    for (const y of [-1, 0, 900]) {
      expect(flick(1500, y)!.side).toBe(2);
      expect(flick(-1500, y)!.side).toBe(-2);
    }
    expect(flick(0, 1500)!.side).toBeCloseTo(0);
  });

  it("without a flick: carried forward, or pulled back like a slingshot, or nothing", () => {
    const pull = (x: number, y: number) => aimOf({ speed: none, moved: { x, y } });
    expect(pull(50, -100)!.side).toBe(0.5);
    expect(pull(50, 100)!.side).toBe(-0.5);
    expect(pull(10, -20)).toBeUndefined();
    expect(aimOf({ speed: { x: 100, y: -100 }, moved: none })).toBeUndefined();
  });
});

describe("the shot", () => {
  // Everywhere the hand can hold the ball, on a computer and on a phone.
  const starts: Vec[] = [home()];
  for (const [width, height] of [
    [1366, 850],
    [375, 812],
    [812, 375],
  ] as const) {
    const camera = cameraFor(width, height);
    for (const x of [0, 0.5, 1]) {
      for (const y of [0, 0.6, 0.8, 1]) starts.push(heldAt(camera, x * width, y * height).position);
    }
  }
  const chances = [() => 0, () => 0.49, () => 0.51, () => 0.999];

  it("always clears the net and first bounces on the far half, inside the lines", () => {
    let shots = 0;
    for (const from of starts) {
      for (const x of [-3, -0.6, -0.2, 0.1, 0.5, 3]) {
        for (const power of [0, 0.5, 1]) {
          for (const chance of chances) {
            const flight = shoot(from, { x, y: landingDepth(power) }, spinOf(power, chance), flightTime(power));
            const { time, ball } = flight.bounces[0]!;
            const { position } = ball;
            const label = JSON.stringify({ from, x, power, position, time });
            expect(netClearance(flight), label).toBeGreaterThan(0.04);
            expect(position.y, label).toBeGreaterThan(NET.y + 0.4);
            expect(position.y, label).toBeLessThan(TABLE.length - 0.15);
            expect(Math.abs(position.x), label).toBeLessThan(TABLE.width / 2 - 0.1);
            expect(time, label).toBeGreaterThan(0.4);
            expect(time, label).toBeLessThan(0.7);
            // It goes on away from the viewer, and leaves the table without a second bounce.
            expect(flight.bounces, label).toHaveLength(1);
            shots++;
          }
        }
      }
    }
    expect(shots).toBeGreaterThan(2000);
  }, 60_000);

  it("leaves the bounce faster forward with topspin than without spin", () => {
    const speeds = [{ x: 0, y: 0, z: 0 }, spinOf(0.5, () => 0.5)].map((spin) => {
      const flight = shoot(home(), { x: 0, y: 2.3 }, spin, 0.5);
      const time = flight.bounces[0]!.time;
      const forward = (at: number): number => (positionAt(flight, at + 0.02).y - positionAt(flight, at).y) / 0.02;
      return { before: forward(time - 0.03), after: forward(time + 0.01) };
    });
    const [flat, topspin] = speeds as [(typeof speeds)[number], (typeof speeds)[number]];
    expect(topspin.after).toBeGreaterThan(flat.after + 0.5);
    expect(topspin.after).toBeGreaterThan(topspin.before);
    expect(flat.after).toBeLessThan(flat.before);
  });

  it("bends and kicks to the side of its sidespin, to either side by chance", () => {
    for (const [chance, way] of [
      [() => 0.4, 1],
      [() => 0.6, -1],
    ] as const) {
      const spin = spinOf(0.5, chance);
      const flight = shoot(home(), { x: home().x, y: 2.3 }, spin, 0.5);
      const time = flight.bounces[0]!.time;
      // It lands straight ahead, so on the way it swings out to the other side, and then back.
      expect((positionAt(flight, time / 2).x - home().x) * way).toBeGreaterThan(0.04);
      expect((positionAt(flight, time + 0.2).x - home().x) * way).toBeLessThan(-0.1);
    }
  });
});
