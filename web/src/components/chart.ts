// Rating-over-time chart, drawn with ECharts.
//
// Pages do not import this file but lazy-chart.ts, which loads it when it is needed.
//
// Only the ECharts parts we use are imported, which keeps the download small.
// Each player gets four series:
//   trend-N     rating at the end of each month (the line, see stats/trend.ts)
//   band-low-N  the same, rating - RD   (invisible, the floor of the band)
//   band-N      the same, 2 x RD        (stacked on the floor, shaded: the ±RD band)
//   match-N     rating after every match (the faint dots, and what the box shows)

import { LineChart, type LineSeriesOption } from "echarts/charts";
import {
  DataZoomComponent,
  type DataZoomComponentOption,
  GridComponent,
  type GridComponentOption,
  LegendComponent,
  type LegendComponentOption,
  TooltipComponent,
  type TooltipComponentOption,
} from "echarts/components";
import { type ComposeOption, type ECharts, init, use } from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";

import type { HistoryPoint, PlayerEntry } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDate, formatDecimal, formatScore, formatSigned, formatWhole, formatWholeSigned } from "@/lib/format";
import { lessMotion } from "@/lib/motion";
import type { ScaleMode } from "@/stats/density";
import { eventWithRound, roundName } from "@/stats/rounds";
import { monthlyTrend, smoothTrend } from "@/stats/trend";
import { topEnd } from "./top-end";
import "./chart.css";

use([LineChart, GridComponent, TooltipComponent, DataZoomComponent, LegendComponent, CanvasRenderer]);

type ChartOption = ComposeOption<
  LineSeriesOption | GridComponentOption | TooltipComponentOption | DataZoomComponentOption | LegendComponentOption
>;

export interface ChartLine {
  player: PlayerEntry;
  points: HistoryPoint[];
}

export interface DistributionSeriesInput {
  id: string;
  label: string;
  colorVar: string;
  points: readonly [number, number][];
}

export interface DistributionChartOptions {
  mode: ScaleMode;
  xLabel: string;
}

const MATCH_PREFIX = "match-";

function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/** "#1f66c7" + 0.15 -> "rgba(31, 102, 199, 0.15)". */
function withAlpha(hex: string, alpha: number): string {
  const clean = hex.trim().replace("#", "");
  if (!/^[0-9a-f]{6}$/i.test(clean)) return hex;
  const value = Number.parseInt(clean, 16);
  return `rgba(${(value >> 16) & 255}, ${(value >> 8) & 255}, ${value & 255}, ${alpha})`;
}

function datedPoints(points: HistoryPoint[]): (HistoryPoint & { date: string })[] {
  return points.filter((p): p is HistoryPoint & { date: string } => p.date !== null);
}

// ---------- The box with the matches of one date ----------

/** At least one match. */
type Matches = [HistoryPoint, ...HistoryPoint[]];

/** Lines per player, so the box fits on a phone. The data has up to 11 matches on one date. */
const MOST_LINES = { onePlayer: 8, twoPlayers: 5 };
/** With more matches than this, a phone leaves the rounds out: there they take a line of their own. */
const ROUNDS_ON_PHONE = 3;
/** Pixels between the mouse and the box, and between the box and the edge of the screen. */
const MOUSE_GAP = 16;
const SCREEN_GAP = 8;

function byEvent(matches: HistoryPoint[]): Matches[] {
  const events = new Map<string, Matches>();
  for (const match of matches) {
    const event = events.get(match.event);
    if (event) event.push(match);
    else events.set(match.event, [match]);
  }
  return [...events.values()];
}

