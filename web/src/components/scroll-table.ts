// A long table in its own scroll box, and the button that turns its order
// round. Used by the event list (About) and the match list (player details).

import { el, svgIcon } from "@/lib/dom";
import "./scroll-table.css";

// It flips when pressed.
const ARROW_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M6 13l6 6 6-6"/></svg>';

/** Heading of a column. className "num" for a column of numbers. */
export function columnHeading(text: string, className = ""): HTMLElement {
  return el("th", { className, text, attrs: { scope: "col" } });
}

/**
 * Box that scrolls on its own, so a long table does not make the page long.
 * At its end the page does not scroll on. A table that fits is left alone:
 * there, the wheel has to keep moving the page.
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

/** "First to last" button. Off: newest on top. On: oldest on top. */
export function orderButton(firstToLast: boolean, onChange: (firstToLast: boolean) => void): HTMLButtonElement {
  const button = el(
    "button",
    {
      className: "order-btn",
      attrs: { type: "button", "aria-pressed": String(firstToLast), title: "Show the oldest at the top" },
    },
    [svgIcon("order-icon", ARROW_SVG), el("span", { text: "First to last" })],
  );
  button.addEventListener("click", () => {
    const next = button.getAttribute("aria-pressed") !== "true";
    button.setAttribute("aria-pressed", String(next));
    onChange(next);
  });
  return button;
}
