// The place in a ranking, in front of a line. The first three are balls (gender-columns.css).

import { el } from "@/lib/dom";

/** title: said when the mouse rests on it. A place with four digits is smaller (ratings.css). */
export const rankMark = (place: number, title?: string): HTMLElement =>
  el("span", {
    className: `rank num${place <= 3 ? " ball" : place > 999 ? " is-long" : ""}`,
    text: String(place),
    attrs: title ? { title } : {},
  });

/** For the line itself: it gives the ball its colour. */
export const podiumClass = (place: number | undefined): string =>
  place !== undefined && place <= 3 ? `podium rank-${place}` : "";
