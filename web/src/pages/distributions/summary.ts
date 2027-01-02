// Compact summary table below each gender's distribution chart: player count, mean, median and spread (SD).

import type { DistributionKind, DistributionSeries } from "@/data/types";
import { el } from "@/lib/dom";
import { formatWhole } from "@/lib/format";
import { SERIES_BY_KIND } from "./controls";

/** Format a summary statistic: whole numbers for Glicko ratings, 2 decimals for consistency. */
export function formatStat(value: number, kind: DistributionKind): string {
  return kind === "consistency" ? value.toFixed(2) : formatWhole(value);
}

/** Build the summary table for the currently active distributions of one gender. */
export function buildSummaryTable(
  selected: readonly DistributionKind[],
  byKind: Record<DistributionKind, DistributionSeries>,
): HTMLTableElement {
  const rows = selected.map((kind) => {
    const meta = SERIES_BY_KIND[kind];
    const series = byKind[kind];
    const empty = series.n === 0;
    return el("tr", { attrs: { "data-kind": kind } }, [
      el("th", { attrs: { scope: "row" } }, [
        el("span", { className: "dist-name" }, [
          el("span", {
            className: "dist-dot",
            attrs: { "aria-hidden": "true", style: `background: var(${meta.colorVar})` },
          }),
          el("span", { text: meta.label }),
        ]),
      ]),
      el("td", { className: "num", text: formatWhole(series.n) }),
      el("td", { className: "num", text: empty ? "–" : formatStat(series.mean, kind) }),
      el("td", { className: "num", text: empty ? "–" : formatStat(series.median, kind) }),
      el("td", { className: "num", text: empty ? "–" : formatStat(series.sd, kind) }),
    ]);
  });

  return el("table", { className: "dist-summary" }, [
    el("thead", {}, [
      el("tr", {}, [
        el("th", { text: "Rating", attrs: { scope: "col" } }),
        el("th", { className: "num", text: "Players", attrs: { scope: "col" } }),
        el("th", { className: "num", text: "Mean", attrs: { scope: "col" } }),
        el("th", { className: "num", text: "Median", attrs: { scope: "col" } }),
        el("th", { className: "num", text: "Spread", attrs: { scope: "col" } }),
      ]),
    ]),
    el("tbody", {}, rows),
  ]);
}
