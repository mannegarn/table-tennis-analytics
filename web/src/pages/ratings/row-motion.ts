// After another month or another choice the rows slide to their new places, so you can see who
// went up and who went down. Someone who was not on the list fades in.
//
// The lists are drawn again from scratch (board.ts), so this looks where every player was
// before, and starts their new row there. Only transform and opacity change, and only for
// rows near the screen: the graphics card does those alone, also with 900 rows.

import { forgetImagesIn } from "@/lib/lazy";
import { lessMotion } from "@/lib/motion";

const MOVE_MS = 280;
const FADE_MS = 200;
const EASE = "cubic-bezier(0.2, 0.8, 0.2, 1)";

interface OldRow {
  top: number;
  /** Photo and flag. They are already loaded, so the new row does not have to start with a placeholder. */
  pictures: (HTMLImageElement | null)[];
}

const PICTURES = [".avatar", ".flag"];
const picturesOf = (row: HTMLElement): (HTMLImageElement | null)[] =>
  PICTURES.map((name) => row.querySelector<HTMLImageElement>(name));

const rowsOf = (list: HTMLElement): HTMLElement[] => [...list.querySelectorAll<HTMLElement>("[data-player]")];

/** Call it before the lists are drawn again, and what it returns after that. */
export function rowMotion(lists: readonly HTMLElement[]): () => void {
  const still = lessMotion().matches;
  const before = lists.map((list) => {
    const rows = new Map<string, OldRow>();
    for (const row of rowsOf(list)) {
      const top = still ? 0 : row.getBoundingClientRect().top;
      rows.set(row.dataset.player ?? "", { top, pictures: picturesOf(row) });
    }
    return rows;
  });

  return () => {
    lists.forEach((list, i) => {
      // Without the ripple of a new list (ratings.css).
      list.classList.add("is-stepping");
      const rows = rowsOf(list);
      for (const row of rows) keepPictures(row, before[i]?.get(row.dataset.player ?? ""));
      if (still) return;
      const near = (top: number): boolean => top > -200 && top < window.innerHeight + 200;
      // Every place first, then the motion, so the page is laid out only once.
      const moves = rows.map((row) => ({ row, top: row.getBoundingClientRect().top }));
      for (const { row, top } of moves) {
        const old = before[i]?.get(row.dataset.player ?? "");
        if (!old) {
          if (near(top)) row.animate([{ opacity: 0 }, { opacity: 1 }], { duration: FADE_MS, easing: "ease-out" });
        } else if (old.top !== top && (near(old.top) || near(top))) {
          row.animate([{ transform: `translateY(${old.top - top}px)` }, { transform: "none" }], {
            duration: MOVE_MS,
            easing: EASE,
          });
        }
      }
    });
  };
}

function keepPictures(row: HTMLElement, old: OldRow | undefined): void {
  picturesOf(row).forEach((picture, i) => {
    const loaded = old?.pictures[i];
    // data-src: still waiting to come near the screen (src/lib/lazy.ts).
    if (!picture || !loaded || loaded.dataset.src) return;
    if (picture.parentElement) forgetImagesIn(picture.parentElement);
    loaded.classList.remove("is-loaded"); // It has faded in before (player-ui.css).
    picture.replaceWith(loaded);
  });
}
