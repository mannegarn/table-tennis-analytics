// Small parts used in every section of this page: a tile says one thing in a title and a line, and its
// drop-down has the bullet points.

import { el } from "@/lib/dom";
import { RATING_PARTS, type RatingPart } from "@/stats/rating-parts";

/** A section with a title. A link can jump to it (#id). */
export function section(id: string, title: string, children: (Node | null)[]): HTMLElement {
  return el("section", { className: "about-section", attrs: { id } }, [el("h2", { text: title }), ...children]);
}

interface Tile {
  title: string;
  /** What it is, in one short line. */
  line: string;
  /** Behind the drop-down. */
  bullets: readonly string[];
  /** On the drop-down. */
  more?: string;
  /** Below the line, always visible. */
  footer?: Node;
}

export function tile(tag: "li" | "div", { title, line, bullets, more = "How it works", footer }: Tile): HTMLElement {
  return el(tag, { className: "tile panel" }, [
    el("h3", { text: title }),
    el("p", { text: line }),
    footer ?? null,
    el("details", {}, [
      // Every drop-down has the same words, so its name says which one it is.
      el("summary", { text: more, attrs: { "aria-label": `${more}: ${title}` } }),
      el(
        "ul",
        {},
        bullets.map((text) => el("li", { text })),
      ),
    ]),
  ]);
}

/** A tile that a link can open (howItWorksUrl in lib/links.ts). */
export function linkedTile(part: RatingPart, words: Omit<Tile, "title">): HTMLElement {
  return Object.assign(tile("li", { ...words, title: RATING_PARTS[part] }), { id: part });
}

/** Opens the tile in the address (#win-chance). Call it before the page scrolls there. */
export function openLinkedTile(): void {
  const drop = document.getElementById(location.hash.slice(1))?.querySelector(":scope > details");
  if (drop instanceof HTMLDetailsElement) drop.open = true;
}
