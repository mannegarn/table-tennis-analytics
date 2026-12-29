// A gold, silver or bronze medal, behind the name of who won it. In a list about one player it
// stands behind the event.
//
// Only for a title or a place on the podium, not for a won match: then it would be everywhere and
// say little. The words beside it say the same ("Winner", "Beat ..."), so a screen reader skips it.

import { svgIcon } from "@/lib/dom";
import "./medal.css";

export type Medal = "gold" | "silver" | "bronze";

const MEDAL_SVG =
  '<svg viewBox="0 0 20 25" aria-hidden="true">' +
  '<path class="medal-ribbon" d="M3 0h5l4.5 9h-5z"/><path class="medal-ribbon is-front" d="M17 0h-5L7.5 9h5z"/>' +
  '<circle class="medal-edge" cx="10" cy="16.5" r="8.5"/><circle class="medal-disc" cx="10" cy="16.5" r="6.8"/>' +
  '<path class="medal-shine" d="M5.3 15.5a5 5 0 0 1 4.2-4.1"/></svg>';

/** Puts the medal at the end of this element, and gives the element back. */
export function withMedal(element: HTMLElement, medal: Medal): HTMLElement {
  element.classList.add("has-medal");
  element.append(svgIcon(`medal is-${medal}`, MEDAL_SVG));
  return element;
}
