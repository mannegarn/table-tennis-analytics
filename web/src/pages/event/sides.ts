// The men and the women of one event. With both, their lists stand beside each other or slide, and
// Both / Men / Women in the top bar chooses. With one of them there is nothing to choose.

import { type GenderSwitch, genderSwitch } from "@/components/gender-columns";
import { infoPair } from "@/components/info-panel";
import { slidingPair } from "@/components/sliding-lists";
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

/** Puts something for each side on the page, under its own small heading. */
export type SidePair = (content: (side: Side) => HTMLElement) => HTMLElement;

/**
 * The switch in the top bar, or null for an event of only men or only women. Then the same place
 * says which of the two it is: a switch with one choice would do nothing, and without its row the
 * small tabs would jump on the way from the Events page.
 */
export function sideSwitch(bar: HTMLElement, sides: Side[]): GenderSwitch | null {
  if (sides.length > 1) return genderSwitch(bar);
  for (const { gender } of sides) {
    const label = el("p", { className: "only-side", text: `${GENDER_LABEL[gender]} only` });
    bar.insertBefore(el("div", { className: "show-toggle" }, [label]), bar.lastElementChild);
  }
  return null;
}

export function sidePair(sides: Side[], columns: GenderSwitch | null): SidePair {
  if (!columns) {
    return (content) =>
      infoPair(sides.map((side) => el("div", {}, [el("h3", { text: GENDER_LABEL[side.gender] }), content(side)])));
  }
  return (content) =>
    slidingPair(columns, (gender) => {
      const side = sides.find((each) => each.gender === gender);
      return side ? content(side) : el("div");
    });
}
