// The rating over time, on the Overview tab.

import { chartPanel } from "@/components/chart-panel";
import { canZoom, MIN_FOR_CHART } from "@/components/lazy-chart";
import { showErrorIn } from "@/components/notice";
import type { Panel } from "@/components/page-tabs";
import type { HistoryPoint, PlayerEntry } from "@/data/types";
import { el } from "@/lib/dom";

export function ratingChart(player: PlayerEntry, points: HistoryPoint[]): Panel {
  if (player.matches < MIN_FOR_CHART) return null;
  return () => {
    const zoom = canZoom(player.matches);
    const { element, chart, status } = chartPanel(zoom);
    async function draw(): Promise<void> {
      status.replaceChildren(el("span", { text: "Loading chart…" }));
      try {
        await chart.load();
        chart.show([{ player, points }], { zoom });
        status.replaceChildren();
      } catch (error) {
        showErrorIn(status, error, () => void draw());
      }
    }
    void draw();
    return element;
  };
}
