// The points of every set, "11–8 9–11 11–5", on a small line under a match. The sets won by the
// player named first are darker, so the way the match went can be read at a glance.

import { el } from "@/lib/dom";
import { formatScore } from "@/lib/format";
import "./set-points.css";

/** sets: as in the data, "11-8 9-11". Without it there is no line. flip: the points of the other player first. */
export function setPoints(sets: string | null | undefined, flip = false): HTMLElement | null {
  if (!sets) return null;
  const parts = sets.split(" ").map((set) => {
    const [own = 0, other = 0] = set.split("-").map(Number);
    const won = flip ? other > own : own > other;
    return el("span", { className: won ? "is-won" : "", text: formatScore(set, flip) });
  });
  // Spaces between them, for a screen reader and for copying.
  return el(
    "small",
    { className: "set-points num" },
    parts.flatMap((part, at) => (at === 0 ? [part] : [document.createTextNode(" "), part])),
  );
}
