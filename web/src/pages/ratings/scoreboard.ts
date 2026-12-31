// The part of the header that holds the controls. A phone has room there for the
// order, the filters and the month. Details and Show inactive then go to the
// top of the filter menu, so the first players are on the first screen. The controls
// themselves move: there is only one of each.

import { phone } from "@/components/filter-sheet";
import { el } from "@/lib/dom";
import { INACTIVE_DAYS } from "@/stats/players";

interface Controls {
  sort: HTMLElement;
  switches: HTMLElement[];
  /** The filters and the month. */
  tools: HTMLElement[];
}

/** menuTop is the place at the top of the filter menu. */
export function createScoreboard({ sort, switches, tools }: Controls, menuTop: HTMLElement): HTMLElement {
  const switchRow = el("div", { className: "switches" }, switches);
  const foot = el("div", { className: "control-foot" }, [el("div", { className: "filter-tools" }, tools)]);
  const board = el("div", { className: "controls" }, [sort, foot]);
  // On a computer the text under the title says this.
  const help = el("p", {
    className: "f-help",
    text: `Inactive: no match in the last ${INACTIVE_DAYS} days.`,
  });
  const place = (): void => {
    if (phone().matches) {
      menuTop.replaceChildren(switchRow, help);
    } else {
      menuTop.replaceChildren();
      foot.prepend(switchRow);
    }
  };
  place();
  phone().addEventListener("change", place);
  return board;
}
