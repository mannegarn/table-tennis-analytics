// The purple header is the table: the first player left of the net, the second on the right.
// A side without a player has a search box. "Change" on a card brings that box back in its place.

import { createPlayerSearch } from "@/components/search";
import type { Gender, PlayerEntry } from "@/data/types";
import { el } from "@/lib/dom";
import { playerCard } from "./player-card";

/** The first or the second player. */
export type Slot = 0 | 1;

export interface Picker {
  element: HTMLElement;
  /** Put the players on their sides, and offer only players who can play the one already there. */
  update: (selected: PlayerEntry[]) => void;
  /** Go to the search box of a side without a player. */
  focus: (slot: Slot) => void;
  /** Go to the two players. What was pressed is gone after a pick, so the next Tab starts here. */
  focusPlayers: () => void;
}

interface PickerOptions {
  players: PlayerEntry[];
  /** Next to the title: a line of help, or the link back to the lists. */
  beside: HTMLElement;
  onPick: (slot: Slot, player: PlayerEntry) => void;
  onRemove?: (player: PlayerEntry) => void;
}

interface Side {
  element: HTMLElement;
  /** Another player or none, the text in the empty box, and who can be found. */
  update: (player: PlayerEntry | undefined, hint: string, gender: Gender | null) => void;
  focus: () => void;
}

const LABELS = ["First player", "Second player"] as const;

function hint(slot: Slot, selected: PlayerEntry[]): string {
  const player = selected[slot];
  if (player) return `Swap ${player.name} for…`;
  return selected.length > 0 ? "Add opponent" : `${LABELS[slot]}: name or country`;
}

function createSide(slot: Slot, { players, onPick, onRemove }: PickerOptions): Side {
  const search = createPlayerSearch(players, (player) => onPick(slot, player), LABELS[slot]);
  const element = el("div", { className: "side" }, [search.element]);
  let shown: PlayerEntry | undefined;

  const setSearching = (searching: boolean): void => {
    element.classList.toggle("is-searching", searching);
  };
  const openSearch = (): void => {
    setSearching(true);
    search.focus();
  };
  // Without a pick the card comes back. In another window the box keeps the focus, and so it stays.
  search.element.addEventListener("focusout", () => {
    if (!search.element.contains(document.activeElement)) setSearching(false);
  });
  search.element.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !shown) return;
    setSearching(false);
    element.querySelector<HTMLElement>(".card-change")?.focus();
  });

  return {
    element,
    update(player, text, gender) {
      search.setHint(text);
      search.setGender(gender);
      if (player === shown) return; // The card stays as it is, also when the other side changes.
      shown = player;
      // Said here too: not every browser reports that a box lost the focus when it moves in the page.
      setSearching(false);
      const card = player ? playerCard(player, slot + 1, openSearch, () => onRemove?.(player)) : null;
      element.replaceChildren(...(card ? [card] : []), search.element);
    },
    focus: search.focus,
  };
}

export function createPicker(options: PickerOptions): Picker {
  const sides = ([0, 1] as const).map((slot) => ({ slot, ...createSide(slot, options) }));
  const table = el(
    "div",
    { className: "sides", attrs: { role: "group", "aria-label": "The two players", tabindex: "-1" } },
    sides.map(({ element }) => element),
  );
  const update = (selected: PlayerEntry[]): void => {
    for (const { slot, ...side } of sides) {
      // Men and women are rated apart, so the other player decides.
      side.update(selected[slot], hint(slot, selected), selected[slot === 0 ? 1 : 0]?.gender ?? null);
    }
  };
  update([]);
  return {
    element: el("section", { className: "table-hero picker" }, [
      el("h1", { text: "Head to head" }),
      options.beside,
      table,
    ]),
    update,
    focus: (slot) => sides[slot]?.focus(),
    focusPlayers: () => table.focus({ preventScroll: true }),
  };
}
