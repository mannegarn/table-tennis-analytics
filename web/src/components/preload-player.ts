// Get a player's pop-up ready before the click. Resting the mouse on a row, or
// reaching it with the Tab key, downloads that player's history, and the chart
// code if the pop-up has a chart, so they are there by the time it opens.
//
// Not done on touch: there a finger on a row usually means scrolling, and the
// chart code is over 500 kB.

import { loadHistory } from "@/data/load";
import { savingData } from "@/lib/saving-data";
import { preloadChart } from "./lazy-chart";

// Sweeping the mouse down the list crosses many rows. Only a short rest counts.
const REST_MS = 70;

function preloadPlayer(playerSk: string, chart: boolean): void {
  if (savingData()) return;
  // Errors are ignored here: the pop-up tries again and shows any problem.
  loadHistory(playerSk).catch(() => undefined);
  if (chart) preloadChart();
}

/** Preload a player when the mouse rests on their row or it gets keyboard focus. */
export function preloadOnHover(row: HTMLElement, playerSk: string, { chart }: { chart: boolean }): void {
  let timer: number | undefined;
  const start = (): void => {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => preloadPlayer(playerSk, chart), REST_MS);
  };
  const cancel = (): void => window.clearTimeout(timer);
  row.addEventListener("pointerenter", (event) => {
    if (event.pointerType !== "touch") start();
  });
  row.addEventListener("pointerleave", cancel);
  row.addEventListener("focusin", (event) => {
    // Keyboard only: a tap also focuses the photo or the name.
    if (event.target instanceof Element && event.target.matches(":focus-visible")) start();
  });
  row.addEventListener("focusout", cancel);
}
