// The ball in the hand: it stays under the pointer. To the side it moves over the table, up the
// screen it leaves the table and goes forward, down the screen it rolls towards the viewer.
// Let go without a flick, it drops and rolls back to its place.

import { type Camera, HOME, scaleAt } from "./camera";
import { BALL, GRAVITY, type Vec } from "./physics";

export const home = (): Vec => ({ ...HOME, z: BALL.radius });

/** As far as the arm reaches. All of it is over the table and in front of the net. */
const REACH = { side: 0.68, near: 0.06, forward: 1.05 };

/** Where the ball is in the hand, with its lowest point at this place on the screen. */
export function heldAt(camera: Camera, x: number, y: number): { position: Vec; atEnd: boolean } {
  const { focal, back, eye, horizon } = camera;
  const row = Math.max(y - horizon, 1);
  // On the table, the row alone gives the distance.
  let away = (focal * eye) / row - back;
  let up = 0;
  if (away > HOME.y) {
    // Past its own place it rises as it goes forward. A higher camera sees more of the way forward.
    const forward = 0.9 * Math.max(eye, 0.6);
    up = (focal * eye - row * (HOME.y + back)) / (focal + forward * row);
    away = HOME.y + forward * up;
    if (away > REACH.forward) up *= (REACH.forward - HOME.y) / (away - HOME.y);
  }
  const atEnd = away >= REACH.forward;
  away = Math.min(Math.max(away, REACH.near), REACH.forward);
  const side = (x - camera.width / 2) / scaleAt(camera, away);
  return {
    position: { x: Math.min(Math.max(side, -REACH.side), REACH.side), y: away, z: up + BALL.radius },
    atEnd,
  };
}

/** Speed that comes back up when it drops by itself. Below QUIET it lies still. */
const HOP = 0.75;
const QUIET = 0.25;
/** How quickly it rolls home. */
const PULL = 11;

/** The ball on its way back to its place. */
export class RollBack {
  private readonly speed: Vec = { x: 0, y: 0, z: 0 };

  constructor(readonly position: Vec) {}

  /** One step of time. Returns the speed at which it hit the table in it, or 0. */
  step(dt: number): number {
    const { position: p, speed: v } = this;
    // A spring that does not overshoot.
    v.x += (PULL * PULL * (HOME.x - p.x) - 2 * PULL * v.x) * dt;
    v.y += (PULL * PULL * (HOME.y - p.y) - 2 * PULL * v.y) * dt;
    p.x += v.x * dt;
    p.y += v.y * dt;
    if (p.z <= BALL.radius && v.z === 0) return 0;
    v.z -= GRAVITY * dt;
    p.z += v.z * dt;
    if (p.z > BALL.radius) return 0;
    const hit = -v.z;
    p.z = BALL.radius;
    v.z = hit > QUIET ? hit * HOP : 0;
    return hit > QUIET ? hit : 0;
  }

  get done(): boolean {
    const { position: p, speed: v } = this;
    const near = Math.hypot(HOME.x - p.x, HOME.y - p.y) < 0.001;
    return near && Math.hypot(v.x, v.y) < 0.01 && v.z === 0 && p.z <= BALL.radius;
  }
}

/** How quickly a caught ball slows down. */
const HOLD = 10;

/** The hand catches the serve: from its flight the ball goes softly to its place, without another bounce. */
export class Catch {
  private readonly speed: Vec;

  constructor(
    readonly position: Vec,
    speed: Vec,
  ) {
    this.speed = { ...speed };
  }

  /** One step of time. It makes no sound, so this is always 0 (see RollBack). */
  step(dt: number): number {
    const { position: p, speed: v } = this;
    const to = home();
    for (const axis of ["x", "y", "z"] as const) {
      // The same spring as in RollBack, also for the height.
      v[axis] += (HOLD * HOLD * (to[axis] - p[axis]) - 2 * HOLD * v[axis]) * dt;
      p[axis] += v[axis] * dt;
    }
    p.z = Math.max(p.z, BALL.radius);
    return 0;
  }

  get done(): boolean {
    const { position: p, speed: v } = this;
    const to = home();
    return Math.hypot(to.x - p.x, to.y - p.y, to.z - p.z) < 0.001 && Math.hypot(v.x, v.y, v.z) < 0.01;
  }
}
