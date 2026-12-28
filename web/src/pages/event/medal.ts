// A gold, silver or bronze medal behind a name on the podium. The words under the name say the
// same ("Winner"), so a screen reader skips it.

import { svgIcon } from "@/lib/dom";
import type { Finisher } from "./podium";

/** Both losing semi-finalists get bronze, as table tennis usually does without a match for third place. */
const MEDALS: Record<Finisher["place"], "gold" | "silver" | "bronze" | null> = {
  Winner: "gold",
  "Runner-up": "silver",
  "Third place": "bronze",
  "Semi-finalist": "bronze",
  "Fourth place": null,
};

const MEDAL_SVG =
  '<svg viewBox="0 0 20 25" aria-hidden="true">' +
  '<path class="medal-ribbon" d="M3 0h5l4.5 9h-5z"/><path class="medal-ribbon is-front" d="M17 0h-5L7.5 9h5z"/>' +
  '<circle class="medal-edge" cx="10" cy="16.5" r="8.5"/><circle class="medal-disc" cx="10" cy="16.5" r="6.8"/>' +
  '<path class="medal-shine" d="M5.3 15.5a5 5 0 0 1 4.2-4.1"/></svg>';

export function medal(place: Finisher["place"]): HTMLElement | null {
  const kind = MEDALS[place];
  return kind && svgIcon(`medal is-${kind}`, MEDAL_SVG);
}
