// A long table in its own scroll box, and the button that turns its order
// round.

import { el, svgIcon } from "@/lib/dom";
import "./scroll-table.css";

// It flips when pressed.
const ARROW_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M6 13l6 6 6-6"/></svg>';

/** Heading of a column. className "num" for a column of numbers. */
export function columnHeading(text: string, className = ""): HTMLElement {
  return el("th", { className, text, attrs: { scope: "col" } });
}

/** A phone, upright or on its side. The same as in scroll-table.css. */
const PHONE = "(max-width: 640px), (height < 500px)";

/** What the rows scroll in, for renderInChunks(): the box, or on a phone the page (null). */
export const scrollerOf = (box: HTMLElement): HTMLElement | null => (matchMedia(PHONE).matches ? null : box);

/**
 * Box that scrolls on its own, so a long table does not make the page long.
 * At its end the page does not scroll on. A table that fits is left alone:
 * there, the wheel has to keep moving the page.
 * On a phone it does not scroll: a box as high as the screen holds on to the finger.
 */
export function scrollBox(table: HTMLElement, label: string): HTMLElement {
  const box = el("div", { className: "scroll-box", attrs: { role: "region", "aria-label": label, tabindex: "0" } }, [
    table,
  ]);
  const update = (): void => {
    box.classList.toggle("can-scroll", box.scrollHeight > box.clientHeight + 1);
  };
  const observer = new ResizeObserver(update);
  observer.observe(box);
  observer.observe(table);
  return box;
}

export interface OrderButton {
  element: HTMLButtonElement;
  /** Show this order. Does not run onChange. */
  choose: (firstToLast: boolean) => void;
  /** Other words for the two orders. */
  say: (words: OrderWords) => void;
}

/** On the button in the usual order, and when it is turned round. */
export type OrderWords = readonly [usual: string, turned: string];

/** It says the order the table or list has now, such as "Newest first". A tap turns it round. */
export function orderButton(
  firstToLast: boolean,
  onChange: (firstToLast: boolean) => void,
  texts: OrderWords = ["Newest first", "Oldest first"],
): OrderButton {
  const words = el("span");
  const element = el("button", { className: "order-btn", attrs: { type: "button", title: "Turn the order round" } }, [
    svgIcon("order-icon", ARROW_SVG),
    words,
  ]);
  let turned = firstToLast;
  let [usual, other] = texts;
  const choose = (next: boolean): void => {
    turned = next;
    words.textContent = next ? other : usual;
    element.classList.toggle("is-turned", next);
  };
  choose(firstToLast);
  element.addEventListener("click", () => {
    choose(!turned);
    onChange(turned);
  });
  return {
    element,
    choose,
    say(next) {
      [usual, other] = next;
      choose(turned);
    },
  };
}
