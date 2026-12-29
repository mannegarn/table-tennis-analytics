// Small parts used in more than one section of the About page.

import { el } from "@/lib/dom";

/** A section with a title. A link can jump to it (#id). */
export function section(id: string, title: string, children: (Node | null)[]): HTMLElement {
  return el("section", { className: "about-section", attrs: { id } }, [el("h2", { text: title }), ...children]);
}

/** One point of an explanation: a short title and the text. */
export function point(title: string, text: string): HTMLElement {
  return el("li", {}, [el("h3", { text: title }), el("p", { text })]);
}
