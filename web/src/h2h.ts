// Head to head page: pick two players and compare their rating over time.
// The address keeps the choice (?player=<sk>&compare=<sk>), so it can be shared.
// Men and women are rated in separate pools, so both players are of one gender.

import "./styles/base.css";
import "./styles/h2h.css";
import "./styles/tt-theme.css";

import type { RatingChart } from "./chart";
import { allPlayers, h2hUrl, loadHistory, loadLeaderboard, loadSurprises, playerUrl } from "./data";
import { el } from "./dom";
import { headToHead } from "./h2h-record";
import { surprisePanel, type SurprisePanel } from "./h2h-surprises";
import { matchesPanel, versusPanel } from "./h2h-view";
import {
  avatar,
  detailsLink,
  flag,
  formatDate,
  formatRating,
  keepPlaceholdersInTheme,
  styleBadge,
} from "./player-ui";
import { createPlayerSearch, type PlayerSearch } from "./search";
import { errorNotice, loadingMessage, mountShell } from "./shell";
import {
  indexDominant,
  indexSurprises,
  pairKey,
  type DominantEntry,
  type SurpriseEntry,
} from "./surprises";
import { onThemeChange } from "./theme";
import type { LeaderboardData, PlayerEntry, SurprisesData } from "./types";

const MAX_PLAYERS = 2;
const SEARCH_HINT = "Search a player, e.g. Calderano, Sun Yingsha, JPN";

interface Page {
  players: Map<string, PlayerEntry>;
  selected: PlayerEntry[];
  search: PlayerSearch;
  cards: HTMLElement;
  /** Win chance and record. Filled when two players are picked. */
  versus: HTMLElement;
  chartBox: HTMLElement;
  chartCanvas: HTMLElement;
  /** Every match between the two. */
  matches: HTMLElement;
  empty: HTMLElement;
  status: HTMLElement;
  chart: RatingChart | null;
  requestId: number;
  /** Listed pairs by pairKey(); empty if surprises.json did not load. */
  surprises: Map<string, SurpriseEntry>;
  dominant: Map<string, DominantEntry>;
  surpriseList: SurprisePanel | null;
}

function playerCard(page: Page, player: PlayerEntry, index: number): HTMLElement {
  const remove = el("button", {
    className: "card-remove",
    text: "×",
    attrs: { type: "button", "aria-label": `Remove ${player.name}` },
  });
  remove.addEventListener("click", () => {
    void setSelection(page, page.selected.filter((p) => p.player_sk !== player.player_sk));
    // The button is gone now, so keep keyboard focus on the page: back to search.
    page.search.focus();
  });

  const peak = `Peak ${formatRating(player.peak_rating)} (${formatDate(player.peak_date)})`;
  return el("article", { className: `card series-${index + 1}` }, [
    avatar(player, player.gender, 56),
    el("div", { className: "card-body" }, [
      el("div", { className: "card-name" }, [document.createTextNode(player.name), styleBadge(player)]),
      el("div", { className: "card-meta" }, [
        flag(player),
        el("span", {
          text: `${player.country} · ${player.gender === "men" ? "Men" : "Women"}${player.defaultRank != null ? ` #${player.defaultRank}` : ""}`,
        }),
      ]),
      el("div", { className: "card-stats" }, [
        el("span", { className: "num card-rating", text: formatRating(player.rating) }),
        el("span", { text: `±${Math.round(player.rd)}` }),
        el("span", { text: peak }),
        el("span", {
          text: `${player.wins}–${player.losses} (${player.matches} ${player.matches === 1 ? "match" : "matches"})`,
        }),
      ]),
    ]),
    detailsLink(player.name, playerUrl(player.player_sk)),
    remove,
  ]);
}

function updateUrl(selected: PlayerEntry[]): void {
  const [first, second] = selected;
  const url = first ? h2hUrl(first.player_sk, second?.player_sk) : location.pathname;
  history.replaceState(null, "", url);
}

