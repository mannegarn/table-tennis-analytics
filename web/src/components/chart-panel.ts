// The panel with the rating chart, a line for messages and a hint on zooming.
// Used by Head to head and by the player page.

import { el } from "@/lib/dom";
import { CHART_KEY, type LazyChart, lazyChart } from "./lazy-chart";
import "./chart-panel.css";

/** What works here: two fingers on a phone, the wheel with a mouse. */
const ZOOM = matchMedia("(pointer: coarse)").matches ? "pinch it" : "hold Ctrl and scroll";

export interface ChartPanel {
  element: HTMLElement;
  chart: LazyChart;
  /** For "Loading…" and errors. */
  status: HTMLElement;
}

/** zoom: say how to zoom. The same as in chart.show(). */
export function chartPanel(zoom = true): ChartPanel {
  const canvas = el("div", { className: "chart" });
  const status = el("div", { className: "status", attrs: { "aria-live": "polite" } });
  const element = el("section", { className: "chart-panel panel", attrs: { "aria-label": "Rating over time" } }, [
    canvas,
    status,
    el("p", {
      className: "chart-hint",
      text: zoom ? `${CHART_KEY} To zoom, drag the slider under the chart or ${ZOOM}.` : CHART_KEY,
    }),
  ]);
  return { element, chart: lazyChart(canvas), status };
}
