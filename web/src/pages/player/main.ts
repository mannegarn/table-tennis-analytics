// Player page (player.html?player=<sk>): numbers, rating chart, win rates,
// stand-out match-ups, opponents and every match. All sums: player-record.ts.
//
// Opened from the pop-up, the head to head cards and the winning streaks. Without a
// player in the address (the Players tab) it shows search-page.ts.

import "@/styles/index.css";
import { chartPanel } from "@/components/chart-panel";
import { preloadChart } from "@/components/lazy-chart";
import { showErrorIn } from "@/components/notice";
import { startPage } from "@/components/page";
import { loadHistory, loadLeaderboard } from "@/data/load";
import type { HistoryFile, LeaderboardData, PlayerEntry, Players } from "@/data/types";
import { el } from "@/lib/dom";
import { opponents } from "@/stats/opponents";
import { allPlayers } from "@/stats/players";
import { clutchPanel } from "./clutch";
import { playerHeader } from "./header";
import { allMatches } from "./match-table";
import { matchups, opponentLists } from "./opponents";
import { searchPage } from "./search-page";
import { singlesRates, teamRates } from "./win-rates";
import "./player.css";

const playerInAddress = (): string | null => new URLSearchParams(location.search).get("player");

/** Everything under the chart. */
function details(players: Players, player: PlayerEntry, { points, clutch }: HistoryFile): HTMLElement[] {
  const list = opponents(points);
  const matches = allMatches(players, player, points);
  return [
    singlesRates(player.player_sk, points, matches.open),
    clutchPanel(player.player_sk, clutch),
    teamRates(points),
    matchups(players, player, points, list),
    opponentLists(players, player, list),
    matches.element,
  ].filter((part) => part !== null);
}

function showPlayer(app: HTMLElement, data: LeaderboardData, players: Players, player: PlayerEntry): void {
  document.title = `${player.name} · PingPongStats`;
  const { element, chart, status } = chartPanel();
  const rest = el("div");
  app.replaceChildren(playerHeader(player, data), element, rest);

  async function loadMatches(): Promise<void> {
    status.replaceChildren(el("span", { text: "Loading matches…" }));
    try {
      const chartReady = chart.load();
      chartReady.catch(() => undefined); // Handled below, once the matches are in.
      const history = await loadHistory(player.player_sk);
      // The lists do not wait for the chart code, which is the largest download. After "Try again"
      // they can be here already.
      if (!rest.hasChildNodes()) rest.replaceChildren(...details(players, player, history));
      await chartReady;
      chart.show([{ player, points: history.points }]);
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
  show: (app, data, bar) => {
    const entries = allPlayers(data);
    const players: Players = new Map(entries.map((p) => [p.player_sk, p]));
    const sk = playerInAddress();
    const player = sk ? players.get(sk) : undefined;
    app.classList.toggle("player-page", player !== undefined);
    if (player) showPlayer(app, data, players, player);
    else app.replaceChildren(...searchPage(entries, sk !== null, bar));
  },
});
