// The table on its wheels: how far away it is while it is wheeled in and out.

/** Seconds until the table stands in its place. */
export const ARRIVE = 1.6;
/** Seconds of the way out that this page shows. Then the next page takes over (styles/base.css). */
export const PULL_OUT = 0.7;
/** Without that, this page shows all of it. */
export const WHOLE_WAY = 1.5;

const START = 15;
const PUSH = 3.4;

/** Metres from its place. It comes fast and is braked softly. */
export const arriving = (seconds: number): number => START * (1 - Math.min(Math.max(seconds / ARRIVE, 0), 1)) ** 2.4;

/** It has to be set in motion, so it starts slowly. */
export const goingAway = (seconds: number): number => PUSH * Math.max(seconds, 0) ** 2;