/** One line, in the columns of chart.css. The spaces at the start keep the words apart in the plain text. */
function matchLine(match: HistoryPoint, show: { round: boolean; delta: boolean }): HTMLElement {
  const resultWord = match.result === "W" ? "Won" : match.result === "L" ? "Lost" : "Drew";
  const opponent = match.opponent + (match.opponent_org ? ` (${match.opponent_org})` : "");
  return el("div", { className: "tt-match" }, [
    el("b", { className: `tt-${match.result}`, text: `${resultWord} ${formatScore(match.score)}`.trim() }),
    el("span", { className: "tt-who" }, [
      el("span", { text: ` vs ${opponent}` }),
      document.createTextNode(" "),
      show.round ? el("span", { className: "tt-round", text: roundName(match.round) ?? "" }) : null,
    ]),
    show.delta ? el("span", { className: "tt-delta", text: ` ${formatSigned(match.delta)}` }) : null,
  ]);
}

/** One player on one date: the name, date and event once, a line per match, and the rating after the last one. */
function tooltipPart(player: PlayerEntry, matches: Matches, colour: string, mostLines: number): HTMLElement {
  const first = matches[0];
  const last = matches.at(-1) ?? first;
  // Never "and 1 more": the match itself takes no more room than that.
  const shown = matches.length > mostLines ? matches.slice(0, mostLines - 1) : matches;
  const hidden = matches.length - shown.length;

  const events = byEvent(shown).flatMap((group, i) => {
    const sameRound = group.every((match) => match.round === group[0].round);
    const event = sameRound ? eventWithRound(group[0]) : group[0].event;
    const show = { round: !sameRound, delta: matches.length > 1 };
    return [
      el("div", { className: "tt-muted", text: i === 0 ? `${formatDate(first.date)} · ${event}` : event }),
      el(
        "div",
        { className: matches.length > ROUNDS_ON_PHONE ? "tt-matches tt-many" : "tt-matches" },
        group.map((match) => matchLine(match, show)),
      ),
    ];
  });

  // Rounded, as the sum can end just below zero (-0.0000000000002), which would read "−0.0".
  const change = Math.round((last.rating - (first.rating - first.delta)) * 10) / 10;
  return el("div", { className: "tt" }, [
    el("div", { className: "tt-player", text: player.name, attrs: { style: `color: ${colour}` } }),
    ...events,
    hidden > 0 ? el("div", { className: "tt-muted", text: `and ${hidden} more` }) : null,
    el("div", {}, [
      document.createTextNode("Rating "),
      el("b", { text: formatWhole(last.rating) }),
      document.createTextNode(` (${formatSigned(change)}) ±${Math.round(last.rd)}`),
    ]),
  ]);
}

/** Top and bottom of what you can see: the window below the top bar, or the part of the pop-up that scrolls. */
function visibleRange(container: HTMLElement): { top: number; bottom: number } {
  let top = container.closest("dialog") ? 0 : topEnd(); // A dialog lies over the bar.
  let bottom = document.documentElement.clientHeight;
  for (let part = container.parentElement; part && part !== document.body; part = part.parentElement) {
    if (getComputedStyle(part).overflowY === "visible") continue;
    const rect = part.getBoundingClientRect();
    top = Math.max(top, rect.top);
    bottom = Math.min(bottom, rect.bottom);
  }
  return { top, bottom };
}

/** Between low and high. If both cannot hold, low wins: a box that is too tall then shows its start. */
function clamp(value: number, low: number, high: number): number {
  return Math.max(low, Math.min(value, high));
}

/**
 * Where the box goes, in pixels from the corner of the chart. Beside the mouse, inside the chart
 * if it can. A phone has no room beside the finger: there it goes above it, or else below.
 */
function boxPlace(
  container: HTMLElement,
  [x, y]: [number, number],
  [width, height]: [number, number],
): [number, number] {
  const chart = container.getBoundingClientRect();
  const visible = visibleRange(container);
  const highest = visible.top - chart.top + SCREEN_GAP;
  const lowest = visible.bottom - chart.top - SCREEN_GAP - height;
  const onScreen = (top: number): number => clamp(top, highest, lowest);
  const beside = onScreen(clamp(y + MOUSE_GAP, 0, chart.height - height));

  const right = x + MOUSE_GAP;
  if (right + width <= chart.width) return [right, beside];
  const left = x - MOUSE_GAP - width;
  if (left >= 0) return [left, beside];
  const above = y - MOUSE_GAP - height;
  return [clamp(x - width / 2, 0, chart.width - width), onScreen(above >= highest ? above : y + MOUSE_GAP)];
}

