// Head to head page. It shows one thing at a time: the lists of match-ups while nobody is picked
// (h2h-match-ups.ts), else the players in the address (?player=<sk>&compare=<sk>, h2h-comparison.ts).
// Men and women are rated in separate pools, so both players are of one gender.

import "@/styles/index.css";
import { preloadChart } from "@/components/lazy-chart";
import { errorText } from "@/components/notice";
import { startPage } from "@/components/page";
import { loadHistory, loadLeaderboard, loadSurprises } from "@/data/load";
import type { LeaderboardData, PlayerEntry, SurprisesData } from "@/data/types";
import { el } from "@/lib/dom";
import { h2hUrl } from "@/lib/links";
import { allPlayers } from "@/stats/players";
import { comparison } from "./h2h-comparison";
import { matchUpLists } from "./h2h-match-ups";
import { createPicker } from "./h2h-picker";
import "./h2h.css";

/** At the end of the address after a pick on the lists: the visitor goes on to the second box. */
const PICK_OPPONENT = "#opponent";

interface PageData {
  leaderboard: LeaderboardData;
  /** Or why it did not load. Comparing players works without it. */
  surprises: SurprisesData | string;
}

/** IDs of the players in the address, the first one first. */
function playersInAddress(): string[] {
  const params = new URLSearchParams(location.search);
  return [params.get("player"), params.get("compare")].filter((sk) => sk !== null);
}

async function load(): Promise<PageData> {
  // The largest download. Started now, it arrives together with the data.
  if (playersInAddress().length > 0) preloadChart();
  // Load leaderboard first so surprises.json and history/<sk>.json share
  // the same ?v=<exported_at_utc> cache key.
  const leaderboard = await loadLeaderboard();
  // Start on the histories now, not after surprises.json. The comparison asks again and gets the same ones.
  const wanted = playersInAddress();
  for (const { player_sk } of [...leaderboard.men.players, ...leaderboard.women.players]) {
    if (wanted.includes(player_sk)) loadHistory(player_sk).catch(() => undefined);
  }
  return { leaderboard, surprises: await loadSurprises().catch(errorText) };
}

/** Two different players at most, both of the first player's gender. */
function picked(players: Map<string, PlayerEntry>): PlayerEntry[] {
  // A set: an address can name the same player twice.
  const found = [...new Set(playersInAddress())].flatMap((sk) => players.get(sk) ?? []);
  return found.filter((player) => player.gender === found[0]?.gender);
}

function show(app: HTMLElement, { leaderboard, surprises }: PageData, bar: HTMLElement): void {
  const entries = allPlayers(leaderboard);
  const players = new Map(entries.map((p) => [p.player_sk, p]));
  const start = picked(players);
  if (start.length > 0) {
    const justPicked = location.hash === PICK_OPPONENT; // comparison() takes it out of the address.
    const { parts, focusOpponent } = comparison(
      entries,
      players,
      typeof surprises === "string" ? null : surprises,
      start,
    );
    app.replaceChildren(...parts);
    if (justPicked && start.length === 1) focusOpponent();
    return;
  }
  const unknown = playersInAddress().length > 0 ? "That player is not in the ratings. " : "";
  const help = el("p", { className: "lead", text: `${unknown}Pick two players, or open a match-up.` });
  // A new page, so Back returns to the lists.
  const picker = createPicker({
    players: entries,
    beside: help,
    onPick: (_, player) => location.assign(h2hUrl(player.player_sk) + PICK_OPPONENT),
  });
  app.replaceChildren(
    picker.element,
    typeof surprises === "string"
      ? el("p", { className: "note", text: surprises })
      : matchUpLists(bar, surprises, players),
  );
}

startPage({ lists: playersInAddress().length === 0, loading: "Loading players…", load, show });
