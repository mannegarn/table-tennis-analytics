// The place in a ranking, in front of a line. The first three are balls (gender-columns.css).

import { el } from "@/lib/dom";

export const rankMark = (place: number): HTMLElement =>
  el("span", { className: place <= 3 ? "rank num ball" : "rank num", text: String(place) });

/** For the line itself: it gives the ball its colour. */
export const podiumClass = (place: number | undefined): string =>
  place !== undefined && place <= 3 ? `podium rank-${place}` : "";
