// Rating-over-time chart, drawn with ECharts.
//
// Only the ECharts parts we use are imported, which keeps the download small.
// Each player gets three series:
//   band-low-N  rating - RD   (invisible, the floor of the band)
//   band-N      2 x RD        (stacked on the floor, shaded: the ±RD band)
//   rating-N    rating        (the line you hover)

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

import "./styles/chart.css";
import { formatDate, formatRating } from "./player-ui";
import type { HistoryPoint, PlayerEntry } from "./types";

use([LineChart, GridComponent, TooltipComponent, DataZoomComponent, LegendComponent, CanvasRenderer]);

type ChartOption = ComposeOption<
  LineSeriesOption | GridComponentOption | TooltipComponentOption | DataZoomComponentOption | LegendComponentOption
>;

export interface ChartLine {
  player: PlayerEntry;
  points: HistoryPoint[];
}

const RATING_PREFIX = "rating-";

function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/** "#1f66c7" + 0.15 -> "rgba(31, 102, 199, 0.15)". */
function withAlpha(hex: string, alpha: number): string {
  const value = Number.parseInt(hex.replace("#", ""), 16);
  return `rgba(${(value >> 16) & 255}, ${(value >> 8) & 255}, ${value & 255}, ${alpha})`;
}

function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
}

function signed(value: number): string {
  return `${value >= 0 ? "+" : "−"}${formatRating(Math.abs(value))}`;
}

function datedPoints(points: HistoryPoint[]): (HistoryPoint & { date: string })[] {
  return points.filter((p): p is HistoryPoint & { date: string } => p.date !== null);
}

function tooltipHtml(line: ChartLine, point: HistoryPoint, colour: string): string {
  const round = point.round ? ` (${escapeHtml(point.round)})` : "";
  const opponent = escapeHtml(point.opponent) + (point.opponent_org ? ` (${escapeHtml(point.opponent_org)})` : "");
  const resultWord = point.result === "W" ? "Won" : point.result === "L" ? "Lost" : "Drew";
  const score = point.score ? ` ${escapeHtml(point.score)}` : "";
  return `
    <div class="tt">
      <div class="tt-player" style="color:${colour}">${escapeHtml(line.player.name)}</div>
      <div class="tt-muted">${formatDate(point.date)} · ${escapeHtml(point.event)}${round}</div>
      <div><b class="tt-${point.result}">${resultWord}${score}</b> vs ${opponent}</div>
      <div>Rating <b>${formatRating(point.rating)}</b> (${signed(point.delta)}) ±${Math.round(point.rd)}</div>
    </div>`;
}

function buildOption(lines: ChartLine[]): ChartOption {
  const ink = cssVar("--ink");
  const muted = cssVar("--muted");
  const line = cssVar("--line");
  const surface = cssVar("--surface");
  const colours = [cssVar("--series-1"), cssVar("--series-2")];
  const font = cssVar("--font-text");

  const series: LineSeriesOption[] = lines.flatMap(({ player, points }, i) => {
    const colour = colours[i % colours.length] ?? ink;
    const dated = datedPoints(points);
    const x = (p: { date: string }): number => Date.parse(p.date);
    const band = {
      type: "line" as const,
      stack: `band-${i}`,
      symbol: "none",
      silent: true,
      lineStyle: { opacity: 0 },
      emphasis: { disabled: true },
    };
    return [
      { ...band, id: `band-low-${i}`, data: dated.map((p) => [x(p), p.rating - p.rd]) },
      {
        ...band,
        id: `band-${i}`,
        areaStyle: { color: withAlpha(colour, 0.18) },
        data: dated.map((p) => [x(p), 2 * p.rd]),
      },
      {
        type: "line",
        id: `${RATING_PREFIX}${i}`,
        name: player.name,
        color: colour,
        data: dated.map((p) => [x(p), p.rating]),
        showSymbol: dated.length <= 250,
        symbolSize: 5,
        lineStyle: { width: 2.2 },
        emphasis: { focus: "series" },
      },
    ];
  });

  return {
    animationDuration: 400,
    textStyle: { fontFamily: font, color: muted },
    legend: {
      data: lines.map((l) => l.player.name),
      top: 0,
      textStyle: { color: ink, fontSize: 14 },
      icon: "roundRect",
    },
    // Keep the axis labels inside the box (ECharts 6 name for `containLabel`).
    grid: {
      left: 8,
      right: 16,
      top: 40,
      bottom: 64,
      outerBoundsMode: "same",
      outerBoundsContain: "axisLabel",
    },
    xAxis: {
      type: "time",
      axisLine: { lineStyle: { color: line } },
      axisLabel: { color: muted },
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
    dataZoom: [
      // Wheel zoom only with Ctrl, so a normal wheel still scrolls the page.
      { type: "inside", xAxisIndex: 0, zoomOnMouseWheel: "ctrl", moveOnMouseWheel: false },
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
      extraCssText: "box-shadow: var(--shadow); border-radius: 10px; max-width: 360px; white-space: normal;",
      formatter: (raw) => {
        const params = (Array.isArray(raw) ? raw : [raw]) as { seriesId?: string; dataIndex: number }[];
        return params
          .filter((p) => p.seriesId?.startsWith(RATING_PREFIX))
          .map((p) => {
            const i = Number(p.seriesId?.slice(RATING_PREFIX.length));
            const chartLine = lines[i];
            const point = chartLine ? datedPoints(chartLine.points)[p.dataIndex] : undefined;
            return chartLine && point ? tooltipHtml(chartLine, point, colours[i] ?? ink) : "";
          })
          .join("");
      },
    },
    series,
  };
}

/** A chart in container that redraws for new players or a new theme. */
export class RatingChart {
  private readonly chart: ECharts;
  private lines: ChartLine[] = [];
  private readonly resizeObserver: ResizeObserver;

  constructor(container: HTMLElement) {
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
    this.resizeObserver = new ResizeObserver(() => this.chart.resize());
    this.resizeObserver.observe(container);
  }

  show(lines: ChartLine[]): void {
    this.lines = lines;
    // notMerge: replace everything, so removed players disappear.
    this.chart.setOption(buildOption(lines), { notMerge: true });
  }

  /** Clear the canvas so an old chart never stays behind a loading or error state. */
  clear(): void {
    this.lines = [];
    this.chart.clear();
  }

  /** Re-read the colours after a theme change. */
  refreshTheme(): void {
    if (this.lines.length > 0) this.show(this.lines);
  }
}
