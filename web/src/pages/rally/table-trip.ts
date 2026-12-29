// The table on its wheels: how far away it is while it is wheeled in and out. The way in is the way out,
// backwards: the same steps in the other order.

/** Seconds of the way that this page shows, if the page before or after shows the rest (roll-over in styles/base.css). */
export const PULL_OUT = 0.5;
/** Without that, this page shows all of it. */
export const WHOLE_WAY = 1.1;
/** Seconds in which the table rolls over the other page. The same number is in rally.css and base.css. */
export const ROLL_OVER = 0.7;

const PUSH = 6.7;

/** Metres from its place. It has to be set in motion, so it starts slowly. */
export const goingAway = (seconds: number): number => PUSH * Math.max(seconds, 0) ** 2;

/** The same on the way in, of so many seconds: it comes fast and is braked softly. */
export const arriving = (seconds: number, way: number): number => goingAway(way - Math.max(seconds, 0));
