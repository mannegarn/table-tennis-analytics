// The purple header with the two search boxes: the first player left of the net, the second on the right.

import { createPlayerSearch } from "@/components/search";
import type { PlayerEntry } from "@/data/types";
import { el } from "@/lib/dom";

/** The first or the second player. */
export type Slot = 0 | 1;

export interface Picker {
  element: HTMLElement;
  /** Set the hints, and offer only players who can play the one already there. */
  update: (selected: PlayerEntry[]) => void;
  focus: (slot: Slot) => void;
}

const LABELS = ["First player", "Second player"] as const;

function hint(slot: Slot, selected: PlayerEntry[]): string {
  const player = selected[slot];
  if (player) return `Swap ${player.name} for…`;
  return selected.length > 0 ? "Add opponent" : `${LABELS[slot]}: name or country`;
}

/** beside stands next to the title: a line of help, or the link back to the lists. */
export function createPicker(
  players: PlayerEntry[],
  beside: HTMLElement,
  onPick: (slot: Slot, player: PlayerEntry) => void,
): Picker {
  const boxes = ([0, 1] as const).map((slot) => ({
    slot,
    search: createPlayerSearch(players, (player) => onPick(slot, player), LABELS[slot]),
  }));
  const element = el("section", { className: "table-hero picker" }, [
    el("h1", { text: "Head to head" }),
    beside,
    el(
      "div",
      { className: "picker-boxes" },
      boxes.map(({ search }) => search.element),
    ),
  ]);
  const update = (selected: PlayerEntry[]): void => {
    for (const { slot, search } of boxes) {
      search.setHint(hint(slot, selected));
      // Men and women are rated apart, so the other player decides.
      search.setGender(selected[slot === 0 ? 1 : 0]?.gender ?? null);
    }
  };
  update([]);
  return { element, update, focus: (slot) => boxes[slot]?.search.focus() };
}
