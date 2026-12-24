// A row of buttons where one is chosen, with a pill that slides to it.
// Used for Top 10 / 20 / ..., for the event types and for the match-up lists.

import { el } from "@/lib/dom";
import { slidingPill } from "./sliding-pill";

export interface ChoiceGroup<T> {
  element: HTMLElement;
  /** Mark this one as chosen. Does not run onPick. */
  choose: (value: T) => void;
}

/** label is what a screen reader says the buttons are for. */
export function choiceGroup<T>(
  label: string,
  choices: readonly { value: T; label: string }[],
  chosen: T,
  onPick: (value: T) => void,
): ChoiceGroup<T> {
  let current = chosen;
  const buttons = choices.map((choice) => {
    const button = el("button", { text: choice.label, attrs: { type: "button" } });
    button.addEventListener("click", () => {
      if (choice.value === current) return;
      choose(choice.value);
      onPick(choice.value);
    });
    return { value: choice.value, button };
  });
  function choose(value: T): void {
    current = value;
    for (const b of buttons) b.button.setAttribute("aria-pressed", String(b.value === value));
  }
  choose(chosen);
  const element = el(
    "div",
    { className: "seg", attrs: { role: "group", "aria-label": label } },
    buttons.map((b) => b.button),
  );
  slidingPill(element);
  return { element, choose };
}
