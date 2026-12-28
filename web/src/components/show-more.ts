// Lists in a panel that start short, with one button under them for the rest.

import { el } from "@/lib/dom";
import "./show-more.css";

interface ShowMoreOptions {
  /** Lines shown at first. */
  short: number;
  /** Show every line from the start, e.g. because the visitor did so before. */
  open: boolean;
  onToggle: (open: boolean) => void;
}

/** lists holds one or more lists (.link-list), such as one for the men and one for the women. */
export function showMore(lists: HTMLElement, { short, open, onToggle }: ShowMoreOptions): HTMLElement {
  const lines = [...lists.querySelectorAll(".link-list")].map((list) => [...list.children] as HTMLElement[]);
  const longest = Math.max(0, ...lines.map((own) => own.length));
  if (longest <= short) return lists;

  let isOpen = open;
  const button = el("button", { className: "show-more", attrs: { type: "button" } });
  const draw = (): void => {
    for (const own of lines) {
      for (const line of own.slice(short)) line.hidden = !isOpen;
    }
    button.textContent = `Show top ${isOpen ? short : longest}`;
  };
  button.addEventListener("click", () => {
    isOpen = !isOpen;
    draw();
    onToggle(isOpen);
    // The lists got shorter above it, so it may be off the screen now.
    if (!isOpen) button.scrollIntoView({ block: "nearest" });
  });
  draw();
  return el("div", {}, [lists, button]);
}
