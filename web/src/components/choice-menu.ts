// A choice out of many as a menu: one line on the page, and the phone or browser shows its own list.
// For few choices use the buttons of choice-group.ts, which show them all at once.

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
  menu.addEventListener("change", () => onPick(menu.value));
  return menu;
}
