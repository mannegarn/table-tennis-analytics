// Loading and error messages. Every page shows them the same way.

import { el } from "@/lib/dom";

/** What went wrong, in words for a visitor. The texts are in src/data/load.ts. */
export function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

/** Trying again cannot work: after a new release the file of the old page is gone. A new page has the new file. */
export class NeedsReload extends Error {}

function wayOut(error: unknown, onRetry: () => void): HTMLButtonElement {
  const reload = error instanceof NeedsReload;
  const button = el("button", { className: "btn", text: reload ? "Reload" : "Try again", attrs: { type: "button" } });
  button.addEventListener("click", reload ? () => location.reload() : onRetry);
  return button;
}

/** "Loading…" line with a bouncing ball (styled in tt-theme.css). */
export function loadingMessage(text: string): HTMLElement {
  return el("p", { className: "lead loading", attrs: { role: "status" } }, [
    el("span", { className: "bounce-ball", attrs: { "aria-hidden": "true" } }),
    el("span", { text }),
  ]);
}

/** Error in place of a whole page. */
export function errorNotice(error: unknown, onRetry: () => void): HTMLElement {
  return el("div", { className: "note error-notice", attrs: { role: "alert" } }, [
    el("p", { text: errorText(error) }),
    wayOut(error, onRetry),
  ]);
}

/** Error in a status line, e.g. under a chart, while the rest of the page works. */
export function showErrorIn(status: HTMLElement, error: unknown, onRetry: () => void): void {
  status.replaceChildren(el("span", { text: errorText(error) }), wayOut(error, onRetry));
}
