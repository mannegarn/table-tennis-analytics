// The camera rises for a shot and comes down again with the serve. From low down the net hides the far half.

/** How hard it is pulled to its place. */
const SPRING = 9;

export class Lookout {
  private at = 0;
  private speed = 0;

  /** From 0, the picture at rest, to 1, high up (see raised() in camera.ts). */
  get height(): number {
    return Math.min(Math.max(this.at, 0), 1);
  }

  /** One step of time towards a height. Returns false once it is there. */
  step(goal: number, dt: number): boolean {
    const off = goal - this.at;
    // A spring that does not overshoot, so it starts and stops softly.
    this.speed += (SPRING * SPRING * off - 2 * SPRING * this.speed) * dt;
    this.at += this.speed * dt;
    return Math.abs(off) > 0.001 || Math.abs(this.speed) > 0.001;
  }
}
