// The men and the women of one event. With both, their lists stand beside each other or slide, and
// Both / Men / Women chooses. With one of them there is one list and nothing to choose.

import { type GenderSwitch, genderSwitch, replaceSwitch } from "@/components/gender-columns";
import type { Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { GENDER_LABEL } from "@/stats/players";
import type { EventMatch, PlayerTally } from "./event-matches";

/** What the page shows of the men or the women. Only for those who played. */
export interface Side {
  gender: Gender;
  matches: EventMatch[];
  players: PlayerTally[];
}

/** Looks up a side. An empty one for those who did not play. */
export type SideOf = (gender: Gender) => Side;

export const sideFinder =
  (sides: Side[]): SideOf =>
  (gender) =>
    sides.find((side) => side.gender === gender) ?? { gender, matches: [], players: [] };

/**
 * The switch, or null for an event of only men or only women. Then the same place
 * says which of the two it is: a switch with one choice would do nothing, and without its row the
 * small tabs would jump on the way from the Events page.
 */
export function sideSwitch(sides: Side[]): GenderSwitch | null {
  if (sides.length > 1) return genderSwitch();
  const [only] = sides;
  replaceSwitch(only ? el("p", { className: "only-side", text: `${GENDER_LABEL[only.gender]} only` }) : null);
  return null;
}
