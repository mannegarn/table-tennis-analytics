// Player page (player.html?player=<sk>): photo and numbers, and four tabs under them with the rating
// chart, the matches, the opponents and more numbers. All sums: player-record.ts.
//
// Opened from a player's name, the pop-up and the search. Without a player in the address
// (once a page with the top 10) it forwards to the ratings.

import "@/styles/index.css";
import { MIN_FOR_CHART, preloadChart } from "@/components/lazy-chart";
import { showErrorIn } from "@/components/notice";
import { startPage } from "@/components/page";
import { type Panel, pageTabs } from "@/components/page-tabs";
import { createPlayerSearch } from "@/components/search";
import { loadHistory, loadLeaderboard } from "@/data/load";
import type { HistoryFile, LeaderboardData, PlayerEntry, Players } from "@/data/types";
import { el } from "@/lib/dom";
import { playerUrl } from "@/lib/links";
import { lessMotion } from "@/lib/motion";
import { opponents } from "@/stats/opponents";
import { allPlayers } from "@/stats/players";
import { clutchPanel } from "./clutch";
import { consistencyPanel } from "./consistency";
import { playerHeader } from "./header";
import { lastMatches } from "./last-matches";
import { ANY_MATCH, filterToQuery, type MatchFilter } from "./match-filter";
import { allMatches, type MatchList } from "./match-table";
import type { OpenMatches } from "./matches-link";
import { matchups, opponentLists } from "./opponents";
import { MIN_FOR_TABS, type PlayerTab, TABS, tabFromQuery, tabToQuery } from "./player-tabs";
import { ranksPanel } from "./ranks";
import { ratingChart } from "./rating-chart";
import { servePanel } from "./serve";
import { kindRates, singlesRates, tableRates, teamRates } from "./win-rates";
import "./player.css";

const playerInAddress = (): string | null => new URLSearchParams(location.search).get("player");

/** What is on each tab, from top to bottom. A new panel is one line here. */
function panelsOf(
  players: Players,
  player: PlayerEntry,
  file: HistoryFile,
  matches: MatchList,
  openMatches: OpenMatches,
): Record<PlayerTab, Panel[]> {
  const { points, clutch, serves, standings, consistency } = file;
  const list = opponents(points);
  return {
    overview: [
      ratingChart(player, points),
      ranksPanel(player, standings, consistency),
      singlesRates(file, openMatches),
      lastMatches(players, player, points, () => openMatches({})),
    ],
    matches: [matches.draw],
    opponents: [
      matchups(players, player, points, list),
      kindRates(points, openMatches),
      opponentLists(players, player, list),
    ],
    stats: [
      clutchPanel(player.player_sk, clutch, openMatches),
      consistencyPanel(player, consistency),
      servePanel(serves, player.gender),
      teamRates(points),
      tableRates(points, openMatches),
    ],
  };
}

/** Only a few matches: everything on one page. With so few that there is no chart, the matches come first. */
function onePage({ overview, matches, opponents, stats }: Record<PlayerTab, Panel[]>, count: number): HTMLElement[] {
  const rest = [...overview, ...stats, ...opponents];
  const panels = count < MIN_FOR_CHART ? [...matches, ...rest] : [...rest, ...matches];
  return panels.flatMap((panel) => (panel ? [panel()] : []));
}

function saveTab(tab: PlayerTab, matches: MatchList | null): void {
  const url = new URL(location.href);
  if (tab === "matches") matches?.toQuery(url.searchParams);
  tabToQuery(url.searchParams, tab);
  history.replaceState(null, "", url);
}

function showPlayer(app: HTMLElement, data: LeaderboardData, players: Players, player: PlayerEntry): void {
  document.title = `${player.name} · PingPongStats`;
  let matches: MatchList | null = null;
  // A tap on a tab makes no step in the history: Back leaves the player, however many tabs were seen.
  const tabs =
    player.matches < MIN_FOR_TABS
      ? null
      : pageTabs("About this player", TABS, tabFromQuery(location.search), (tab) => saveTab(tab, matches));
  const body = tabs?.body ?? el("div");
  const status = el("div", { className: "status", attrs: { "aria-live": "polite" } });
  body.prepend(status);
  app.replaceChildren(playerHeader(player, data), tabs?.element ?? body);

  /** A link to the matches is a step in the history: Back returns to it, at the same spot. */
  function openMatches(filter: Partial<MatchFilter>): void {
    const url = new URL(location.href);
    filterToQuery(url.searchParams, { ...ANY_MATCH, ...filter });
    if (tabs) tabToQuery(url.searchParams, "matches");
    history.replaceState({ y: window.scrollY }, "");
    if (url.href !== location.href) history.pushState(null, "", url);
    matches?.readAddress();
    tabs?.open("matches");
    if (!tabs) matches?.element.scrollIntoView({ behavior: lessMotion().matches ? "instant" : "smooth" });
    matches?.focus();
  }

  async function load(): Promise<void> {
    status.replaceChildren(el("span", { text: "Loading matches…" }));
    try {
      const file = await loadHistory(player.player_sk);
      matches = allMatches(players, player, file.points);
      const panels = panelsOf(players, player, file, matches, openMatches);
      status.remove();
      if (tabs) {
        tabs.fill(panels);
        saveTab(tabs.shown(), matches); // An old link, or a tab this player does not have.
      } else {
        body.append(...onePage(panels, player.matches));
      }
    } catch (error) {
      showErrorIn(status, error, () => void load());
    }
  }
  void load();

  // Back or Forward to another entry of this page.
  window.addEventListener("popstate", ({ state }) => {
    const tab = tabFromQuery(location.search);
    if (!tabs || tab === "matches") matches?.readAddress();
    tabs?.open(tab);
    const from = state as { y: number } | null;
    if (from) window.scrollTo({ top: from.y, behavior: "instant" });
  });
}

/** The address has a player who is not listed. */
function notListed(entries: PlayerEntry[]): HTMLElement {
  return el("section", { className: "page-head" }, [
    el("h1", { text: "Player not found" }),
    el("p", { className: "lead", text: "That player is not on the list." }),
    createPlayerSearch(entries, (player) => location.assign(playerUrl(player.player_sk))).element,
  ]);
}

if (playerInAddress()) {
  startPage({
    loading: "Loading player…",
    load: (): Promise<LeaderboardData> => {
      // The largest download. Started now, it arrives together with the data.
      if (tabFromQuery(location.search) === "overview") preloadChart();
      return loadLeaderboard();
    },
    show: (app, data) => {
      const entries = allPlayers(data);
      const players: Players = new Map(entries.map((p) => [p.player_sk, p]));
      const player = players.get(playerInAddress() ?? "");
      app.classList.toggle("player-page", player !== undefined);
      if (player) showPlayer(app, data, players, player);
      else app.replaceChildren(notListed(entries));
    },
  });
} else {
  location.replace(import.meta.env.BASE_URL);
}
