// A record such as "20 W / 5 L" that opens those matches on the Matches tab.

import { el } from "@/lib/dom";
import type { MatchFilter } from "./match-filter";

export type OpenMatches = (filter: Partial<MatchFilter>) => void;

/** label says which matches, for a screen reader. */
export function matchesLink(label: string, record: string, open: () => void): HTMLElement {
  const button = el("button", {
    className: "rate-link",
    text: record,
    attrs: { type: "button", title: "See these matches", "aria-label": `${label}: ${record}, see these matches` },
  });
  button.addEventListener("click", open);
  return button;
}
