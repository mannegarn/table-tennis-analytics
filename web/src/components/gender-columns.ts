// The men's and the women's list of a page: side by side or, with room for one, as two pages
// that slide (deck.ts), with Both / Men / Women in the top bar. The same on every page with lists.

import type { Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { GENDER_LABEL, SHOWS, type Show } from "@/stats/players";
import { createDeck } from "./deck";
import { slidingPill } from "./sliding-pill";
import "./gender-columns.css";

const LABELS: Record<Show, string> = { both: "Both", ...GENDER_LABEL };

/** From this width the two lists fit side by side (the same number in gender-columns.css). */
const TWO_LISTS = "(min-width: 1020px)";
export const hasRoomForBoth = (): boolean => matchMedia(TWO_LISTS).matches;

export interface GenderPanel {
  /** The panel with the title and the list. */
  section: HTMLElement;
  heading: HTMLElement;
  /** Beside the title: how many are on the list, and in what order. */
  count: HTMLElement;
  /** Slides to the other list. Only seen when one list shows at a time. */
  swap: HTMLButtonElement;
}

/** The panel of the men or the women around a list. */
export function genderPanel(gender: Gender, list: HTMLElement): GenderPanel {
  const title = GENDER_LABEL[gender];
  const heading = el("h2", {}, [el("span", { text: title })]);
  const count = el("span", { className: "count", attrs: { "aria-live": "polite" } });
  const swap = el("button", {
    className: "board-swap",
    text: gender === "men" ? "Women ›" : "‹ Men",
    attrs: { type: "button", "aria-label": gender === "men" ? "Show women" : "Show men" },
  });
  const section = el("section", { className: `board panel board-${gender}`, attrs: { "aria-label": title } }, [
    el("header", { className: "board-head" }, [heading, count, swap]),
    list,
  ]);
  return { section, heading, count, swap };
}

export interface GenderColumns {
  /** Both / Men / Women, for the top bar (addToBar). */
  toggle: HTMLElement;
  /** Goes on the page. Cuts off what sticks out while the lists slide. */
  deckBox: HTMLElement;
  /** Holds the two lists. */
  boardsBox: HTMLElement;
}

/**
 * Both / Men / Women goes in the top bar, so it is always in reach. With one list
 * at a time the two slide like tabs in an app, at the same place on the page.
 * Narrow screens have no room for Both: they start with the men.
 *
 * onChange runs for every choice, also after a swipe. It runs as the slide starts.
 */
export function genderColumns(
  { men, women }: Record<Gender, Pick<GenderPanel, "section" | "swap">>,
  start: Show,
  onChange: (show: Show) => void,
): GenderColumns {
  let show = start;
  const boardsBox = el("div", { className: "boards" }, [men.section, women.section]);
  const deckBox = el("div", { className: "deck" }, [boardsBox]);
  const wide = matchMedia(TWO_LISTS);
  const onScreen = (): Show => (show === "both" && !wide.matches ? "men" : show);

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
      show = front === 0 ? "men" : "women";
      press();
      onChange(show);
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

  function pick(next: Show): void {
    const before = onScreen();
    if (next === before) return;
    if (next !== "both" && before !== "both") {
      deck.show(next === "women" ? 1 : 0);
      return;
    }
    show = next;
    layOut(true);
    onChange(show);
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
  return { toggle: el("div", { className: "show-toggle" }, [group]), deckBox, boardsBox };
}

/** Put Both / Men / Women in the top bar, just before the light switch. */
export function addToBar(bar: HTMLElement, toggle: HTMLElement): void {
  bar.insertBefore(toggle, bar.lastElementChild);
}
