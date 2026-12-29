// A win rate as a card: what it is, the percentage, a bar with a thin line at the rate to compare it
// with, and lines under it. The panels "Clutch" and "Serve and receive" are made of these.

import { el } from "@/lib/dom";
import { formatPercent } from "@/lib/format";

/** "Expected 72.4%": what it is on the left, the number on the right. marked: the thin line of the bar before it. */
export function compareLine(label: string, percent: number, marked = false): HTMLElement {
  return el("p", { className: `compare-line${marked ? " is-mark" : ""}` }, [
    el("span", { text: label }),
    el("b", { className: "num", text: formatPercent(percent) }),
  ]);
}

/** Title and what it means: the top of every card. */
const cardHead = (title: string, about: string): HTMLElement[] => [
  el("h3", { text: title }),
  el("p", { className: "compare-about", text: about }),
];

interface CompareCard {
  title: string;
  about: string;
  percent: number;
  /** Where the thin line in the bar is. */
  mark: number;
  /** "36 W / 17 L", often as a link. */
  record: Node;
  /** What to say of it, in words. */
  verdict?: HTMLElement;
  lines: (HTMLElement | null)[];
}

export function compareCard({ title, about, percent, mark, record, verdict, lines }: CompareCard): HTMLElement {
  const fill = el("i");
  fill.style.width = `${percent}%`;
  const line = el("i", { className: "compare-mark" });
  line.style.left = `${mark}%`;
  return el("li", {}, [
    ...cardHead(title, about),
    el("p", { className: "compare-rate" }, [
      el("strong", { className: "num", text: formatPercent(percent) }),
      el("span", { className: "rate-note" }, [record]),
    ]),
    el("div", { className: "compare-bar", attrs: { "aria-hidden": "true" } }, [
      el("span", { className: "rate-bar" }, [fill]),
      line,
    ]),
    verdict ?? null,
    ...lines,
  ]);
}

/** A card with too little in it for a percentage. */
export function smallCard(title: string, about: string, record: Node): HTMLElement {
  return el("li", {}, [
    ...cardHead(title, about),
    el("p", { className: "compare-rate" }, [el("strong", { className: "num" }, [record])]),
    el("p", { className: "compare-few", text: "Too few to compare." }),
  ]);
}

/** The cards side by side, or under each other on a phone. */
export const compareCards = (cards: HTMLElement[]): HTMLElement => el("ul", { className: "compare-cards" }, cards);
