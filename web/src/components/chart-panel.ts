// The panel with the rating chart, a line for messages and a hint on zooming.
// Used by Head to head and by the player page.

import { el } from "@/lib/dom";
import { CHART_KEY, type LazyChart, lazyChart } from "./lazy-chart";
import "./chart-panel.css";

export interface ChartPanel {
  element: HTMLElement;
  chart: LazyChart;
  /** For "Loading…" and errors. */
  status: HTMLElement;
}

export function chartPanel(): ChartPanel {
  const canvas = el("div", { className: "chart" });
  const status = el("div", { className: "status", attrs: { "aria-live": "polite" } });
  const element = el("section", { className: "chart-panel panel", attrs: { "aria-label": "Rating over time" } }, [
    canvas,
    status,
    el("p", {
      className: "chart-hint",
      text: `${CHART_KEY} To zoom, drag the slider under the chart or hold Ctrl and scroll.`,
    }),
  ]);
  return { element, chart: lazyChart(canvas), status };
}
