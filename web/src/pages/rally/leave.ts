// The way out of this page: back to the page the visitor came from. The table is wheeled away, and
// that page is behind it.
//
// The browser fades from page to page and moves the picture of the table (view transitions). What it
// does with the table is in styles/base.css, because the rules of the next page count. A note in the
// session storage tells that page to use them (src/head.html).

import { el } from "@/lib/dom";
import { savingData } from "@/lib/saving-data";

const HOME = import.meta.env.BASE_URL;

/** Longer than the browser needs to leave this page. */
const STUCK_MS = 3000;

/** One page back. If there is none after all (a link opened in a new tab, say), open that page anew. */
function goBack(last: string): void {
  const stuck = setTimeout(() => location.replace(last), STUCK_MS);
  // The browser may keep this page for Forward, and a waiting timer with it.
  addEventListener("pagehide", () => clearTimeout(stuck), { once: true });
  history.back();
}

/** The page of this site the visitor came from. Nothing after a link from elsewhere, or in a new tab. */
function lastPage(): string | undefined {
  if (history.length < 2 || !document.referrer) return undefined;
  const from = new URL(document.referrer);
  const here = from.origin === location.origin && from.pathname.startsWith(HOME);
  return here && from.pathname !== location.pathname ? from.href : undefined;
}

export interface WayOut {
  /** Where it goes, for a link. */
  href: string;
  /** What the button says. */
  text: string;
  go: () => void;
}

export function wayOut(): WayOut {
  const last = lastPage();
  // Back, and not a new visit: the page is then as it was, at the same place, and there at once.
  if (last) return { href: last, text: "Back to the site", go: () => goBack(last) };
  // In place of this page, so Back does not return to the ball.
  return { href: HOME, text: "Go to the site", go: () => location.replace(HOME) };
}

/** Get the first page of the site ready in the background, for who came straight to the ball. */
export function prepare({ href }: WayOut): void {
  if (savingData() || lastPage()) return;
  if (HTMLScriptElement.supports?.("speculationrules")) {
    const rules = { prerender: [{ urls: [href], eagerness: "immediate" }] };
    document.head.append(el("script", { text: JSON.stringify(rules), attrs: { type: "speculationrules" } }));
  } else {
    document.head.append(el("link", { attrs: { rel: "prefetch", href } }));
  }
}

/** True if the browser can roll the table off the next page. Else this page shows the whole way. */
export const rollsOverNextPage = (): boolean => "onpagereveal" in window;

/** Tell the next page where on the screen the table gets smaller to, from 0 (top) to 1. */
export function noteForNextPage(horizon: number): void {
  try {
    sessionStorage.setItem("pps-table", `${(100 * horizon).toFixed(1)}%`);
  } catch {
    // Storage can be blocked. Then the pages only fade.
  }
}

/** Fade the picture out to the colour of the next page. Returns the cover. */
export function fadeOut(app: HTMLElement, milliseconds: number): HTMLElement {
  const theme = document.documentElement.dataset.nextTheme ?? "dark";
  const cover = el("div", { className: "rally-cover", attrs: { "data-theme": theme, "aria-hidden": "true" } });
  app.append(cover);
  // Not a CSS transition: base.css turns those off for people who ask for less motion, and a fade is fine for them.
  cover.animate({ opacity: [0, 1] }, { duration: milliseconds, easing: "ease-in-out", fill: "forwards" });
  return cover;
}
