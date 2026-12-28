// Turns a flick of the ball into a good shot: over the net, and on the far half of the table.
//
// The flick only says where to and how hard. The launch is then worked out backwards: which
// speed and direction land there, with this spin, after this time?

import { BALL, type Ball, type Flight, fly, GRAVITY, NET, netClearance, positionAt, TABLE, type Vec } from "./physics";

/** Where the flick wants to go: sideways per step away (0 is straight up the screen), and how hard, 0 to 1. */
export interface Aim {
  side: number;
  power: number;
}

/** What the hand did, in pixels of the page. y grows downwards. */
export interface Gesture {
  /** Speed at the moment of letting go, per second. */
  speed: { x: number; y: number };
  /** From where the ball lay to where it was let go. */
  moved: { x: number; y: number };
}

/** Flicks slower than this count as letting go. From the second one on it is full power. */
const SLOW = 220;
const FAST = 2600;
/** Letting go this far from the start is a shot too, a soft one. */
const PULLED = 60;
/** More sideways than this is held back to it. */
const MOST_SIDE = 2;

const clamp = (value: number, low: number, high: number): number => Math.min(Math.max(value, low), high);

const sideOf = (x: number, up: number): number =>
  up > 0 ? clamp(x / up, -MOST_SIDE, MOST_SIDE) : clamp(x / 200, -MOST_SIDE, MOST_SIDE);

/**
 * A flick goes where the hand was going. Without one, the ball follows the way it was carried, or
 * shoots away from where it was pulled back to, like a slingshot. Nothing for a tiny move.
 */
export function aimOf({ speed, moved }: Gesture): Aim | undefined {
  const fast = Math.hypot(speed.x, speed.y);
  if (fast >= SLOW) return { side: sideOf(speed.x, -speed.y), power: clamp((fast - SLOW) / (FAST - SLOW), 0, 1) };
  const far = Math.hypot(moved.x, moved.y);
  if (far < PULLED) return undefined;
  const back = moved.y > 0 ? -1 : 1;
  return { side: sideOf(moved.x * back, -moved.y * back), power: clamp(far / 800, 0, 0.4) };
}

/** A harder shot lands deeper. */
export const landingDepth = (power: number): number => 2.1 + 0.3 * power;
/** Nor closer to a side line than this. */
const MARGIN = 0.16;
export const insideLines = (x: number): number => clamp(x, MARGIN - TABLE.width / 2, TABLE.width / 2 - MARGIN);

const TURNS = 2 * Math.PI;

/**
 * Topspin, and sidespin to one side by chance. The side part has two halves: one around the
 * upright axis bends the flight, one around the line of flight makes the bounce kick. Both go the same way.
 */
export function spinOf(power: number, random: () => number): Vec {
  const topspin = 45 + 35 * power + 10 * random();
  const side = (random() < 0.5 ? -1 : 1) * (60 + 30 * random());
  return { x: -topspin * TURNS, y: side * 0.6 * TURNS, z: -side * TURNS };
}

/** Seconds until the bounce: a soft shot floats, a hard one is flat and fast. */
export const flightTime = (power: number): number => 0.58 - 0.14 * power;

/** The least space over the net, so it is plain to see that the ball goes over. */
const OVER_NET = 0.05;

/** The start speed that lands on the target after this time. */
function launchSpeed(from: Vec, target: Vec, spin: Vec, time: number): Vec {
  // Without air this would be exact. Then correct by how far it lands off, a few times.
  const v = {
    x: (target.x - from.x) / time,
    y: (target.y - from.y) / time,
    z: (target.z - from.z) / time + (GRAVITY * time) / 2,
  };
  for (let i = 0; i < 12; i++) {
    const end = freeFlight({ position: from, velocity: v, spin }, time);
    const off = { x: target.x - end.x, y: target.y - end.y, z: target.z - end.z };
    v.x += off.x / time;
    v.y += off.y / time;
    v.z += off.z / time;
    if (Math.hypot(off.x, off.y, off.z) < 1e-4) break;
  }
  return v;
}

/** Where the ball is after this time if there were no table. */
function freeFlight(ball: Ball, time: number): Vec {
  // Lifted out of reach of the table: the air is the same up there.
  const lift = 100;
  const high = { ...ball, position: { ...ball.position, z: ball.position.z + lift } };
  const end = positionAt(fly(high, time), time);
  return { ...end, z: end.z - lift };
}

/** The flight, from the hand to well past the end of the table. */
export function shoot(from: Vec, landing: { x: number; y: number }, spin: Vec, time: number): Flight {
  const target = { x: insideLines(landing.x), y: clamp(landing.y, NET.y + 0.3, TABLE.length - 0.2), z: BALL.radius };
  // Too flat for the net? Then give it more time, so it goes higher.
  for (let seconds = time; ; seconds += 0.02) {
    const flight = fly({ position: from, velocity: launchSpeed(from, target, spin, seconds), spin }, seconds + 1);
    if (netClearance(flight) >= OVER_NET || seconds > time + 0.6) return flight;
  }
}
