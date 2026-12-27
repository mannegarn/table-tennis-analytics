// A link inside text, such as the name of an event. A thin underline says it can be tapped.

import { el } from "@/lib/dom";
import "./thin-link.css";

/** label is for a screen reader, where the text alone says too little. */
export function thinLink(text: string, href: string, label?: string): HTMLAnchorElement {
  return el("a", { className: "thin-link", text, attrs: label ? { href, "aria-label": label } : { href } });
}