// ---------- The chart ----------

/** zoom: with the slider under the chart. */
function buildOption(lines: ChartLine[], container: HTMLElement, zoom: boolean): ChartOption {
  const ink = cssVar("--ink");
  const muted = cssVar("--muted");
  const line = cssVar("--line");
  const surface = cssVar("--surface");
  const colours = [cssVar("--series-1"), cssVar("--series-2")];
  const font = cssVar("--font-text");
  // Small dots are lost on an almost empty chart. The same size for both players, so it means nothing.
  const fewDots = lines.every(({ points }) => points.length <= 50);
  const comparing = lines.length > 1;
  const calm = lessMotion().matches;

  const series: LineSeriesOption[] = lines.flatMap(({ player, points }, i) => {
    const colour = colours[i % colours.length] ?? ink;
    const second = comparing && i % 2 === 1;
    const dated = datedPoints(points);
    const trend = smoothTrend(monthlyTrend(dated));
    // The same name for all four, so a click on the name in the legend hides the player as a whole.
    const shared = { type: "line" as const, name: player.name, color: colour };
    const monthly = {
      ...shared,
      symbol: "none",
      silent: true,
      emphasis: { disabled: true },
      // The box shows the matches nearest to the mouse. With the month ends in the race it was often empty.
      tooltip: { show: false },
    };
    const band = { ...monthly, stack: `band-${i}`, lineStyle: { opacity: 0 } };
    return [
      // First, so the legend takes its colour and the slider under the chart its shape.
      // With two players, the second uses a dashed line and diamond dots so colour is not the only cue.
      {
        ...monthly,
        id: `trend-${i}`,
        lineStyle: { width: 2.4, type: second ? ([7, 4] as number[]) : "solid" },
        z: 3,
        data: trend.map((p) => [p.time, p.rating]),
      },
      { ...band, id: `band-low-${i}`, data: trend.map((p) => [p.time, p.rating - p.rd]) },
      {
        ...band,
        id: `band-${i}`,
        areaStyle: { color: withAlpha(colour, 0.14) },
        data: trend.map((p) => [p.time, 2 * p.rd]),
      },
      {
        ...shared,
        id: `${MATCH_PREFIX}${i}`,
        data: dated.map((p) => [Date.parse(p.date), p.rating]),
        symbol: second ? "diamond" : "circle",
        symbolSize: fewDots ? (second ? 9 : 8) : second ? 5 : 4,
        showAllSymbol: true,
        lineStyle: { width: 0 },
        itemStyle: { opacity: fewDots ? 0.7 : 0.45 },
        // The matches of the date under the mouse stand out.
        emphasis: { scale: 1.8, itemStyle: { opacity: 1 }, lineStyle: { width: 0 } },
      },
    ];
  });

  return {
    animation: !calm,
    animationDuration: calm ? 0 : 400,
    textStyle: { fontFamily: font, color: muted },
    legend: {
      data: lines.map((l, i) => ({
        name: l.player.name,
        icon: comparing && i % 2 === 1 ? "diamond" : "roundRect",
      })),
      top: 0,
      textStyle: { color: ink, fontSize: 14 },
    },
    // Keep the axis labels inside the box (ECharts 6 name for `containLabel`).
    grid: {
      left: 8,
      right: 16,
      top: 40,
      bottom: zoom ? 64 : 12,
      outerBoundsMode: "same",
      outerBoundsContain: "axisLabel",
    },
    xAxis: {
      type: "time",
      // Matches have a date but no time, so no hours on the axis.
      minInterval: 24 * 60 * 60 * 1000,
      axisLine: { lineStyle: { color: line } },
      // Zoomed in, "Aug" and the "2" after it were printed over each other. Now one of them goes,
      // so the day needs its month: "2 Aug".
      axisLabel: { color: muted, hideOverlap: true, formatter: { day: "{d} {MMM}" } },
      splitLine: { show: false },
    },
    yAxis: {
      type: "value",
      scale: true,
      name: "Rating",
      nameTextStyle: { color: muted, align: "left" },
      axisLabel: { color: muted },
      splitLine: { lineStyle: { color: line } },
    },
    dataZoom: !zoom
      ? []
      : [
          // Wheel zoom only with Ctrl, so a normal wheel still scrolls the page.
          // Without preventDefaultMouseMove: false, a finger that starts on the chart cannot scroll the page.
          {
            type: "inside",
            xAxisIndex: 0,
            zoomOnMouseWheel: "ctrl",
            moveOnMouseWheel: false,
            preventDefaultMouseMove: false,
          },
          {
            type: "slider",
            xAxisIndex: 0,
            height: 26,
            bottom: 12,
            borderColor: line,
            textStyle: { color: muted },
            fillerColor: withAlpha(colours[0] ?? "#888888", 0.15),
            dataBackground: { lineStyle: { color: muted }, areaStyle: { color: line } },
          },
        ],
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "line", lineStyle: { color: muted } },
      backgroundColor: surface,
      borderColor: line,
      textStyle: { color: ink, fontSize: 13 },
      // z-index: over the text of the page header (1) and under the top bar (10). ECharts sets 9999999.
      extraCssText:
        "box-shadow: var(--shadow); border-radius: var(--radius-s); corner-shape: var(--corner); max-width: min(440px, 100%); white-space: normal; z-index: 2;",
      position: (mouse, _params, _box, _rect, size) => boxPlace(container, mouse, size.contentSize),
      formatter: (raw) => {
        // Every match on the date nearest to the mouse, of every line in the chart.
        const params = (Array.isArray(raw) ? raw : [raw]) as { seriesId?: string; dataIndex: number }[];
        const parts = lines.flatMap(({ player, points }, i) => {
          const dated = datedPoints(points);
          const [first, ...others] = params
            .filter((p) => p.seriesId === `${MATCH_PREFIX}${i}`)
            .flatMap((p) => dated[p.dataIndex] ?? []);
          const matches: Matches | null = first ? [first, ...others] : null;
          return matches ? [{ player, matches, colour: colours[i] ?? ink }] : [];
        });
        const mostLines = parts.length > 1 ? MOST_LINES.twoPlayers : MOST_LINES.onePlayer;
        return parts.map(({ player, matches, colour }) => tooltipPart(player, matches, colour, mostLines));
      },
    },
    series,
  };
}

