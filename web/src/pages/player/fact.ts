// A number with a small label above it and a small note below it. A few of them stand side by side.

import { el } from "@/lib/dom";

export function fact(label: string, value: (Node | string)[], note = "", className = ""): HTMLElement {
  return el("div", { className: "m-fact" }, [
    el("span", { className: "m-fact-label", text: label }),
    el(
      "strong",
      { className: `num ${className}`.trim() },
      value.map((part) => (typeof part === "string" ? document.createTextNode(part) : part)),
    ),
    note ? el("small", { text: note }) : null,
  ]);
}

/** The facts side by side. */
export const factRowOf = (facts: HTMLElement[]): HTMLElement => el("div", { className: "m-facts" }, facts);
