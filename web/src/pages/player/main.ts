// Player page (player.html?player=<sk>): numbers, rating chart, win rates,
// stand-out match-ups, opponents and every match. All sums: player-record.ts.
//
// Opened in a new tab from the pop-up and the head to head cards. Without a
// player in the address (the Players tab) it shows search-page.ts.

import "@/styles/index.css";
import { chartPanel } from "@/components/chart-panel";
import { preloadChart } from "@/components/lazy-chart";
import { showErrorIn } from "@/components/notice";
import { startPage } from "@/components/page";
import { loadHistory, loadLeaderboard } from "@/data/load";
import type { HistoryPoint, LeaderboardData, PlayerEntry, Players } from "@/data/types";
import { el } from "@/lib/dom";
import { allPlayers } from "@/stats/players";
import { playerHeader } from "./header";
import { allMatches } from "./match-table";
import { matchups, opponentLists } from "./opponents";
import { opponents } from "./player-record";
import { searchPage } from "./search-page";
import { singlesRates, teamRates } from "./win-rates";
import "./player.css";

const playerInAddress = (): string | null => new URLSearchParams(location.search).get("player");

/** Everything under the chart. */
function details(players: Players, player: PlayerEntry, points: HistoryPoint[]): HTMLElement[] {
  const list = opponents(points);
  return [
    singlesRates(points),
    teamRates(points),
    matchups(players, player, points, list),
    opponentLists(players, player, list),
    allMatches(players, player, points),
  ].filter((part) => part !== null);
}

function showPlayer(app: HTMLElement, trendDays: number, players: Players, player: PlayerEntry): void {
  document.title = `${player.name} · PingPongStats`;
  const { element, chart, status } = chartPanel();
  const rest = el("div");
  app.replaceChildren(playerHeader(player, trendDays), element, rest);

  async function loadMatches(): Promise<void> {
    status.replaceChildren(el("span", { text: "Loading matches…" }));
    try {
      const chartReady = chart.load();
      chartReady.catch(() => undefined); // Handled below, once the matches are in.
      const { points } = await loadHistory(player.player_sk);
      // The lists do not wait for the chart code, which is the largest download.
      rest.replaceChildren(...details(players, player, points));
      await chartReady;
      chart.show([{ player, points }]);
      status.replaceChildren();
    } catch (error) {
      showErrorIn(status, error, () => void loadMatches());
    }
  }
  void loadMatches();
}

startPage({
  id: "players",
  loading: "Loading player…",
  load: (): Promise<LeaderboardData> => {
    // The largest download. Started now, it arrives together with the data.
    if (playerInAddress()) preloadChart();
    return loadLeaderboard();
  },
  show: (app, data) => {
    const entries = allPlayers(data);
    const players: Players = new Map(entries.map((p) => [p.player_sk, p]));
    const sk = playerInAddress();
    const player = sk ? players.get(sk) : undefined;
    app.classList.toggle("player-page", player !== undefined);
    if (player) showPlayer(app, data.trend_days, players, player);
    else app.replaceChildren(...searchPage(entries, sk !== null));
  },
});