/** A chart in container that redraws for new players or a new theme. */
export class RatingChart {
  private readonly chart: ECharts;
  private lines: ChartLine[] = [];
  private zoom = true;
  private readonly resizeObserver: ResizeObserver;

  constructor(private readonly container: HTMLElement) {
    // ECharts stops the page scrolling on any wheel event over the chart, even
    // when zoomOnMouseWheel is "ctrl". Catch wheel events without Ctrl first
    // (capture phase) so they never reach ECharts and the page scrolls.
    for (const type of ["wheel", "mousewheel"]) {
      container.addEventListener(
        type,
        (event) => {
          if (!(event as WheelEvent).ctrlKey) event.stopPropagation();
        },
        { capture: true },
      );
    }
    this.chart = init(container, undefined, { renderer: "canvas" });
    // In a tab that is not shown it has no size. Back in view it is as it was, so nothing is drawn again.
    this.resizeObserver = new ResizeObserver(() => {
      const { clientWidth: width, clientHeight: height } = container;
      const same = width === this.chart.getWidth() && height === this.chart.getHeight();
      if (width > 0 && !same) this.chart.resize();
    });
    this.resizeObserver.observe(container);
  }

  show(lines: ChartLine[], zoom = true): void {
    this.lines = lines;
    this.zoom = zoom;
    // notMerge: replace everything, so removed players disappear.
    this.chart.setOption(buildOption(lines, this.container, zoom), { notMerge: true });
  }

