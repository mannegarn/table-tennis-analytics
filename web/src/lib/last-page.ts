// The page of this site that the visitor came from, and the way back to it.

const HOME = import.meta.env.BASE_URL;

/** Longer than the browser needs to leave a page. */
const STUCK_MS = 3000;

/** Nothing after a link from elsewhere, or if this page was opened by itself. */
export function lastPage(): URL | undefined {
  if (!document.referrer) return undefined;
  const from = new URL(document.referrer);
  const here = from.origin === location.origin && from.pathname.startsWith(HOME);
  return here && from.pathname !== location.pathname ? from : undefined;
}

/**
 * One page back, and not a new visit: that page is then as it was, at the same place, and there at once.
 * If there is none after all (a link opened in a new tab, say), open it anew.
 */
export function goBack(last: string): void {
  const stuck = setTimeout(() => location.replace(last), STUCK_MS);
  // The browser may keep this page for Forward, and a waiting timer with it.
  addEventListener("pagehide", () => clearTimeout(stuck), { once: true });
  history.back();
}
