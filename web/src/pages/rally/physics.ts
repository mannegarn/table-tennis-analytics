// How a table tennis ball flies and bounces. Real units: metres, seconds, kilograms.
//
// x is to the right, y away from the viewer, z up. The table lies at z = 0. Its near edge is at
// y = 0 and its middle line at x = 0. A position is the centre of the ball, so a ball on the
// table has z = BALL.radius. Spin is in radians per second, around the axis it points along.

export interface Vec {
  x: number;
  y: number;
  z: number;
}

export interface Ball {
  position: Vec;
  velocity: Vec;
  spin: Vec;
}

/** `thick` is the table top, seen from the front. */
export const TABLE = { length: 2.74, width: 1.525, thick: 0.035 };
/** It stands across the middle of the table and sticks out at both sides. */
export const NET = { y: TABLE.length / 2, height: 0.1525, overhang: 0.1525 };
export const BALL = { radius: 0.02, mass: 0.0027 };

export const GRAVITY = 9.81;
const AIR_DENSITY = 1.2;
const DRAG = 0.45;
/** How strongly spin bends the flight. 1 is real life: over one table that is hard to see on a small screen. */
const BEND = 2;
/** Height of a bounce: the part of the speed downwards that comes back up. */
const RESTITUTION = 0.88;
/** Grip of the table on the ball. More grip turns more spin into speed. */
const FRICTION = 0.25;

/** The path is worked out in steps of this length, whatever the speed of the screen. */
export const STEP = 1 / 500;

const length = (v: Vec): number => Math.hypot(v.x, v.y, v.z);

export const cross = (a: Vec, b: Vec): Vec => ({
  x: a.y * b.z - a.z * b.y,
  y: a.z * b.x - a.x * b.z,
  z: a.x * b.y - a.y * b.x,
});

/** Gravity, the drag of the air, and the Magnus force: a spinning ball bends its path. */
function acceleration({ velocity: v, spin }: Ball): Vec {
  const speed = length(v);
  const turning = length(spin);
  const air = (AIR_DENSITY * Math.PI * BALL.radius ** 2) / (2 * BALL.mass);
  const drag = -air * DRAG * speed;
  const total = { x: drag * v.x, y: drag * v.y, z: drag * v.z - GRAVITY };
  if (turning > 0 && speed > 0) {
    // The faster the surface turns compared with the flight, the more it bends.
    const lift = 1 / (2 + speed / (BALL.radius * turning));
    const force = cross(spin, v);
    const size = (BEND * air * lift * speed) / turning;
    total.x += size * force.x;
    total.y += size * force.y;
    total.z += size * force.z;
  }
  return total;
}

function move(ball: Ball, dt: number): Ball {
  const { position: p, velocity: v, spin } = ball;
  const a = acceleration(ball);
  const half = (dt * dt) / 2;
  return {
    position: { x: p.x + v.x * dt + a.x * half, y: p.y + v.y * dt + a.y * half, z: p.z + v.z * dt + a.z * half },
    velocity: { x: v.x + a.x * dt, y: v.y + a.y * dt, z: v.z + a.z * dt },
    spin,
  };
}

/**
 * The ball leaves the table. The table grips the lowest point of the ball: topspin pushes it
 * forward and sidespin pushes it to the side. It slides, unless the grip is enough to make it roll.
 */
export function bounce({ position, velocity: v, spin }: Ball): Ball {
  const r = BALL.radius;
  // How fast the lowest point of the ball moves over the table.
  const slide = { x: v.x - r * spin.y, y: v.y + r * spin.x };
  const speed = Math.hypot(slide.x, slide.y);
  // 2/5 of the slide is what makes a hollow ball roll.
  const push = Math.min(0.4 * speed, FRICTION * (1 + RESTITUTION) * Math.abs(v.z));
  const dx = speed > 0 ? (-push * slide.x) / speed : 0;
  const dy = speed > 0 ? (-push * slide.y) / speed : 0;
  const twist = 1.5 / r;
  return {
    position: { ...position, z: r },
    velocity: { x: v.x + dx, y: v.y + dy, z: Math.abs(v.z) * RESTITUTION },
    spin: { x: spin.x + twist * dy, y: spin.y - twist * dx, z: spin.z },
  };
}

/** True above the table, and not beside it or past its end. */
export const overTable = ({ x, y }: Vec): boolean => Math.abs(x) <= TABLE.width / 2 && y >= 0 && y <= TABLE.length;

export interface Bounce {
  /** Seconds after the start. */
  time: number;
  /** The ball as it touches the table, before the bounce. */
  ball: Ball;
}

/** The whole flight, one ball per STEP. */
export interface Flight {
  balls: Ball[];
  bounces: Bounce[];
}

export function fly(start: Ball, seconds: number): Flight {
  const balls = [start];
  const bounces: Bounce[] = [];
  let ball = start;
  for (let i = 1; i <= Math.ceil(seconds / STEP); i++) {
    let next = move(ball, STEP);
    const low = next.position.z - BALL.radius;
    if (low < 0 && next.velocity.z < 0 && ball.position.z >= BALL.radius && overTable(next.position)) {
      // It touched the table inside this step: go to that moment, bounce, then do the rest.
      const high = ball.position.z - BALL.radius;
      const part = STEP * (high / (high - low));
      const touch = move(ball, part);
      touch.position.z = BALL.radius;
      bounces.push({ time: (i - 1) * STEP + part, ball: touch });
      next = move(bounce(touch), STEP - part);
    }
    ball = next;
    balls.push(ball);
  }
  return { balls, bounces };
}

/** Where the ball is at any moment, between two steps too. */
export function positionAt({ balls }: Flight, time: number): Vec {
  const at = Math.min(Math.max(time / STEP, 0), balls.length - 1);
  const from = balls[Math.floor(at)]!.position;
  const to = balls[Math.ceil(at)]!.position;
  const part = at % 1;
  const mix = (a: number, b: number): number => a + (b - a) * part;
  return { x: mix(from.x, to.x), y: mix(from.y, to.y), z: mix(from.z, to.z) };
}

/** Space between the net and the ball as it crosses, to either side. Below 0 it hits the net. */
export function netClearance({ balls }: Flight): number {
  const isFar = ({ position }: Ball): boolean => position.y >= NET.y;
  const after = balls.findIndex((ball) => isFar(ball) !== isFar(balls[0]!));
  if (after < 1) return Number.NEGATIVE_INFINITY;
  // Exactly at the net, between two steps: serve.ts compares hits that are almost the same.
  const [a, b] = [balls[after - 1]!.position, balls[after]!.position];
  const over = a.z + ((NET.y - a.y) / (b.y - a.y)) * (b.z - a.z);
  return over - BALL.radius - NET.height;
}
