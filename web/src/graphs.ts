// Graph page: search for players and see their rating over time.
// The address keeps the choice (?player=<sk>&compare=<sk>), so it can be shared.

import "./styles/base.css";
import "./styles/graphs.css";
import "./styles/tt-theme.css";

import { RatingChart } from "./chart";
import { allPlayers, graphUrl, loadHistory, loadLeaderboard } from "./data";
import { el } from "./dom";
import {
  avatar,
  flag,
  formatDate,
  formatRating,
  keepPlaceholdersInTheme,
  styleBadge,
} from "./player-ui";
import { createPlayerSearch, type PlayerSearch } from "./search";
import { loadingMessage, mountShell } from "./shell";
import { onThemeChange } from "./theme";
import type { LeaderboardData, PlayerEntry } from "./types";

const MAX_PLAYERS = 2;

interface Page {
  players: Map<string, PlayerEntry>;
  selected: PlayerEntry[];
  search: PlayerSearch;
  cards: HTMLElement;
  chartBox: HTMLElement;
  empty: HTMLElement;
  status: HTMLElement;
  chart: RatingChart;
  requestId: number;
}

function playerCard(page: Page, player: PlayerEntry, index: number): HTMLElement {
  const remove = el("button", {
    className: "card-remove",
    text: "×",
    attrs: { type: "button", "aria-label": `Remove ${player.name}` },
  });
  remove.addEventListener("click", () => {
    setSelection(page, page.selected.filter((p) => p.player_sk !== player.player_sk));
  });

  const peak = `Peak ${formatRating(player.peak_rating)} (${formatDate(player.peak_date)})`;
  return el("article", { className: `card series-${index + 1}` }, [
    avatar(player, player.gender, 56),
    el("div", { className: "card-body" }, [
      el("div", { className: "card-name" }, [document.createTextNode(player.name), styleBadge(player)]),
      el("div", { className: "card-meta" }, [
        flag(player),
        el("span", {
          text: `${player.country} · ${player.gender === "men" ? "Men" : "Women"} #${player.rank}`,
        }),
      ]),
      el("div", { className: "card-stats" }, [
        el("span", { className: "num card-rating", text: formatRating(player.rating) }),
        el("span", { text: `±${Math.round(player.rd)}` }),
        el("span", { text: peak }),
        el("span", { text: `${player.wins}–${player.losses} (${player.matches} matches)` }),
      ]),
    ]),
    remove,
  ]);
}

function updateUrl(selected: PlayerEntry[]): void {
  const [first, second] = selected;
  const url = first ? graphUrl(first.player_sk, second?.player_sk) : location.pathname;
  history.replaceState(null, "", url);
}

async function setSelection(page: Page, selected: PlayerEntry[]): Promise<void> {
  page.selected = selected.slice(0, MAX_PLAYERS);
  updateUrl(page.selected);

  page.cards.replaceChildren(...page.selected.map((p, i) => playerCard(page, p, i)));
  const full = page.selected.length >= MAX_PLAYERS;
  page.search.setDisabled(
    full,
    full
      ? "Remove a player to pick another"
      : page.selected.length === 1
        ? "Add a second player to compare"
        : "Search a player, e.g. Calderano, Sun Yingsha, JPN",
  );

  const hasPlayers = page.selected.length > 0;
  page.empty.hidden = hasPlayers;
  page.chartBox.hidden = !hasPlayers;
  if (!hasPlayers) return;

  // A newer selection may finish first; only the latest one draws.
  const requestId = ++page.requestId;
  page.status.textContent = "Loading rating history…";
  page.chartBox.classList.add("is-loading");
  try {
    const files = await Promise.all(page.selected.map((p) => loadHistory(p.player_sk)));
    if (requestId !== page.requestId) return;
    page.chart.show(page.selected.map((player, i) => ({ player, points: files[i]?.points ?? [] })));
    page.status.textContent = "";
  } catch (error) {
    if (requestId !== page.requestId) return;
    page.status.textContent = error instanceof Error ? error.message : String(error);
  } finally {
    if (requestId === page.requestId) page.chartBox.classList.remove("is-loading");
  }
}

function addPlayer(page: Page, player: PlayerEntry): void {
  if (page.selected.some((p) => p.player_sk === player.player_sk)) return;
  void setSelection(page, [...page.selected, player]);
}

function quickPicks(
  players: Map<string, PlayerEntry>,
  data: LeaderboardData,
  onPick: (player: PlayerEntry) => void,
): HTMLElement {
  const tops = [data.men.players[0], data.women.players[0]]
    .map((p) => (p ? players.get(p.player_sk) : undefined))
    .filter((p): p is PlayerEntry => p !== undefined);
  const buttons = tops.map((player) => {
    const button = el("button", { className: "btn", text: player.name, attrs: { type: "button" } });
    button.addEventListener("click", () => onPick(player));
    return button;
  });
  return el("div", { className: "empty panel" }, [
    el("p", { text: "Pick a player to see their rating after every match." }),
    el("div", { className: "quick" }, [el("span", { text: "Try the number ones:" }), ...buttons]),
  ]);
}

function renderPage(app: HTMLElement, data: LeaderboardData): void {
  const entries = allPlayers(data);
  const players = new Map(entries.map((p) => [p.player_sk, p]));
  // The callbacks below run after `page` is set, when someone picks a player.
  const pick = (player: PlayerEntry): void => addPlayer(page, player);

  const search = createPlayerSearch(entries, pick);
  const cards = el("div", { className: "cards" });
  const empty = quickPicks(players, data, pick);
  const chartCanvas = el("div", { className: "chart" });
  const status = el("p", { className: "status", attrs: { "aria-live": "polite" } });
  const hint = el("p", {
    className: "chart-hint",
    text: "To zoom, drag the slider under the chart or hold Ctrl and scroll.",
  });
  const chartBox = el("div", { className: "chart-panel panel" }, [chartCanvas, status, hint]);

  app.replaceChildren(
    // The table-hero wrapper draws the header as a table (tt-theme.css part 3).
    el("section", { className: "table-hero" }, [
      el("h1", { text: "Rating history" }),
      el("p", {
        className: "lead",
        text:
          "Glicko-2 rating after every match, with the shaded ±RD band showing how sure the rating is. " +
          "Men and women are rated in separate pools.",
      }),
      search.element,
    ]),
    cards,
    empty,
    chartBox,
  );

  // Create the chart once its box is in the page, so it can measure its size.
  const page: Page = {
    players,
    selected: [],
    search,
    cards,
    chartBox,
    empty,
    status,
    chart: new RatingChart(chartCanvas),
    requestId: 0,
  };
  keepPlaceholdersInTheme(app);
  onThemeChange(() => page.chart.refreshTheme());

  // Players from the address, e.g. a link from the ratings page.
  const params = new URLSearchParams(location.search);
  const fromUrl = [params.get("player"), params.get("compare")]
    .map((sk) => (sk ? page.players.get(sk) : undefined))
    .filter((p): p is PlayerEntry => p !== undefined);
  void setSelection(page, fromUrl);
}

async function start(): Promise<void> {
  mountShell("graphs");
  const app = document.querySelector<HTMLElement>("#app");
  if (!app) return;
  app.replaceChildren(loadingMessage("Loading players…"));
  try {
    renderPage(app, await loadLeaderboard());
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    app.replaceChildren(el("p", { className: "note", text: message }));
  }
}

void start();
