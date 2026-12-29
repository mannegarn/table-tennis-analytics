import { describe, expect, it } from "vitest";
import { cameraFor, project, raised, scaleAt } from "./camera";
import { Catch, heldAt, home, RollBack } from "./hand";
import { BALL, NET, overTable, STEP, TABLE } from "./physics";

const SCREENS = [
  [1200, 630],
  [1366, 850],
  [375, 812],
  [812, 375],
  [768, 1024],
  [2560, 1080],
] as const;

describe.each(SCREENS)("the camera at %i x %i", (width, height) => {
  const camera = cameraFor(width, height);

  it("shows the net and the far edge, with the ball on the near half", () => {
    const post = project(camera, { x: TABLE.width / 2 + NET.overhang, y: NET.y, z: NET.height });
    expect(post.x).toBeLessThan(width);
    const far = project(camera, { x: 0, y: TABLE.length, z: 0 }).y;
    const ball = project(camera, home()).y;
    expect(far).toBeGreaterThan(height * 0.45);
    expect(ball).toBeGreaterThan(far);
    expect(ball).toBeLessThan(height * 0.95);
  });

  it("shows the whole near edge of the table, also while the camera rises", () => {
    for (const part of [0, 0.5, 1]) {
      const corner = project(raised(camera, part), { x: TABLE.width / 2, y: 0, z: -TABLE.thick });
      expect(corner.x).toBeLessThan(width);
      expect(corner.y).toBeLessThan(height);
    }
  });

  it("shows more of the far half from higher up, without a jump at the start", () => {
    expect(raised(camera, 0)).toEqual(camera);
    const free = (view: typeof camera): number =>
      project(view, { x: 0, y: NET.y, z: NET.height }).y - project(view, { x: 0, y: TABLE.length, z: 0 }).y;
    expect(free(raised(camera, 1))).toBeGreaterThanOrEqual(free(camera));
    expect(free(raised(camera, 1))).toBeGreaterThan(camera.ball * scaleAt(camera, TABLE.length));
  });

  it("the ball stays under the pointer, over the table and in front of the net", () => {
    const start = project(camera, { ...home(), z: 0 });
    expect(heldAt(camera, start.x, start.y).position.y).toBeCloseTo(home().y);
    for (const [dx, dy] of [
      [30, -20],
      [-40, -35],
      [10, 8],
    ] as const) {
      const { position } = heldAt(camera, start.x + dx, start.y + dy);
      const back = project(camera, { ...position, z: position.z - BALL.radius });
      expect(back.x).toBeCloseTo(start.x + dx, 3);
      expect(back.y).toBeCloseTo(start.y + dy, 3);
    }
    for (const [x, y] of [
      [-50, -50],
      [width + 50, height + 50],
      [width / 2, 0],
    ] as const) {
      const { position } = heldAt(camera, x, y);
      expect(overTable(position)).toBe(true);
      expect(position.y).toBeLessThan(NET.y - 0.2);
      expect(position.z).toBeGreaterThanOrEqual(BALL.radius);
    }
  });
});

it("a ball that is let go drops, hops, and is soon back in its place", () => {
  const back = new RollBack({ x: -0.5, y: 1, z: 0.25 });
  const hits: number[] = [];
  let steps = 0;
  while (!back.done && steps < 5000) {
    const hit = back.step(STEP);
    if (hit > 0) hits.push(hit);
    expect(back.position.z).toBeGreaterThanOrEqual(BALL.radius);
    steps++;
  }
  expect(steps * STEP).toBeLessThan(1.5);
  expect(hits.length).toBeGreaterThan(1);
  expect(hits).toEqual([...hits].sort((a, b) => b - a));
});

it("the hand catches the serve softly: over the table all the way, and it ends in its place", () => {
  const hand = new Catch({ x: 0.1, y: 0.55, z: 0.2 }, { x: -0.8, y: -2, z: 0 });
  let seconds = 0;
  for (; !hand.done && seconds < 3; seconds += 1 / 500) {
    hand.step(1 / 500);
    expect(hand.position.y).toBeGreaterThan(0.1);
    expect(hand.position.z).toBeGreaterThanOrEqual(BALL.radius);
  }
  expect(seconds).toBeLessThan(1.5);
  expect(hand.position.x).toBeCloseTo(home().x, 2);
  expect(hand.position.y).toBeCloseTo(home().y, 2);
});
