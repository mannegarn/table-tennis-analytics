// The serve that brings the ball to the visitor. As in the rules: it bounces once on the far half,
// goes over the net, and bounces once on the near half.
//
// Only the spin, the start and the second bounce are chosen. The speed of the hit is then worked out
// with the same flight and bounce as every other ball (physics.ts), so the spin decides how the ball
// bends, how high it comes and where it kicks to.

import { HOME } from "./camera";
import { type Ball, type Flight, fly, netClearance, STEP, TABLE, type Vec } from "./physics";

export interface Serve {
  flight: Flight;
  /** Seconds after the hit until the ball is at its highest after the second bounce. There it is caught. */
  end: number;
}

const TURNS = 2 * Math.PI;

/**
 * Turns per second. The ball comes towards the viewer, so x above 0 is topspin and below 0 backspin.
 * side bends the flight (around the upright axis) and kicks at the bounce (around the line of flight).
 */
const SPINS: readonly { top: number; side: number }[] = [
  { top: 50, side: 8 },
  { top: -45, side: 10 },
  { top: 12, side: 50 },
  { top: -22, side: 45 },
];

/** Between low and high, by chance. */
const between = (low: number, high: number, random: () => number): number => low + (high - low) * random();

export function serveSpin(random: () => number): Vec {
  const { top, side } = SPINS[Math.min(Math.floor(random() * SPINS.length), SPINS.length - 1)]!;
  const way = random() < 0.5 ? -1 : 1;
  const strength = between(0.8, 1.15, random);
  return { x: top * strength * TURNS, y: 0.7 * way * side * strength * TURNS, z: way * side * strength * TURNS };
}

/** Longer than any serve takes to reach the viewer. */
const SECONDS = 1.6;

/** What the speed of the hit is chosen for: the place of the second bounce, and the space over the net. */
type Goal = readonly [x: number, y: number, over: number];

function reached(flight: Flight): Goal | undefined {
  const second = flight.bounces[1]?.ball.position;
  return second && [second.x, second.y, netClearance(flight)];
}

/** Solve three equations with three unknowns (Cramer's rule). Each column is one unknown. */
function solve(a: Goal, b: Goal, c: Goal, d: Goal): Goal {
  const size = (p: Goal, q: Goal, r: Goal): number =>
    p[0] * (q[1] * r[2] - q[2] * r[1]) - q[0] * (p[1] * r[2] - p[2] * r[1]) + r[0] * (p[1] * q[2] - p[2] * q[1]);
  const all = size(a, b, c);
  return [size(d, b, c) / all, size(a, d, c) / all, size(a, b, d) / all];
}

interface Hit {
  speed: Goal;
  flight: Flight;
}

/**
 * The hit that reaches the goal. It starts with a guess and corrects it by what a slightly
 * different hit would change (Newton's method). Nothing if it does not get there.
 */
function correct(guess: Goal, position: Vec, spin: Vec, goal: Goal): Hit | undefined {
  const flyWith = ([x, y, z]: Goal): Flight => fly({ position, velocity: { x, y, z }, spin }, SECONDS);
  const NUDGE = 0.01;
  let speed = guess;
  for (let i = 0; i < 25; i++) {
    const flight = flyWith(speed);
    const now = reached(flight);
    if (!now) return undefined;
    const off: Goal = [goal[0] - now[0], goal[1] - now[1], goal[2] - now[2]];
    if (Math.hypot(...off) < 0.002) return { speed, flight };
    const change = (part: 0 | 1 | 2): Goal | undefined => {
      const nudged: [number, number, number] = [...speed];
      nudged[part] += NUDGE;
      const then = reached(flyWith(nudged));
      return then && [(then[0] - now[0]) / NUDGE, (then[1] - now[1]) / NUDGE, (then[2] - now[2]) / NUDGE];
    };
    const [a, b, c] = [change(0), change(1), change(2)];
    if (!a || !b || !c) return undefined;
    const step = solve(a, b, c, off);
    // A big step can leave the table. Small ones get there too.
    const most = Math.min(1, 0.4 / Math.hypot(...step));
    speed = [speed[0] + most * step[0], speed[1] + most * step[1], speed[2] + most * step[2]];
  }
  return undefined;
}

/** Space over the net. Topspin pulls the ball down, so a high one would have to start straight down. */
const HIGH = 0.15;
const LOW = 0.08;

/** So many times the spin is raised, from none to all of it. */
const RAISES = 6;

/**
 * A good hit without spin is easy to guess, one with a lot of spin is not. So start without, and
 * add the spin bit by bit: each hit is a good guess for the next.
 */
function hit(position: Vec, spin: Vec, goal: Goal): Flight {
  let last: Hit | undefined;
  for (let i = 0; i <= RAISES; i++) {
    const part = i / RAISES;
    const guess: Goal = last?.speed ?? [(goal[0] - position.x) / 0.55, -5.2, -2.7];
    const over = HIGH + (goal[2] - HIGH) * part;
    const next = correct(guess, position, { x: spin.x * part, y: spin.y * part, z: spin.z * part }, [
      goal[0],
      goal[1],
      over,
    ]);
    // Then with a little less spin. The tests find no serve that needs it.
    if (!next) break;
    last = next;
  }
  return last!.flight;
}

/** When the ball is at its highest after the second bounce, or has come as near as it may. */
function highestAfter({ balls, bounces }: Flight): number {
  const from = Math.ceil(bounces[1]!.time / STEP) + 1;
  const top = balls.findIndex(({ position, velocity }: Ball, i) => i > from && (velocity.z <= 0 || position.y < 0.3));
  return top * STEP;
}

/** A serve with this spin, from just behind the far end of the table. */
export function serve(spin: Vec, random: () => number): Serve {
  const start = {
    x: between(-0.35, 0.35, random),
    y: TABLE.length + 0.14,
    z: between(0.2, 0.26, random),
  };
  // Before the ball's place, and to the side the spin kicks away from, so it comes up into the hand.
  const aside = -0.004 * (spin.z / TURNS);
  const over = (spin.x > 150 ? LOW : HIGH) + between(-0.015, 0.02, random);
  const goal: Goal = [HOME.x + aside + between(-0.08, 0.05, random), HOME.y + 0.36, over];
  const flight = hit(start, spin, goal);
  return { flight, end: highestAfter(flight) };
}
