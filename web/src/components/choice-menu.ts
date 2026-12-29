// A choice out of many as a menu: one line on the page, and a list that opens. For few choices use the
// buttons of choice-group.ts, which show them all at once.
//
// It is a real <select>, so keys, screen readers and Back on a phone work by themselves. Chrome and Edge
// let us style its list (choice-menu.css). Other browsers show their own.

import { el } from "@/lib/dom";
import "./choice-menu.css";

interface Option {
  value: string;
  text: string;
}

/** Options under a heading. */
interface OptionGroup {
  label: string;
  options: readonly Option[];
}

const option = ({ value, text }: Option): HTMLElement => el("option", { text, attrs: { value } });

const canStyleList = globalThis.CSS?.supports("appearance", "base-select") ?? false;
/** The menu whose list was open when the finger came down. */
let openBefore: Element | null = null;

const noteOpenMenu = (): void => {
  openBefore = document.querySelector(".choice-menu:open");
};
/** A tap beside the open list only closes it. The browser would also give that tap to what is below. */
function keepFromPage(event: MouseEvent): void {
  const menu = openBefore;
  openBefore = null;
  if (!menu || event.detail === 0 || (event.target instanceof Node && menu.contains(event.target))) return;
  event.preventDefault();
  event.stopImmediatePropagation();
}

/** label is what a screen reader says the menu is for. */
export function choiceMenu(
  label: string,
  items: readonly (Option | OptionGroup)[],
  chosen: string,
  onPick: (value: string) => void,
): HTMLSelectElement {
  const menu = el(
    "select",
    { className: "field choice-menu", attrs: { "aria-label": label } },
    items.map((item) =>
      "options" in item ? el("optgroup", { attrs: { label: item.label } }, item.options.map(option)) : option(item),
    ),
  );
  menu.value = chosen;
  if (canStyleList) {
    // The same function is only ever added once, however many menus there are.
    document.addEventListener("pointerdown", noteOpenMenu, true);
    document.addEventListener("click", keepFromPage, true);
  }
  menu.addEventListener("change", () => onPick(menu.value));
  return menu;
}
