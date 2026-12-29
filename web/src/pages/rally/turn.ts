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

/** Rolled over the table by this much, without sliding. */
export const rolled = (turn: Turn, dx: number, dy: number, radius: number): Turn =>
  turned(turn, { x: -dy / radius, y: dx / radius, z: 0 }, 1);

/** A point of the ball, given in its own axes, as it is turned now. */
export const pointOn = ([a, b, c]: Turn, x: number, y: number, z: number): Vec => ({
  x: a.x * x + b.x * y + c.x * z,
  y: a.y * x + b.y * y + c.y * z,
  z: a.z * x + b.z * y + c.z * z,
});
