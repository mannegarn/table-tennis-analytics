// Head to head page: pick two players and compare their rating over time.
// The address keeps the choice (?player=<sk>&compare=<sk>), so it can be shared.
// Men and women are rated in separate pools, so both players are of one gender.

import "@/styles/index.css";
import { type ChartPanel, chartPanel } from "@/components/chart-panel";
import { preloadChart } from "@/components/lazy-chart";
import { errorText, showErrorIn } from "@/components/notice";
import { startPage } from "@/components/page";
import { createPlayerSearch, type PlayerSearch, SEARCH_HINT } from "@/components/search";
import { loadHistory, loadLeaderboard, loadSurprises } from "@/data/load";
import type { LeaderboardData, PlayerEntry, SurprisesData } from "@/data/types";
import { el } from "@/lib/dom";
import { h2hUrl } from "@/lib/links";
import { lessMotion } from "@/lib/motion";
import { allPlayers, GENDERS } from "@/stats/players";
import { type DominantEntry, indexDominant, indexSurprises, pairKey, type SurpriseEntry } from "@/stats/surprises";
import { opponentsPanel } from "./h2h-opponents";
import { headToHead } from "./h2h-record";
import { type SurprisePanel, surprisePanel } from "./h2h-surprises";
import { matchesPanel, versusPanel } from "./h2h-view";
import { playerCard } from "./player-card";
import "./h2h.css";

const MAX_PLAYERS = 2;

interface PageData {
  leaderboard: LeaderboardData;
  /** Or why it did not load. The rest of the page works without it. */
  surprises: SurprisesData | string;
}

interface Page {
  main: HTMLElement;
  players: Map<string, PlayerEntry>;
  selected: PlayerEntry[];
  search: PlayerSearch;
  cards: HTMLElement;
  /** Win chance and record of two players, or the most met opponents of one. */
  versus: HTMLElement;
  chart: ChartPanel;
  /** Every match between the two. */
  matches: HTMLElement;
  empty: HTMLElement;
  requestId: number;
  /** Listed pairs by pairKey(); empty if surprises.json did not load. */
  surprises: Map<string, SurpriseEntry>;
  dominant: Map<string, DominantEntry>;
  surpriseList: SurprisePanel | null;
}

/** IDs of the players in the address, the first one first. */
function playersInAddress(): string[] {
  const params = new URLSearchParams(location.search);
  return [params.get("player"), params.get("compare")].filter((sk) => sk !== null);
}

function updateUrl(selected: PlayerEntry[]): void {
  const [first, second] = selected;
  const url = first ? h2hUrl(first.player_sk, second?.player_sk) : location.pathname;
  history.replaceState(null, "", url);
}

/** Two different players, both of the first player's gender. */
function validSelection(selected: PlayerEntry[]): PlayerEntry[] {
  const gender = selected[0]?.gender;
  // An address can name the same player twice.
  return selected.filter((p, i) => p.gender === gender && selected.indexOf(p) === i).slice(0, MAX_PLAYERS);
}

function searchHint(selected: PlayerEntry[]): string {
  const [first, second] = selected;
  if (second) return `Swap ${second.name} for…`;
  if (first) return "Add an opponent";
  return SEARCH_HINT;
}

function removePlayer(page: Page, player: PlayerEntry): void {
  void setSelection(
    page,
    page.selected.filter((p) => p.player_sk !== player.player_sk),
  );
  // The button is gone now, so keep keyboard focus on the page: back to search.
  page.search.focus();
}

async function setSelection(page: Page, selected: PlayerEntry[]): Promise<void> {
  page.selected = validSelection(selected);
  updateUrl(page.selected);

  page.cards.replaceChildren(...page.selected.map((p, i) => playerCard(p, i + 1, () => removePlayer(page, p))));
  page.cards.classList.toggle("pair", page.selected.length === MAX_PLAYERS);
  page.search.setGender(page.selected[0]?.gender ?? null);
  page.search.setHint(searchHint(page.selected));
  // On a phone the intro makes room for the answer (h2h.css).
  page.main.classList.toggle("has-pair", page.selected.length === MAX_PLAYERS);
  const [a, b] = page.selected;
  page.surpriseList?.showPair(a?.player_sk ?? null, b?.player_sk ?? null, a?.gender ?? null);
  // The win chance needs only the two ratings. The record and the matches come below, with the histories.
  const key = a && b ? pairKey(a.player_sk, b.player_sk) : "";
  const versus = a && b ? versusPanel(a, b, page.surprises.get(key), page.dominant.get(key)) : null;
  const rivals = a && !b ? opponentsPanel(page.players, (player) => pickOpponent(page, player)) : null;
  page.versus.replaceChildren(...[versus?.element, rivals?.element].filter((part) => part !== undefined));
  page.matches.replaceChildren();

  // A newer selection may finish first; only the latest one draws.
  // Counted before the early return, so clearing also cancels older loads.
  const requestId = ++page.requestId;
  const { chart, element: chartBox, status } = page.chart;
  chart.clear();
  const hasPlayers = page.selected.length > 0;
  page.empty.hidden = hasPlayers;
  chartBox.hidden = !hasPlayers;
  if (!hasPlayers) {
    status.replaceChildren();
    return;
  }

  status.replaceChildren(el("span", { text: "Loading rating history…" }));
  chartBox.classList.add("is-loading");
  try {
    const chartReady = chart.load();
    chartReady.catch(() => undefined); // Handled below, once the matches are in.
    const files = await Promise.all(page.selected.map((p) => loadHistory(p.player_sk)));
    if (requestId !== page.requestId) return;
    // The record and the opponents do not wait for the chart code, which is the largest download.
    rivals?.show(files[0]?.points ?? []);
    if (a && b) {
      // A's file holds every match A played, so it has all matches against B.
      const record = headToHead(files[0]?.points ?? [], b.player_sk);
      versus?.showRecord(record);
      if (record.matches.length > 0) page.matches.replaceChildren(matchesPanel(a, b, record));
    }
    await chartReady;
    if (requestId !== page.requestId) return;
    chart.show(page.selected.map((player, i) => ({ player, points: files[i]?.points ?? [] })));
    status.replaceChildren();
  } catch (error) {
    if (requestId !== page.requestId) return;
    chart.clear();
    // Only without opponents in it: the chart can fail while the matches are here.
    if (!rivals?.element.querySelector("button")) rivals?.element.remove();
    showErrorIn(status, error, () => void setSelection(page, page.selected));
  } finally {
    if (requestId === page.requestId) chartBox.classList.remove("is-loading");
  }
}

