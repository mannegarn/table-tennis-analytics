// Men and women on one page: two lists side by side or, with room for one, two pages that slide
// (deck.ts). Both / Men / Women chooses: in the top bar, or on smaller screens under the small tabs.
//
// Every men's and women's pair on the site looks and moves like this, and a page has one pair. So a
// page does not build it itself. It makes the switch, and listTabs() (list-tabs.ts) makes the rest,
// with a tab for each list if there are more:
//   const columns = genderSwitch();
//   listTabs(columns, [...]).element
// Only the Ratings page has rows of its own, so it uses genderPanel() and add() itself.
// structure.test.ts and gender-columns.spec.ts check this.
//
// Give the page "lists: true" in site-map.ts: then the switch is in its HTML from the start, and this
// file puts the working one in its place. The choice goes along to other pages (show-choice.ts).

import type { Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { GENDER_LABEL, GENDERS, SHOWS, type Show } from "@/stats/players";
import { createDeck, type Deck } from "./deck";
import { choiceOfVisit, onShown, rememberShow, saveShow, showInAddress } from "./show-choice";
import { slidingPill } from "./sliding-pill";
import "./gender-columns.css";

const LABELS: Record<Show, string> = { both: "Both", ...GENDER_LABEL };

/** From this width the two lists fit side by side (the same number in gender-columns.css). */
const TWO_LISTS = "(min-width: 1020px)";
export const hasRoomForBoth = (): boolean => matchMedia(TWO_LISTS).matches;

/** One of the two lists of a pair, with its heading. */
export interface GenderPanel {
  section: HTMLElement;
  heading: HTMLElement;
  /** Beside the title: how many are on the list, and in what order (setCount). */
  count: HTMLElement;
  /** Slides to the other list. Only seen when one list shows at a time. */
  swap: HTMLButtonElement;
}

function swapButton(gender: Gender): HTMLButtonElement {
  return el("button", {
    className: "board-swap",
    text: gender === "men" ? "Women ›" : "‹ Men",
    attrs: { type: "button", "aria-label": gender === "men" ? "Show women" : "Show men" },
  });
}

/** A panel with a heading that stays in view. */
export function genderPanel(gender: Gender, content: HTMLElement): GenderPanel {
  const title = GENDER_LABEL[gender];
  const heading = el("h2", {}, [el("span", { text: title })]);
  const count = el("span", { className: "count", attrs: { "aria-live": "polite" } });
  const swap = swapButton(gender);
  const section = el("section", { className: `board panel board-${gender}`, attrs: { "aria-label": title } }, [
    el("header", { className: "board-head" }, [heading, count, swap]),
    content,
  ]);
  return { section, heading, count, swap };
}

/**
 * Say how many are on a list, and in what order. The order is a piece of its own: with one list at
 * a time it is always the second line. usual: only said there, so the heading keeps its height.
 * Buttons that stand behind them (list-tabs.ts) stay, also with the focus on one.
 */
export function setCount({ count }: GenderPanel, text: string, order = "", usual = false): void {
  for (const old of count.querySelectorAll(":scope > span")) old.remove();
  count.prepend(
    // Really empty without a text: then the heading is one line high.
    ...(text ? [el("span", { text })] : []),
    ...(order ? [el("span", { className: `count-order${usual ? " is-usual" : ""}`, text: order })] : []),
  );
}

export interface GenderPair {
  /** Goes on the page. Cuts off what sticks out while the lists slide. */
  element: HTMLElement;
  /** Holds the two lists. */
  boards: HTMLElement;
}

export interface GenderSwitch {
  /** Put the two lists beside each other. */
  add: (panels: Record<Gender, GenderPanel>) => GenderPair;
  /** The lists you see now. */
  shown: () => readonly Gender[];
  /** Run this for every choice, also after a swipe, as the slide starts. */
  onChange: (run: () => void) => void;
}

interface Options {
  /** What to start with, for a page that reads its own address. */
  start?: Show;
  /** Keep the choice in the address, for a page that writes its own. */
  save?: (show: Show) => void;
  /** False: do not start with the choice of this visit. */
  visit?: boolean;
}

/** Puts something in the place of the switch, which is in the HTML of the page (shell-html.ts). Null: nothing. */
export function replaceSwitch(content: HTMLElement | null): void {
  const row = document.querySelector<HTMLElement>(".show-row");
  const focused = row?.contains(document.activeElement) ? document.activeElement?.className : "";
  const next = content && el("div", { className: "show-toggle" }, [content]);
  row?.replaceChildren(...(next ? [next] : []));
  if (focused) next?.querySelector<HTMLElement>(`.${focused}`)?.focus({ preventScroll: true });
}

/** Both / Men / Women, for the pair of lists on the page. */
export function genderSwitch({ start, save = saveShow, visit = true }: Options = {}): GenderSwitch {
  let pair: { boards: HTMLElement; deck: Deck } | null = null;
  const listeners: (() => void)[] = [];
  const opened = location.search;
  let show = start ?? showInAddress();
  const wide = matchMedia(TWO_LISTS);
  /** On a narrow screen Both is not there. Then show stays "both": the visitor did not choose the men. */
  const onScreen = (): Show => (show === "both" && !wide.matches ? "men" : show);

  let told = onScreen();
  /** For the lists that are drawn by the choice: only when they really change, not at every new width. */
  const notify = (): void => {
    if (onScreen() === told) return;
    told = onScreen();
    for (const run of listeners) run();
  };

  // ---------- The buttons ----------

  const buttons = SHOWS.map((key) => {
    const button = el("button", { className: `show-${key}`, text: LABELS[key], attrs: { type: "button" } });
    button.addEventListener("click", () => pick(key));
    return { key, button };
  });
  const group = el(
    "div",
    { className: "seg", attrs: { role: "group", "aria-label": "Which list" } },
    buttons.map(({ button }) => button),
  );
  const movePill = slidingPill(group);
  const press = (): void => {
    const now = onScreen();
    if (pair) pair.boards.dataset.show = now;
    for (const { key, button } of buttons) button.setAttribute("aria-pressed", String(key === now));
  };

  // ---------- Changing ----------

  const layOut = (slide = false): void => {
    const now = onScreen();
    pair?.deck.setOn(now !== "both", now === "women" ? 1 : 0, slide);
  };
  const tell = (): void => {
    press();
    save(show);
    notify();
  };
  const chosen = (next: Show): void => {
    show = next;
    rememberShow(show);
    tell();
  };

  function pick(next: Show): void {
    const before = onScreen();
    if (next === before) return;
    if (next !== "both" && before !== "both" && pair) {
      pair.deck.show(next === "women" ? 1 : 0); // It says so itself, as after a swipe.
      return;
    }
    show = next;
    layOut(true);
    chosen(next);
  }

  wide.addEventListener("change", () => {
    press();
    layOut();
    notify();
  });

  // The choice of this visit. A page made ready in the background asks again when it is shown.
  const askVisit = (): void => {
    const last = visit ? choiceOfVisit(opened) : null;
    if (last === null || last === show) return;
    show = last;
    layOut();
    tell();
  };
  press();
  askVisit();
  onShown(askVisit);

  replaceSwitch(group);

  return {
    shown: () => GENDERS.filter((gender) => onScreen() === "both" || onScreen() === gender),
    onChange: (run) => listeners.push(run),
    add({ men, women }) {
      const boards = el("div", { className: "boards" }, [men.section, women.section]);
      const element = el("div", { className: "deck" }, [boards]);
      const deck = createDeck(element, boards, [men.section, women.section], {
        // Runs for every slide, also after a swipe.
        onChange: (front) => chosen(front === 0 ? "men" : "women"),
        // The red pill of the switch moves along with the finger.
        onDrag: (part) => {
          const [from, to] = GENDERS.map((key) => buttons.find((b) => b.key === key)?.button);
          if (from && to) movePill(from, to, part);
        },
      });
      for (const [own, other] of [
        [men, women],
        [women, men],
      ] as const) {
        own.swap.addEventListener("click", () => {
          deck.show(own === men ? 1 : 0);
          other.swap.focus({ preventScroll: true }); // The one you pressed is at the back now.
        });
      }
      pair = { boards, deck };
      press();
      layOut();
      return { element, boards };
    },
  };
}
