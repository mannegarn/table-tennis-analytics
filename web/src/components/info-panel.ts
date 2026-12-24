// Parts of a page that lists facts: a panel with a title, a small note, and two
// columns side by side. Used by the player page, the last 30 days and the records.
// info-panel.css also has .link-list (lines that open another page) and
// .hero-tiles (the numbers in the header).

import { el } from "@/lib/dom";
import "./info-panel.css";

/** A panel with a title. id lets a link jump to it (#id). */
export function infoPanel(
  title: string,
  children: (Node | null)[],
  { className = "", id }: { className?: string; id?: string } = {},
): HTMLElement {
  return el("section", { className: `info-panel panel ${className}`.trim(), attrs: id ? { id } : {} }, [
    el("h2", { text: title }),
    ...children,
  ]);
}

/** Small grey text under a list, e.g. on what is counted. */
export function infoHint(text: string): HTMLElement {
  return el("p", { className: "info-hint", text });
}

/** One number in the purple header, with what it is above it and a note below it. */
export function heroTile({ label, value, note }: { label: string; value: string; note: string }): HTMLElement {
  return el("div", { className: "hero-tile" }, [
    el("span", { className: "hero-tile-label", text: label }),
    el("strong", { className: "num", text: value }),
    el("span", { className: "hero-tile-note", text: note }),
  ]);
}

/** Two columns, or one above the other on a small screen. */
export function infoPair(children: (Node | null)[]): HTMLElement {
  return el("div", { className: "info-pair" }, children);
}
