// Men and women on one page: two lists side by side or, with room for one, two pages that slide
// (deck.ts). Both / Men / Women in the top bar chooses, for every pair of lists on the page.
//
// Every men's and women's pair on the site looks and moves like this. So a page does not build one
// itself. It makes one switch, and the parts below make the pairs, as many as you like:
//   const columns = genderSwitch(bar);
//   genderSection(columns, ...)   // anything for the men and the women (gender-section.ts)
//   genderLists(columns, ...)     // one line per item (gender-section.ts)
//   rankedLists(columns, ...)     // place, picture, name and one number (ranked-lists.ts)
// Only the Ratings page has rows of its own, so it uses genderPanel() and add() itself.
// structure.test.ts and gender-columns.spec.ts check this.
//
// To show other lines, fill the lists again or add a new pair: one that is no longer on the page is
// forgotten. Give the page "lists: true" in site-map.ts, for the room in the bar.
//
// A swipe in one pair takes the others along. What you were reading stays where it is, also when
// a list above it gets longer or shorter. The choice goes along to other pages (show-choice.ts).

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

/** A panel with a heading that stays in view. of: the title above the pair, if it has one. */
export function genderPanel(gender: Gender, content: HTMLElement, of?: string): GenderPanel {
  const title = GENDER_LABEL[gender];
  const heading = el(of ? "h3" : "h2", {}, [el("span", { text: title })]);
  const count = el("span", { className: "count", attrs: { "aria-live": "polite" } });
  const swap = swapButton(gender);
  const section = el(
    "section",
    { className: `board panel board-${gender}`, attrs: { "aria-label": of ? `${of}: ${title}` : title } },
    [el("header", { className: "board-head" }, [heading, count, swap]), content],
  );
  return { section, heading, count, swap };
}

/**
 * Say how many are on a list, and in what order. The order is a piece of its own: with one list at
 * a time it is always the second line. usual: only said there, so the heading keeps its height.
 */
