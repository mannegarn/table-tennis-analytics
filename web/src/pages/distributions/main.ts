// Entry of the "Rating distributions" page (distributions.html): smooth density curves and
// summary stats for every rating and consistency, men and women in the shared two columns.

import "@/styles/index.css";
import { choiceGroup } from "@/components/choice-group";
import { controlRow } from "@/components/control-row";
import { genderSwitch } from "@/components/gender-columns";
import {
  type DistributionSeriesInput,
  type LazyDistributionChart,
  lazyDistributionChart,
} from "@/components/lazy-chart";
import { listTabs, ownList, type PageList } from "@/components/list-tabs";
import { showErrorIn } from "@/components/notice";
import { startPage } from "@/components/page";
import { loadDistributions } from "@/data/load";
import type { DistributionKind, DistributionsData, Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf } from "@/lib/format";
import { computeCurves, type DensityInput, type ScaleMode } from "@/stats/density";
import {
  needsCrossScaleHint,
  parseKinds,
  parseScale,
  SCALE_LABELS,
  SCALE_MODES,
  SERIES_BY_KIND,
  saveKinds,
  saveScale,
  seriesControls,
  xAxisLabel,
} from "./controls";
import { buildSummaryTable } from "./summary";
import "./distributions.css";

const EMPTY_TEXT = "Turn on one or more ratings above to compare their curves.";
const CROSS_SCALE_TEXT =
  "Consistency sits around 0.8 to 1.2 while ratings sit around 1,000 to 2,700. Switch to Standardised to compare their shapes side by side.";

const HINTS = [
  "Smooth density curves of active players on each list. Match-rating, set-rating and points-rating include every active player with 5 or more matches; the others match the qualified lists on Best against and Consistency.",
  "Raw keeps each rating's own scale. Same mean centres every curve at 0 while keeping its spread. Standardised sets every curve to mean 0 and spread 1 so you can compare shapes directly.",
];

interface GenderPane {
  element: HTMLElement;
  update: (selected: readonly DistributionKind[], scale: ScaleMode) => void;
  startLoad: () => void;
}

/** Persistent column body and lazy ECharts instance for one gender, updated in place. */
function createGenderPane(data: DistributionsData, gender: Gender): GenderPane {
  const byKind = data[gender];
  const noteEl = el("p", { className: "dist-note", text: CROSS_SCALE_TEXT });
  noteEl.hidden = true;

  const chartEl = el("div", { className: "dist-chart" });
  const emptyEl = el("p", { className: "dist-empty", text: EMPTY_TEXT });
  emptyEl.hidden = true;
  const statusEl = el("div", { className: "dist-status", attrs: { "aria-live": "polite" } });
  statusEl.hidden = true;

  const summaryWrap = el("div", { className: "dist-summary-wrap" });
  const element = el("div", { className: "dist-pane" }, [noteEl, chartEl, emptyEl, statusEl, summaryWrap]);
  const chart: LazyDistributionChart = lazyDistributionChart(chartEl);

  let currentKinds: readonly DistributionKind[] = [];
  let currentScale: ScaleMode = "raw";
  let chartReady = false;
  let loadError: unknown = null;
  let loading = false;

  function render(): void {
    noteEl.hidden = !needsCrossScaleHint(currentKinds, currentScale);

    if (currentKinds.length === 0) {
      summaryWrap.replaceChildren();
      summaryWrap.hidden = true;
      emptyEl.hidden = false;
      chartEl.hidden = true;
      statusEl.replaceChildren();
      statusEl.hidden = true;
      if (chartReady) chart.clear();
      return;
    }

    emptyEl.hidden = true;
    summaryWrap.hidden = false;
    summaryWrap.replaceChildren(buildSummaryTable(currentKinds, byKind));

    if (loadError !== null) {
      chartEl.hidden = true;
      statusEl.hidden = false;
      showErrorIn(statusEl, loadError, () => {
        loadError = null;
        startLoad();
        render();
      });
      return;
    }

    if (!chartReady) {
      chartEl.hidden = false;
      statusEl.hidden = false;
      statusEl.replaceChildren(el("span", { text: "Loading chart…" }));
      return;
    }

    chartEl.hidden = false;
    statusEl.replaceChildren();
    statusEl.hidden = true;

    const inputs: DensityInput[] = currentKinds.flatMap((kind) => {
      const series = byKind[kind];
      if (series.values.length === 0) return [];
      const meta = SERIES_BY_KIND[kind];
      return [
        {
          id: kind,
          name: meta.label,
          colorVar: meta.colorVar,
          values: series.values,
          mean: series.mean,
          sd: series.sd,
        },
      ];
    });

    const curves = computeCurves(inputs, currentScale);
    const seriesInputs: DistributionSeriesInput[] = curves.map((curve) => ({
      id: curve.id,
      label: curve.name,
      colorVar: curve.colorVar,
      points: curve.points,
    }));
    chart.show(seriesInputs, { mode: currentScale, xLabel: xAxisLabel(currentKinds, currentScale) });
  }

  function startLoad(): void {
    if (chartReady || loading) return;
    loading = true;
    void chart
      .load()
      .then(() => {
        loading = false;
        chartReady = true;
        render();
      })
      .catch((error: unknown) => {
        loading = false;
        loadError = error;
        render();
      });
  }

  return {
    element,
    update(selected, scale) {
      currentKinds = selected;
      currentScale = scale;
      render();
    },
    startLoad,
  };
}

startPage({
  className: "distributions-page",
  loading: "Loading distributions…",
  load: loadDistributions,
  show: (app, data) => {
    let scale = parseScale(location.search);
    let selected = parseKinds(location.search);

    const panes: Record<Gender, GenderPane> = {
      men: createGenderPane(data, "men"),
      women: createGenderPane(data, "women"),
    };

    const makeList = (): PageList =>
      ownList({
        id: "distributions",
        tab: "Distributions",
        explained: "ratings",
        hints: HINTS,
        count: () => [countOf(selected.length, "curve", "curves")],
        content: (gender) => panes[gender].element,
      });

    const lists = listTabs(genderSwitch(), [makeList()]);

    function updatePanes(): void {
      panes.men.update(selected, scale);
      panes.women.update(selected, scale);
    }

    const scaleChoice = choiceGroup(
      "Scale",
      SCALE_MODES.map((value) => ({ value, label: SCALE_LABELS[value] })),
      scale,
      (next) => {
        scale = next;
        saveScale(scale);
        updatePanes();
      },
    );

    const picker = seriesControls(selected, (next) => {
      const countChanged = next.length !== selected.length;
      selected = next;
      saveKinds(selected);
      if (countChanged) lists.redraw([makeList()]);
      updatePanes();
    });

    app.replaceChildren(
      el("section", { className: "page-head" }, [
        el("h1", { text: "Rating distributions" }),
        el("p", {
          className: "lead",
          text: "How active players are spread across every rating and consistency.",
        }),
        el("div", { className: "controls" }, [controlRow("Scale", scaleChoice.element)]),
        picker.element,
      ]),
      lists.element,
    );

    updatePanes();
    panes.men.startLoad();
    panes.women.startLoad();
  },
});