/** Keeps at most two players, both of the first player's gender. */
function validSelection(selected: PlayerEntry[]): PlayerEntry[] {
  const gender = selected[0]?.gender;
  return selected.filter((p) => p.gender === gender).slice(0, MAX_PLAYERS);
}

function searchHint(selected: PlayerEntry[]): string {
  const [first] = selected;
  if (selected.length >= MAX_PLAYERS) return "Remove a player to pick another";
  if (first) return `Add a second player from the ${first.gender === "men" ? "men's" : "women's"} list`;
  return SEARCH_HINT;
}

async function setSelection(page: Page, selected: PlayerEntry[]): Promise<void> {
  page.selected = validSelection(selected);
  updateUrl(page.selected);

  page.cards.replaceChildren(...page.selected.map((p, i) => playerCard(page, p, i)));
  page.cards.classList.toggle("pair", page.selected.length === MAX_PLAYERS);
  page.search.setGender(page.selected[0]?.gender ?? null);
  page.search.setDisabled(page.selected.length >= MAX_PLAYERS, searchHint(page.selected));
  // Filled again below, once both histories are in.
  page.versus.replaceChildren();
  page.matches.replaceChildren();
  const [first, second] = page.selected;
  page.surpriseList?.showPair(
    first?.player_sk ?? null,
    second?.player_sk ?? null,
    first?.gender ?? null,
  );

  // A newer selection may finish first; only the latest one draws.
  // Counted before the early return, so clearing also cancels older loads.
  const requestId = ++page.requestId;
  page.chart?.clear();
  const hasPlayers = page.selected.length > 0;
  page.empty.hidden = hasPlayers;
  page.chartBox.hidden = !hasPlayers;
  if (!hasPlayers) {
    page.status.replaceChildren();
    return;
  }

  page.status.replaceChildren(el("span", { text: "Loading rating history…" }));
  page.chartBox.classList.add("is-loading");
  try {
    // Lazy-load ECharts only once a player is picked so the landing page stays fast.
    const [chartModule, files] = await Promise.all([
      import("./chart"),
      Promise.all(page.selected.map((p) => loadHistory(p.player_sk))),
    ]);
    if (requestId !== page.requestId) return;
    if (!page.chart) {
      page.chart = new chartModule.RatingChart(page.chartCanvas);
      onThemeChange(() => page.chart?.refreshTheme());
    }
    page.chart.show(page.selected.map((player, i) => ({ player, points: files[i]?.points ?? [] })));
    page.status.replaceChildren();

    const [a, b] = page.selected;
    if (a && b) {
      // A's file holds every match A played, so it has all matches against B.
      const record = headToHead(files[0]?.points ?? [], b.player_sk);
      const key = pairKey(a.player_sk, b.player_sk);
      const surprise = page.surprises.get(key);
      const dominant = page.dominant.get(key);
      page.versus.replaceChildren(versusPanel(a, b, record, surprise, dominant));
      if (record.matches.length > 0) page.matches.replaceChildren(matchesPanel(a, b, record));
    }
  } catch (error) {
    if (requestId !== page.requestId) return;
    page.chart?.clear();
    const message = error instanceof Error ? error.message : String(error);
    const retry = el("button", { className: "btn", text: "Try again", attrs: { type: "button" } });
    retry.addEventListener("click", () => void setSelection(page, page.selected));
    page.status.replaceChildren(el("span", { text: message }), retry);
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
  const topFor = (gender: "men" | "women"): PlayerEntry | undefined => {
    const list = data[gender].players
      .map((p) => players.get(p.player_sk))
      .filter((p): p is PlayerEntry => p !== undefined);
    return list.find((p) => p.defaultRank === 1) ?? list[0];
  };
  const tops = [topFor("men"), topFor("women")].filter((p): p is PlayerEntry => p !== undefined);
  const buttons = tops.map((player) => {
    const button = el("button", { className: "btn", text: player.name, attrs: { type: "button" } });
    button.addEventListener("click", () => onPick(player));
    return button;
  });
  return el("div", { className: "empty panel" }, [
    el("p", {
      text: "Pick two players to compare them, or tap one of the match-ups below.",
    }),
    el("div", { className: "quick" }, [el("span", { text: "Try the number ones:" }), ...buttons]),
  ]);
}

/** The surprise list, or a short note if surprises.json did not load. */
function surpriseSection(
  page: Page,
  surprises: SurprisesData | Error,
): HTMLElement {
  if (surprises instanceof Error) {
    return el("p", { className: "note", text: surprises.message });
  }
  page.surprises = indexSurprises(surprises);
  page.dominant = indexDominant(surprises);
  page.surpriseList = surprisePanel(surprises, page.players, (a, b) => {
    void setSelection(page, [a, b]);
    // Back up to the cards, chart and record of the pair just picked.
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    window.scrollTo({ top: 0, behavior: calm ? "auto" : "smooth" });
  });
  return page.surpriseList.element;
}

function renderPage(
  app: HTMLElement,
  data: LeaderboardData,
  surprises: SurprisesData | Error,
): void {
  const entries = allPlayers(data);
  const players = new Map(entries.map((p) => [p.player_sk, p]));
  // The callbacks below run after `page` is set, when someone picks a player.
  const pick = (player: PlayerEntry): void => addPlayer(page, player);

  const search = createPlayerSearch(entries, pick);
  const cards = el("div", { className: "cards" });
  const versus = el("div", { className: "versus-slot" });
  const matches = el("div", { className: "matches-slot" });
  const empty = quickPicks(players, data, pick);
  const chartCanvas = el("div", { className: "chart" });
  const status = el("div", { className: "status", attrs: { "aria-live": "polite" } });
  const hint = el("p", {
    className: "chart-hint",
    text: "To zoom, drag the slider under the chart or hold Ctrl and scroll.",
  });
  const chartBox = el("div", { className: "chart-panel panel" }, [chartCanvas, status, hint]);

  app.replaceChildren(
    // The table-hero wrapper draws the header as a table (tt-theme.css part 3).
    el("section", { className: "table-hero" }, [
      el("h1", { text: "Head to head" }),
      el("p", {
        className: "lead",
        text:
          "Two players' Glicko-2 rating after every match, with the shaded ±RD band showing how sure the rating is. " +
          "Men and women are rated in separate pools, so pick two men or two women.",
      }),
      search.element,
    ]),
    cards,
    versus,
    empty,
    chartBox,
    matches,
  );

  const page: Page = {
    players,
    selected: [],
    search,
    cards,
    versus,
    chartBox,
    chartCanvas,
    matches,
    empty,
    status,
    chart: null,
    requestId: 0,
    surprises: new Map(),
    dominant: new Map(),
    surpriseList: null,
  };
  // Last on the page: under the chart and matches, or under the empty state.
  app.append(surpriseSection(page, surprises));
  keepPlaceholdersInTheme(app);

  // Players from the address, e.g. a link from the ratings page.
  const params = new URLSearchParams(location.search);
  const fromUrl = [params.get("player"), params.get("compare")]
    .map((sk) => (sk ? page.players.get(sk) : undefined))
    .filter((p): p is PlayerEntry => p !== undefined);
  void setSelection(page, fromUrl);
}

function start(): void {
  mountShell("h2h");
  const app = document.querySelector<HTMLElement>("#app");
  if (!app) return;

  async function load(): Promise<void> {
    if (!app) return;
    app.replaceChildren(loadingMessage("Loading players…"));
    // The largest download. Started now, it arrives together with the data.
    if (new URLSearchParams(location.search).has("player")) import("./chart").catch(() => undefined);
    try {
      // Load leaderboard first so surprises.json and history/<sk>.json share
      // the same ?v=<exported_at_utc> cache key.
      const leaderboard = await loadLeaderboard();
      const surprises = await loadSurprises().catch((error: unknown) =>
        error instanceof Error ? error : new Error(String(error)),
      );
      renderPage(app, leaderboard, surprises);
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      app.replaceChildren(errorNotice(message, () => void load()));
    }
  }

  void load();
}

start();
