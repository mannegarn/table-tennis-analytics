// "Show more" under a men's and a women's list that start short. One button for the two, so they
// stay as long as each other. Back on the page, they are as long as you left them (place.ts).

import type { Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { savedPlace } from "@/lib/place";
import { GENDERS } from "@/stats/players";
import type { GenderSwitch } from "./gender-columns";
import "./long-lists.css";

/** A tap adds as many rows as there are, but at least and at most this many. */
const [FEWEST_MORE, MOST_MORE] = [20, 200];

interface LongLists {
  /** Rows per list at the start. */
  first: number;
  /** The lists. They need the class "rows", which place.ts counts. */
  lists: Record<Gender, HTMLElement>;
  /** Everything there is for a list. */
  all: (gender: Gender) => readonly unknown[];
  /** Make one row. added: how many rows of this batch come before it. */
  row: (gender: Gender, index: number, added: number) => Node;
}

/** Returns the button, and draw() to fill both lists again. columns: null for only men or only women. */
export function longLists(
  columns: GenderSwitch | null,
  { first, lists, all, row }: LongLists,
): { button: HTMLButtonElement; draw: () => void } {
  let shown = Math.max(first, ...(savedPlace()?.rows ?? []));
  const inView = (): readonly Gender[] => columns?.shown() ?? GENDERS;
  const button = el("button", { className: "more-btn", text: "Show more", attrs: { type: "button" } });
  /** No button when the list you see has everything. */
  const check = (): void => {
    button.hidden = inView().every((gender) => all(gender).length <= shown);
  };
  /** The rows from this place on. The ones above it stay as they are. */
  const add = (from: number): void => {
    for (const gender of GENDERS) {
      const rows = all(gender)
        .slice(from, shown)
        .map((_, i) => row(gender, from + i, i));
      lists[gender].append(...rows);
    }
    check();
  };
  button.addEventListener("click", () => {
    const from = shown;
    shown += Math.min(MOST_MORE, Math.max(FEWEST_MORE, shown));
    add(from);
    if (!button.hidden) return;
    // The button had the focus, so it goes on to the first new line.
    for (const gender of inView()) {
      const link = lists[gender].children[from]?.querySelector("a");
      if (link) return link.focus({ preventScroll: true });
    }
  });
  columns?.onChange(check);
  return {
    button,
    draw: () => {
      for (const gender of GENDERS) lists[gender].replaceChildren();
      add(0);
    },
  };
}
