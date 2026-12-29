// How the ball is turned, as the three directions its own axes point to.

import { cross, type Vec } from "./physics";

export type Turn = readonly [Vec, Vec, Vec];

/** Turn by this angle around this axis. The axis is one long. */
function around(v: Vec, axis: Vec, angle: number): Vec {
  const cos = Math.cos(angle);
  const sin = Math.sin(angle);
  const side = cross(axis, v);
  const along = (axis.x * v.x + axis.y * v.y + axis.z * v.z) * (1 - cos);
  return {
    x: v.x * cos + side.x * sin + axis.x * along,
    y: v.y * cos + side.y * sin + axis.y * along,
    z: v.z * cos + side.z * sin + axis.z * along,
  };
}

/** Turned with this spin (radians per second) for some seconds. */
export function turned(turn: Turn, spin: Vec, seconds: number): Turn {
  const size = Math.hypot(spin.x, spin.y, spin.z);
  if (size === 0 || seconds === 0) return turn;
  const axis = { x: spin.x / size, y: spin.y / size, z: spin.z / size };
  const [a, b, c] = turn;
  const angle = size * seconds;
  return [around(a, axis, angle), around(b, axis, angle), around(c, axis, angle)];
}

/** Not turned at all. */
export const STRAIGHT: Turn = [
  { x: 1, y: 0, z: 0 },
  { x: 0, y: 1, z: 0 },
  { x: 0, y: 0, z: 1 },
];

/** Turned some part of the way to another turn, by the shortest way. A part of 1 is all of it. */
export function towards(turn: Turn, goal: Turn, part: number): Turn {
  // Where each axis has to go. Together they give the one axis and the angle for all three.
  let [x, y, z, along] = [0, 0, 0, 0];
  for (const [i, from] of turn.entries()) {
    const to = goal[i]!;
    const side = cross(from, to);
    x += side.x / 2;
    y += side.y / 2;
    z += side.z / 2;
    along += from.x * to.x + from.y * to.y + from.z * to.z;
  }
  const sin = Math.hypot(x, y, z);
  const angle = Math.atan2(sin, (along - 1) / 2);
  if (angle < 0.002) return goal;
  // Half a turn away, every way is the shortest one.
  const axis = sin < 1e-6 ? { x: 0, y: 0, z: 1 } : { x: x / sin, y: y / sin, z: z / sin };
  return turned(turn, { x: axis.x * angle, y: axis.y * angle, z: axis.z * angle }, part);
}

/** Rolled over the table by this much, without sliding. */
export const rolled = (turn: Turn, dx: number, dy: number, radius: number): Turn =>
  turned(turn, { x: -dy / radius, y: dx / radius, z: 0 }, 1);

/** A point of the ball, given in its own axes, as it is turned now. */
export const pointOn = ([a, b, c]: Turn, x: number, y: number, z: number): Vec => ({
  x: a.x * x + b.x * y + c.x * z,
  y: a.y * x + b.y * y + c.y * z,
  z: a.z * x + b.z * y + c.z * z,
});