  /** Clear the canvas so an old chart never stays behind a loading or error state. */
  clear(): void {
    this.lines = [];
    this.chart.clear();
  }

  /** Re-read the colours after a theme change. */
  refreshTheme(): void {
    if (this.lines.length > 0) this.show(this.lines, this.zoom);
  }
}

// ---------- Distribution curves chart ----------

/** True when the x-axis spans a small unit scale like consistency ratios rather than Glicko ratings. */
function isSmallXScale(seriesList: readonly DistributionSeriesInput[]): boolean {
  let min = Number.POSITIVE_INFINITY;
  let max = Number.NEGATIVE_INFINITY;
  for (const series of seriesList) {
    for (const [x] of series.points) {
      if (x < min) min = x;
      if (x > max) max = x;
    }
  }
  return Number.isFinite(min) && Number.isFinite(max) && max - min < 10;
}

function formatDistTick(value: number, mode: ScaleMode, smallScale: boolean): string {
  if (mode === "standard") {
    if (Math.abs(value) < 1e-9) return "0";
    const sign = value > 0 ? "+" : "−";
    const abs = Math.abs(value);
    const num = Math.abs(abs - Math.round(abs)) < 1e-6 ? String(Math.round(abs)) : formatDecimal(abs);
    return `${sign}${num}σ`;
  }
  if (mode === "mean") {
    if (Math.abs(value) < 1e-9) return "0";
    if (smallScale) return `${value > 0 ? "+" : "−"}${Math.abs(value).toFixed(2)}`;
    return formatWholeSigned(Math.round(value));
  }
  return smallScale ? value.toFixed(2) : formatWhole(value);
}

function formatDistX(value: number, mode: ScaleMode, smallScale: boolean): string {
  if (mode === "standard") {
    if (Math.abs(value) < 0.005) return "0σ";
    return `${value > 0 ? "+" : "−"}${Math.abs(value).toFixed(2)}σ`;
  }
  if (mode === "mean") {
    if (smallScale) {
      if (Math.abs(value) < 0.0005) return "0.00";
      return `${value > 0 ? "+" : "−"}${Math.abs(value).toFixed(3)}`;
    }
    if (Math.abs(value) < 0.5) return "0";
    return formatWholeSigned(Math.round(value));
  }
  return smallScale ? value.toFixed(3) : formatWhole(value);
}

function formatDensity(value: number): string {
  if (value <= 0) return "0";
  if (value >= 0.1) return value.toFixed(3);
  if (value >= 0.001) return value.toFixed(4);
  return value.toFixed(5);
}

interface AxisTooltipItem {
  seriesName?: string;
  color?: unknown;
  value?: unknown;
}