export function setCount({ count }: GenderPanel, text: string, order = "", usual = false): void {
  count.replaceChildren(
    el("span", { text }),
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
  /** Put two lists beside each other. skipBack: see DeckOptions. */
  add: (panels: Record<Gender, GenderPanel>, options?: { skipBack?: boolean }) => GenderPair;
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

/** Top and bottom of something on the screen. */
type Span = Pick<DOMRect, "top" | "bottom">;

/** How much of a part is between two heights. Below zero: how far away it is. */
const seenBetween = ({ top, bottom }: Span, from: number, to: number): number =>
  Math.min(bottom, to) - Math.max(top, from);

/** Which part takes the most of the screen, or is the nearest to it. -1 if there are none. */
export function mostSeen(parts: Span[], from: number, to: number): number {
  const seen = parts.map((part) => seenBetween(part, from, to));
  return seen.indexOf(Math.max(...seen));
}

/** Both / Men / Women in the top bar (bar), for all pairs of lists on the page. */
export function genderSwitch(bar: HTMLElement, { start, save = saveShow, visit = true }: Options = {}): GenderSwitch {
  interface Pair extends GenderPair {
    deck: Deck;
  }
  let pairs: Pair[] = [];
  const listeners: (() => void)[] = [];
  /** The pair that keeps its place on the screen while the others change. */
  let held: Pair | null = null;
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
  /** The pairs that have been on the page. One that is not there any more can go. */
  const wasThere = new WeakSet<Pair>();
  const dropOld = (): void => {
    pairs = pairs.filter((pair) => {
      if (pair.element.isConnected) wasThere.add(pair);
      return pair.element.isConnected || !wasThere.has(pair);
    });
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
    for (const { boards } of pairs) boards.dataset.show = now;
    for (const { key, button } of buttons) button.setAttribute("aria-pressed", String(key === now));
  };

  // ---------- Where you are reading ----------

  const spanOf = ({ element }: GenderPair): Span => element.getBoundingClientRect();
  /** From the end of the top bar to the end of the screen. */
  const screen = (): [from: number, to: number] => [bar.getBoundingClientRect().bottom, window.innerHeight];
  let holding = false;
  /**
   * Do something that changes the height of pairs, and keep the held one at the same place. Many
   * changes in one go count as one: a scroll is rounded to whole pixels, which would add up.
   */
  const hold = (change: () => void): void => {
    const part = pairs.length > 1 ? held?.element : undefined; // Alone, nothing above it changes.
    if (holding || !part) {
      change();
      return;
    }
    const before = part.getBoundingClientRect().top;
    holding = true;
    change();
    holding = false;
    const moved = part.getBoundingClientRect().top - before;
    if (Math.abs(moved) >= 0.5) window.scrollBy({ top: moved, behavior: "instant" });
  };
  /** Before a change: forget the pairs that left the page, and see where the reader is. */
  const look = (): void => {
    pairs = pairs.filter(({ element }) => element.isConnected);
    held = pairs[mostSeen(pairs.map(spanOf), ...screen())] ?? null;
  };

  // ---------- Changing ----------

  const layOut = (deck: Deck, slide = false): void => {
    const now = onScreen();
    deck.setOn(now !== "both", now === "women" ? 1 : 0, slide);
  };
  const tell = (): void => {
    press();
    save(show);
    notify();
  };
  const chosen = (): void => {
    rememberShow(show);
    tell();
  };

  /** One pair starts to slide, by a tap or a finger. The others go along: those on the screen slide too. */
  function follow(front: Gender, first: Pair): void {
    if (front === show) return; // One of the others, on its way.
    look();
    held = first;
    show = front;
    hold(() => {
      for (const pair of pairs) {
        if (pair === first) continue;
        if (seenBetween(spanOf(pair), ...screen()) > 0) pair.deck.show(front === "women" ? 1 : 0);
        else layOut(pair.deck);
      }
    });
    chosen();
  }

  function pick(next: Show): void {
    const before = onScreen();
    if (next === before) return;
    look();
    if (next !== "both" && before !== "both" && held) {
      show = before; // It can still be "both", on a screen with room for one.
      const { deck } = held;
      hold(() => deck.show(next === "women" ? 1 : 0));
      return;
    }
    show = next;
    hold(() => {
      for (const { deck } of pairs) layOut(deck, true);
    });
    chosen();
  }

  wide.addEventListener("change", () => {
    look();
    press();
    for (const { deck } of pairs) layOut(deck);
    notify();
  });

  // The choice of this visit. A page made ready in the background asks again when it is shown.
  const askVisit = (): void => {
    const last = visit ? choiceOfVisit(opened) : null;
    if (last === null || last === show) return;
    show = last;
    for (const { deck } of pairs) layOut(deck);
    tell();
  };
  press();
  askVisit();
  onShown(askVisit);

  const toggle = el("div", { className: "show-toggle" }, [group]);
  bar.insertBefore(toggle, bar.lastElementChild);

  return {
    shown: () => GENDERS.filter((gender) => onScreen() === "both" || onScreen() === gender),
    onChange: (run) => listeners.push(run),
    add({ men, women }, { skipBack = false } = {}) {
      const boards = el("div", { className: "boards" }, [men.section, women.section]);
      const element = el("div", { className: "deck" }, [boards]);
      const deck = createDeck(element, boards, [men.section, women.section], {
        // Runs for every slide, also after a swipe.
        onChange: (front) => follow(front === 0 ? "men" : "women", pair),
        // The red pill in the top bar moves along with the finger.
        onDrag: (part) => {
          const [from, to] = GENDERS.map((key) => buttons.find((b) => b.key === key)?.button);
          if (from && to) movePill(from, to, part);
        },
        resize: hold,
        skipBack,
      });
      const pair: Pair = { element, boards, deck };
      // What you touch stays under your finger.
      for (const touch of ["pointerdown", "wheel"]) {
        element.addEventListener(touch, () => (held = pair), { passive: true });
      }
      for (const [own, other] of [
        [men, women],
        [women, men],
      ] as const) {
        own.swap.addEventListener("click", () => {
          held = pair;
          deck.show(own === men ? 1 : 0);
          other.swap.focus({ preventScroll: true }); // The one you pressed is at the back now.
        });
      }
      dropOld();
      pairs.push(pair);
      press();
      layOut(deck);
      return { element, boards };
    },
  };
}
