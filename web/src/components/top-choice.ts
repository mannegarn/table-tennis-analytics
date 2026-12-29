// How many lines a list shows: "Show 10 / 20 / 50 / All" above it, and one button below it for the
// next step. The two are one choice, so the button moves the pill too. It is in the address (?top=50).

import { readChoice, saveChoice } from "@/lib/address";
import { el } from "@/lib/dom";
import { choiceGroup } from "./choice-group";
import { controlRow } from "./control-row";
import "./top-choice.css";

export const TOPS = ["10", "20", "50", "all"] as const;
export type Top = (typeof TOPS)[number];

/** How many lines that is. */
export const limitOf = (top: Top): number => (top === "all" ? Number.POSITIVE_INFINITY : Number(top));

/** The next step for a list of this length. Null: all of it shows. "all" if the next step shows the rest. */
export function nextTop(top: Top, length: number): Top | null {
  if (limitOf(top) >= length) return null;
  return TOPS.find((step) => limitOf(step) > limitOf(top) && limitOf(step) < length) ?? "all";
}

/** On the button below a list of this length. */
export const moreText = (next: number | "all", length: number): string =>
  next === "all" || next >= length ? "Show all" : `Show ${next}`;

export interface TopChoice {
  /** Above the list. */
  control: HTMLElement;
  /** Below it. */
  button: HTMLButtonElement;
  limit: () => number;
  /** The limit before the last change. */
  before: () => number;
  /** Say how long the longest list is that you see now, and the longest one of all. */
  fit: (seen: number, all: number) => void;
}

/** usual: what a page starts with. onPick runs after a choice of the visitor. */
export function topChoice(usual: Top, onPick: () => void): TopChoice {
  let top = readChoice("top", TOPS, usual);
  let before = limitOf(top);
  let length = 0;
  const pick = (next: Top): void => {
    before = limitOf(top);
    top = next;
    saveChoice("top", top, usual);
    onPick();
  };
  const choices = choiceGroup(
    "How many lines",
    TOPS.map((value) => ({ value, label: value === "all" ? "All" : value })),
    top,
    pick,
  );
  const control = controlRow("Show", choices.element);
  const button = el("button", { className: "more-btn", attrs: { type: "button" } });
  button.addEventListener("click", () => {
    const next = nextTop(top, length);
    if (!next) return;
    choices.choose(next);
    pick(next);
  });
  return {
    control,
    button,
    limit: () => limitOf(top),
    before: () => before,
    fit(seen, all) {
      length = seen;
      const next = nextTop(top, seen);
      button.hidden = next === null;
      button.textContent = moreText(limitOf(next ?? "all"), seen);
      control.hidden = all <= limitOf(TOPS[0]); // Every choice would show the same.
    },
  };
}