/** With two players already there, the new one takes the place of the second. */
function addPlayer(page: Page, player: PlayerEntry): void {
  if (page.selected.some((p) => p.player_sk === player.player_sk)) return;
  void setSelection(page, [...page.selected.slice(0, MAX_PLAYERS - 1), player]);
}

/** A tap on one of the most met opponents. The win chance then takes the place of that row. */
function pickOpponent(page: Page, player: PlayerEntry): void {
  addPlayer(page, player);
  // The button is gone now, so the next Tab starts at the result.
  page.cards.focus({ preventScroll: true });
}

/** Shown while nobody is picked: a hint, and the two number ones to try. */
function emptyState(entries: PlayerEntry[], onPick: (player: PlayerEntry) => void): HTMLElement {
  const buttons = GENDERS.flatMap((gender) => {
    const list = entries.filter((p) => p.gender === gender);
    const top = list.find((p) => p.defaultRank === 1) ?? list[0];
    if (!top) return [];
    const button = el("button", { className: "btn", text: top.name, attrs: { type: "button" } });
    button.addEventListener("click", () => onPick(top));
    return [button];
  });
  return el("div", { className: "empty panel" }, [
    el("p", {
      text: "Pick two players to compare them, or tap one of the match-ups below.",
    }),
    el("div", { className: "quick" }, [el("span", { text: "Try the number ones:" }), ...buttons]),
  ]);
}

/** The surprise list, or a short note if surprises.json did not load. */
function surpriseSection(page: Page, surprises: SurprisesData | string): HTMLElement {
  if (typeof surprises === "string") {
    return el("p", { className: "note", text: surprises });
  }
  page.surprises = indexSurprises(surprises);
  page.dominant = indexDominant(surprises);
  page.surpriseList = surprisePanel(surprises, page.players, (a, b) => {
    void setSelection(page, [a, b]);
    // Back up to the cards, chart and record of the pair just picked.
    window.scrollTo({ top: 0, behavior: lessMotion().matches ? "auto" : "smooth" });
    // The keyboard too, so the next Tab starts at the result.
    page.cards.focus({ preventScroll: true });
  });
  return page.surpriseList.element;
}

async function load(): Promise<PageData> {
  // The largest download. Started now, it arrives together with the data.
  if (playersInAddress().length > 0) preloadChart();
  // Load leaderboard first so surprises.json and history/<sk>.json share
  // the same ?v=<exported_at_utc> cache key.
  const leaderboard = await loadLeaderboard();
  // Start on the histories now, not after surprises.json. setSelection() asks again and gets the same ones.
  const wanted = playersInAddress();
  for (const { player_sk } of [...leaderboard.men.players, ...leaderboard.women.players]) {
    if (wanted.includes(player_sk)) loadHistory(player_sk).catch(() => undefined);
  }
  return { leaderboard, surprises: await loadSurprises().catch(errorText) };
}

function show(app: HTMLElement, { leaderboard, surprises }: PageData): void {
  const entries = allPlayers(leaderboard);
  // The callbacks below run after `page` is set, when someone picks a player.
  const pick = (player: PlayerEntry): void => addPlayer(page, player);

  const page: Page = {
    main: app,
    players: new Map(entries.map((p) => [p.player_sk, p])),
    selected: [],
    search: createPlayerSearch(entries, pick),
    cards: el("div", { className: "cards", attrs: { tabindex: "-1" } }),
    versus: el("div", { className: "versus-slot" }),
    chart: chartPanel(),
    matches: el("div", { className: "matches-slot" }),
    empty: emptyState(entries, pick),
    requestId: 0,
    surprises: new Map(),
    dominant: new Map(),
    surpriseList: null,
  };

  app.replaceChildren(
    // The table-hero wrapper draws the header as a table (tt-theme.css part 3).
    el("section", { className: "table-hero" }, [
      el("h1", { text: "Head to head" }),
      el("p", {
        className: "lead",
        text:
          "Compare two players: their win chance, the matches between them and their ratings over time. " +
          "Men and women are rated separately, so pick two men or two women.",
      }),
      page.search.element,
    ]),
    page.cards,
    page.versus,
    page.empty,
    page.chart.element,
    page.matches,
    // Last on the page: under the chart and matches, or under the empty state.
    surpriseSection(page, surprises),
  );

  // Players from the address, e.g. a link from the ratings page.
  const fromUrl = playersInAddress()
    .map((sk) => page.players.get(sk))
    .filter((p) => p !== undefined);
  void setSelection(page, fromUrl);
}

startPage({ id: "h2h", loading: "Loading players…", load, show });
