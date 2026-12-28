// Keep your place: Back, Forward and Reload return to the same spot.
//
// Browsers usually keep the page you left in memory (the "back/forward cache")
// and show it again as it was. When they do not, the page starts again empty
// and its data arrives a moment later, too late for the browser's own scroll
// memory. So the place is saved on leaving, and put back once the page is tall
// enough again. It is kept in this tab only (sessionStorage).

const KEY_PREFIX = "pps-place:";
/** Stop trying after this. A later jump would only surprise people. */
const GIVE_UP_MS = 5000;

export interface Place {
  /** How far the page was scrolled. */
  y: number;
  /** How far the long table in its own box was scrolled (src/components/scroll-table.ts). */
  box: number;
  /** Rows drawn in that table. It adds them while you scroll. */
  tableRows: number;
  /** Rows drawn in each long list. "All" on the ratings adds them while you scroll, "Show more" elsewhere. */
  rows: number[];
}

const isCount = (value: unknown): value is number => typeof value === "number" && Number.isFinite(value) && value >= 0;

/** Read a saved place. Anything that does not look right counts as no place. */
export function parsePlace(text: string | null): Place | null {
  if (!text) return null;
  try {
    const saved = JSON.parse(text) as Partial<Place> | null;
    const { y, box, tableRows, rows } = saved ?? {};
    if (!isCount(y) || !isCount(box) || !isCount(tableRows) || !Array.isArray(rows)) return null;
    return { y, box, tableRows, rows: rows.filter(isCount) };
  } catch {
    return null;
  }
}

const storageKey = (): string => KEY_PREFIX + location.pathname + location.search;

/** This page was opened by Back, Forward or Reload, not by a click on a link. */
export function cameBack(): boolean {
  const [visit] = performance.getEntriesByType("navigation") as PerformanceNavigationTiming[];
  return visit?.type === "back_forward" || visit?.type === "reload";
}

function findPlace(): Place | null {
  if (!cameBack()) return null; // A click starts at the top.
  try {
    return parsePlace(sessionStorage.getItem(storageKey()));
  } catch {
    return null; // Storage can be blocked (private mode).
  }
}

let place: Place | null | undefined;

/** Where the visitor was, if they came back to this page. */
export function savedPlace(): Place | null {
  if (place === undefined) place = findPlace();
  return place;
}

function savePlace(): void {
  const now: Place = {
    y: Math.round(window.scrollY),
    box: Math.round(document.querySelector(".scroll-box")?.scrollTop ?? 0),
    tableRows: document.querySelector(".scroll-box tbody")?.children.length ?? 0,
    rows: [...document.querySelectorAll(".rows")].map((list) => list.children.length),
  };
  try {
    sessionStorage.setItem(storageKey(), JSON.stringify(now));
  } catch {
    // Storage can be blocked or full. Back then starts at the top.
  }
}

function goTo({ y, box }: Place): void {
  let boxDone = box === 0;
  // Runs each time the page grows, before it is drawn, so nothing flashes.
  const observer = new ResizeObserver(() => {
    const table = document.querySelector(".scroll-box");
    if (!boxDone && table && table.scrollHeight - table.clientHeight >= box - 1) {
      table.scrollTop = box;
      boxDone = true;
    }
    if (document.documentElement.scrollHeight - window.innerHeight >= y - 1) {
      window.scrollTo({ top: y, behavior: "instant" });
    }
  });
  // Never fight the visitor: the first touch, key or wheel ends it, and so does another Back.
  const inputs = ["wheel", "touchstart", "pointerdown", "keydown", "popstate"];
  const stop = (): void => {
    observer.disconnect();
    window.clearTimeout(timer);
    for (const input of inputs) window.removeEventListener(input, stop);
  };
  const timer = window.setTimeout(stop, GIVE_UP_MS);
  for (const input of inputs) window.addEventListener(input, stop, { passive: true });
  observer.observe(document.body);
}

/** Save the place on leaving, and go back to it on return. Call once per page. */
export function keepPlace(): void {
  const saved = savedPlace();
  if (saved && (saved.y > 0 || saved.box > 0)) goTo(saved);
  window.addEventListener("pagehide", savePlace);
}
