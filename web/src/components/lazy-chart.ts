// The rating chart, loaded only when it is needed: its code (ECharts) is over 500 kB.
// Pages use this file and never import chart.ts themselves, or it would load at once.

import { formatDate, formatWhole } from "@/lib/format";
import { onThemeChange } from "@/lib/theme";
import type {
  ChartLine,
  DistributionChart,
  DistributionChartOptions,
  DistributionSeriesInput,
  RatingChart,
} from "./chart";
import { NeedsReload } from "./notice";
import "./lazy-chart.css";

export type { DistributionChartOptions, DistributionSeriesInput };

/** What the chart shows, for the text under it. */
export const CHART_KEY = "The line is the rating month by month, the shaded area is its ±, and each dot is a match.";

/** Under this many matches a chart is one or two dots, so there is none. */
export const MIN_FOR_CHART = 5;
/** Up to this many matches there is nothing to zoom in on. */
const MIN_FOR_ZOOM = 11;
export const canZoom = (matches: number): boolean => matches >= MIN_FOR_ZOOM;

/** Get the chart code early. Errors are ignored here: load() tries again and reports them. */
export function preloadChart(): void {
  import("./chart").catch(() => undefined);
}

export interface LazyChart {
  /** Load the chart code. Wait for it before show(). */
  load: () => Promise<void>;
  /** until: the last day of a chart that stops in the past, e.g. "2023-05-31". zoom: with the slider. */
  show: (lines: ChartLine[], options?: { until?: string | undefined; zoom?: boolean }) => void;
  /** Empty the chart, so an old one never stays behind a loading or error message. */
  clear: () => void;
}

export interface LazyDistributionChart {
  /** Load the chart code. Wait for it before show(). */
  load: () => Promise<void>;
  show: (series: readonly DistributionSeriesInput[], options: DistributionChartOptions) => void;
  /** Empty the chart, so an old one never stays behind a loading or error message. */
  clear: () => void;
}

/** For screen readers: a chart is a picture without words. */
function chartLabel(lines: ChartLine[], until?: string): string {
  const when = until ? `on ${formatDate(until)}` : "now";
  const parts = lines.map(({ player }) => {
    const peak = player.peak_date ? ` on ${formatDate(player.peak_date)}` : "";
    return `${player.name} ${when} ${formatWhole(player.rating)}, highest ${formatWhole(player.peak_rating)}${peak}`;
  });
  return `Chart of the rating over time: ${parts.join("; ")}.`;
}

export function lazyChart(container: HTMLElement): LazyChart {
  container.classList.add("rating-chart");
  let code: typeof import("./chart") | null = null;
  let chart: RatingChart | null = null;
  return {
    async load() {
      code = await import("./chart").catch(() => {
        throw new NeedsReload("Could not load the chart. Reload the page.");
      });
    },
    show(lines, { until, zoom } = {}) {
      if (!code) throw new Error("Wait for load() before show().");
      if (!chart) {
        chart = new code.RatingChart(container);
        onThemeChange(() => chart?.refreshTheme());
      }
      chart.show(lines, zoom);
      container.setAttribute("role", "img");
      container.setAttribute("aria-label", chartLabel(lines, until));
    },
    clear() {
      container.removeAttribute("role");
      container.removeAttribute("aria-label");
      chart?.clear();
    },
  };
}

function distributionLabel(series: readonly DistributionSeriesInput[], options: DistributionChartOptions): string {
  const names = series.map((item) => item.label).join(", ");
  return `Distribution chart (${options.xLabel}): ${names}.`;
}

export function lazyDistributionChart(container: HTMLElement): LazyDistributionChart {
  container.classList.add("rating-chart");
  let code: typeof import("./chart") | null = null;
  let chart: DistributionChart | null = null;
  return {
    async load() {
      code = await import("./chart").catch(() => {
        throw new NeedsReload("Could not load the chart. Reload the page.");
      });
    },
    show(series, options) {
      if (!code) throw new Error("Wait for load() before show().");
      if (!chart) {
        chart = new code.DistributionChart(container);
        onThemeChange(() => chart?.refreshTheme());
      }
      chart.show(series, options);
      if (series.length === 0) {
        container.removeAttribute("role");
        container.removeAttribute("aria-label");
        return;
      }
      container.setAttribute("role", "img");
      container.setAttribute("aria-label", distributionLabel(series, options));
    },
    clear() {
      container.removeAttribute("role");
      container.removeAttribute("aria-label");
      chart?.clear();
    },
  };
}