function buildDistributionOption(
  seriesList: readonly DistributionSeriesInput[],
  options: DistributionChartOptions,
  container: HTMLElement,
): ChartOption {
  const ink = cssVar("--ink");
  const muted = cssVar("--muted");
  const line = cssVar("--line");
  const surface = cssVar("--surface");
  const font = cssVar("--font-text");
  const calm = lessMotion().matches;
  const smallScale = options.mode !== "standard" && isSmallXScale(seriesList);

  const series: LineSeriesOption[] = seriesList.map((item) => {
    const colour = cssVar(item.colorVar) || ink;
    return {
      type: "line",
      id: item.id,
      name: item.label,
      color: colour,
      smooth: 0.25,
      showSymbol: false,
      symbol: "circle",
      symbolSize: 6,
      lineStyle: { width: 2.2 },
      areaStyle: { color: withAlpha(colour, 0.1) },
      data: item.points.map(([x, y]) => [x, y]),
    };
  });

  return {
    animation: !calm,
    animationDuration: calm ? 0 : 400,
    textStyle: { fontFamily: font, color: muted },
    grid: {
      left: 16,
      right: 16,
      top: 32,
      bottom: 42,
      outerBoundsMode: "same",
      outerBoundsContain: "axisLabel",
    },
    xAxis: {
      type: "value",
      scale: true,
      name: options.xLabel,
      nameLocation: "middle",
      nameGap: 28,
      nameTextStyle: { color: muted, fontSize: 13 },
      axisLine: { lineStyle: { color: line } },
      axisLabel: {
        color: muted,
        hideOverlap: true,
        formatter: (value: number) => formatDistTick(value, options.mode, smallScale),
      },
      splitLine: { show: false },
    },
    yAxis: {
      type: "value",
      min: 0,
      name: "Density",
      nameTextStyle: { color: muted, align: "left" },
      axisLabel: { show: false },
      axisTick: { show: false },
      splitNumber: 4,
      splitLine: { lineStyle: { color: line, opacity: 0.6 } },
    },
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "line", lineStyle: { color: muted } },
      backgroundColor: surface,
      borderColor: line,
      textStyle: { color: ink, fontSize: 13 },
      extraCssText:
        "box-shadow: var(--shadow); border-radius: var(--radius-s); corner-shape: var(--corner); max-width: min(360px, 100%); white-space: normal; z-index: 2;",
      position: (mouse, _params, _box, _rect, size) => boxPlace(container, mouse, size.contentSize),
      formatter: (raw) => {
        const items = (Array.isArray(raw) ? raw : [raw]) as AxisTooltipItem[];
        const rows = items
          .flatMap((item) => {
            if (!Array.isArray(item.value) || item.value.length < 2) return [];
            const x = Number(item.value[0]);
            const y = Number(item.value[1]);
            if (!Number.isFinite(x) || !Number.isFinite(y)) return [];
            return [{ label: item.seriesName ?? "", colour: typeof item.color === "string" ? item.color : ink, x, y }];
          })
          .sort((a, b) => b.y - a.y);

        const first = rows[0];
        if (!first) return "";

        return el("div", { className: "tt tt-dist" }, [
          el("div", {
            className: "tt-dist-x",
            text: `${options.xLabel}: ${formatDistX(first.x, options.mode, smallScale)}`,
          }),
          ...rows.map((row) =>
            el("div", { className: "tt-dist-row" }, [
              el("span", { className: "tt-dist-dot", attrs: { style: `background: ${row.colour}` } }),
              el("span", { className: "tt-dist-name", text: row.label }),
              el("span", { className: "tt-dist-val", text: formatDensity(row.y) }),
            ]),
          ),
        ]);
      },
    },
    series,
  };
}

/** A density-curves chart in container that redraws for new series or a new theme. */
export class DistributionChart {
  private readonly chart: ECharts;
  private series: readonly DistributionSeriesInput[] = [];
  private options: DistributionChartOptions = { mode: "raw", xLabel: "Rating" };
  private readonly resizeObserver: ResizeObserver;

  constructor(private readonly container: HTMLElement) {
    this.chart = init(container, undefined, { renderer: "canvas" });
    this.resizeObserver = new ResizeObserver(() => {
      const { clientWidth: width, clientHeight: height } = container;
      const same = width === this.chart.getWidth() && height === this.chart.getHeight();
      if (width > 0 && !same) this.chart.resize();
    });
    this.resizeObserver.observe(container);
  }

  show(series: readonly DistributionSeriesInput[], options: DistributionChartOptions): void {
    this.series = series;
    this.options = options;
    if (series.length === 0) {
      this.chart.clear();
      return;
    }
    this.chart.setOption(buildDistributionOption(series, options, this.container), { notMerge: true });
  }

  /** Clear the canvas so an old chart never stays behind an empty or error state. */
  clear(): void {
    this.series = [];
    this.chart.clear();
  }

  /** Re-read the colours after a theme change. */
  refreshTheme(): void {
    if (this.series.length > 0) this.show(this.series, this.options);
  }
}
