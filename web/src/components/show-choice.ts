// Both, Men or Women: which lists you see, on every page that has them (gender-columns.ts).
//
// The address says it (?show=women), so a link opens as it was shared, and Back and Reload show
// what was there. A page whose address does not say it starts with the choice you made last on
// this visit, on any page. That one is kept in this tab only (sessionStorage).

import { readChoice, saveChoice } from "@/lib/address";
import { cameBack } from "@/lib/place";
import { SHOWS, type Show } from "@/stats/players";

const STORAGE_KEY = "pps-show"; // Also in show-early.ts.
const USUAL: Show = "both";

export const showInAddress = (): Show => readChoice("show", SHOWS, USUAL);
export const saveShow = (show: Show): void => saveChoice("show", show, USUAL);

export function rememberShow(show: Show): void {
  try {
    sessionStorage.setItem(STORAGE_KEY, show);
  } catch {
    // Storage can be blocked. Every page then starts as usual.
  }
}

/**
 * What to start with, or null if the address decides. address: the query. "first" is in the link to
 * a country, and is about the player you came from. back: by Back, Forward or Reload. An address
 * without a choice then means the usual one, not a choice you made after it.
 */
export function visitChoice(address: string, saved: string | null, back: boolean): Show | null {
  const query = new URLSearchParams(address);
  if (back || query.has("first") || SHOWS.some((show) => show === query.get("show"))) return null;
  return SHOWS.find((show) => show === saved) ?? null;
}

/**
 * The choice made last on this visit, or null if this page should not use it. opened: the query
 * the page was opened with, as later it has the choice of this visit too.
 */
export function choiceOfVisit(opened: string): Show | null {
  try {
    return visitChoice(opened, sessionStorage.getItem(STORAGE_KEY), cameBack());
  } catch {
    return null;
  }
}

/**
 * The switch is there before the data is (shell-html.ts), and already works: the page then starts
 * with that choice.
 */
export function chooseEarly(): void {
  const buttons = document.querySelectorAll<HTMLButtonElement>(".show-toggle button");
  for (const button of buttons) {
    button.addEventListener("click", () => {
      const show = SHOWS.find((key) => button.classList.contains(`show-${key}`)) ?? USUAL;
      for (const each of buttons) each.setAttribute("aria-pressed", String(each === button));
      rememberShow(show);
      saveShow(show);
    });
  }
}

/** Browsers can make a page ready before the click. Then this runs when it is shown. */
export function onShown(run: () => void): void {
  if ((document as { prerendering?: boolean }).prerendering) {
    document.addEventListener("prerenderingchange", run, { once: true });
  }
}
