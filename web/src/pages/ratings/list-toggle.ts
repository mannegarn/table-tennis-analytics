// Both / Men / Women in the top bar, and the two lists that slide (deck.ts).

import { slidingPill } from "@/components/sliding-pill";
import { el } from "@/lib/dom";
import { GENDER_LABEL } from "@/stats/players";
import type { Board } from "./board";
import { createDeck } from "./deck";
import { type BoardShow, SHOWS, type ViewState } from "./view/board-view";

const LABELS: Record<BoardShow, string> = { both: "Both", ...GENDER_LABEL };

/** From this width the two lists fit side by side (the same number in ratings.css). */
const TWO_LISTS = "(min-width: 1020px)";
export const hasRoomForBoth = (): boolean => matchMedia(TWO_LISTS).matches;

interface ListBoxes {
  /** Cuts off what sticks out while the lists slide. */
  deckBox: HTMLElement;
  /** Holds the two lists. */
  boardsBox: HTMLElement;
  men: Board;
  women: Board;
}

/**
 * Both / Men / Women, in the top bar so it is always in reach. With one list
 * at a time the two slide like tabs in an app, at the same place on the page.
 * Narrow screens have no room for Both: they start with the men.
 */
export function listToggle(
  view: ViewState,
  { deckBox, boardsBox, men, women }: ListBoxes,
  onChange: () => void,
): HTMLElement {
  const wide = matchMedia(TWO_LISTS);
  const onScreen = (): BoardShow => (view.show === "both" && !wide.matches ? "men" : view.show);

  const buttons = SHOWS.map((key) => {
    const button = el("button", { className: `show-${key}`, text: LABELS[key], attrs: { type: "button" } });
    button.addEventListener("click", () => pick(key));
    return { key, button };
  });
  const press = (): void => {
    const now = onScreen();
    boardsBox.dataset.show = now;
    for (const { key, button } of buttons) button.setAttribute("aria-pressed", String(key === now));
  };

  const deck = createDeck(deckBox, boardsBox, [men.section, women.section], {
    // Runs for every slide, also after a swipe.
    onChange: (front) => {
      view.show = front === 0 ? "men" : "women";
      press();
      onChange();
    },
    // The red pill in the top bar moves along with the finger.
    onDrag: (part) => {
      const [from, to] = ["men", "women"].map((key) => buttons.find((b) => b.key === key)?.button);
      if (from && to) movePill(from, to, part);
    },
  });
  const layOut = (slide = false): void => {
    press();
    const now = onScreen();
    deck.setOn(now !== "both", now === "women" ? 1 : 0, slide);
  };

  function pick(show: BoardShow): void {
    const before = onScreen();
    if (show === before) return;
    if (show !== "both" && before !== "both") {
      deck.show(show === "women" ? 1 : 0);
      return;
    }
    view.show = show;
    layOut(true);
    onChange();
  }

  men.swap.addEventListener("click", () => pick("women"));
  women.swap.addEventListener("click", () => pick("men"));
  wide.addEventListener("change", () => layOut());

  const group = el(
    "div",
    { className: "seg", attrs: { role: "group", "aria-label": "Which list" } },
    buttons.map(({ button }) => button),
  );
  const movePill = slidingPill(group);
  layOut();
  return el("div", { className: "show-toggle" }, [group]);
}
