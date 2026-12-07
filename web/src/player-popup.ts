// Player pop-up: tap a row on the ratings page to see that player's stats,
// rating history chart and latest matches in a glass window.
//
// The window grows out of the tapped player's photo and shrinks back into it
// (src/morph.ts). The chart code (ECharts, over 500 kB) loads only the first
// time a pop-up opens, so the ratings page itself stays small and fast.
//
// Opening adds a history entry, so the phone's Back button closes the
// pop-up instead of leaving the page.

import type { RatingChart } from "./chart";
import { h2hUrl, loadHistory } from "./data";
import { el } from "./dom";
import { morphDialog } from "./morph";
import {
  avatar,
  flag,
  formatDate,
  formatRating,
  keepPlaceholdersInTheme,
  styleBadge,
  titleCase,
} from "./player-ui";
import { onThemeChange } from "./theme";
import type { HistoryPoint, PlayerEntry } from "./types";

const RECENT_MATCHES = 5;
const HISTORY_STATE = "pps-player-popup";

const winPctFormat = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 1 });

export interface PopupPlayer {
  player: PlayerEntry;
  /** Rank on the board the player was opened from. */
  ratingRank: number;
  /** What that rank counts, e.g. "among active players". */
  rankPool: string;
}

export interface PlayerPopup {
  /** Open for a player, growing out of origin (their photo on the row). */
  open: (entry: PopupPlayer, origin: Element | null) => void;
}

/** One stat tile. valueClass colours the big number, e.g. "up". */
function stat(label: string, value: string, note: string, valueClass = ""): HTMLElement {
  return el("div", { className: "pop-stat" }, [
    el("span", { className: "pop-stat-label", text: label }),
    el("span", { className: `pop-stat-value num ${valueClass}`.trim(), text: value }),
    el("span", { className: "pop-stat-note", text: note }),
  ]);
}

function formText(trend: number): { text: string; className: string } {
  const rounded = Math.round(trend * 10) / 10;
  if (rounded === 0) return { text: "±0", className: "" };
  return rounded > 0
    ? { text: `▲ ${formatRating(rounded)}`, className: "up" }
    : { text: `▼ ${formatRating(-rounded)}`, className: "down" };
}

/** "Right-handed · Shakehand · Attacker", leaving out what is unknown. */
function traits(player: PlayerEntry): string {
  const hand = player.hand === "Right" || player.hand === "Left" ? `${player.hand}-handed` : null;
  return [hand, player.grip, player.style]
    .filter((t): t is string => t !== null && t !== "" && t !== "Unknown")
    .join(" · ");
}

function stats(player: PlayerEntry, entry: PopupPlayer, trendDays: number): HTMLElement {
  const form = formText(player.trend);
  const board = player.gender === "men" ? "Men" : "Women";
  return el("div", { className: "pop-stats" }, [
    stat("Rating", formatRating(player.rating), `±${Math.round(player.rd)}`),
    stat("Rank", `#${entry.ratingRank}`, `${board}, ${entry.rankPool}`),
    stat("Peak", formatRating(player.peak_rating), formatDate(player.peak_date)),
    stat("Win %", `${winPctFormat.format(player.win_pct)}%`, `${player.wins} W / ${player.losses} L`),
    stat("Matches", player.matches.toLocaleString("en-GB"), `Latest ${formatDate(player.last_match_date)}`),
    stat("Form", form.text, `Last ${trendDays} days`, form.className),
  ]);
}

/** One line per match, newest first. */
function recentMatches(points: HistoryPoint[]): HTMLElement[] {
  return points
    .slice(-RECENT_MATCHES)
    .reverse()
    .map((p) => {
      const up = p.delta >= 0;
      const opponent = p.opponent_org ? `${p.opponent} (${p.opponent_org})` : p.opponent;
      return el("li", { className: "pop-match" }, [
        el("span", { className: `pop-result result-${p.result}`, text: p.result }),
        el("div", { className: "pop-match-main" }, [
          el("span", { className: "pop-match-who", text: `${p.score ? `${p.score} ` : ""}vs ${opponent}` }),
          el("span", {
            className: "pop-match-event",
            text: `${formatDate(p.date)} · ${p.event}${p.round ? ` (${p.round})` : ""}`,
          }),
        ]),
        el("span", {
          className: `pop-delta num ${up ? "up" : "down"}`,
          text: `${up ? "+" : "−"}${formatRating(Math.abs(p.delta))}`,
        }),
      ]);
    });
}

export function createPlayerPopup(trendDays: number): PlayerPopup {
  const closeButton = el("button", {
    className: "sheet-close pop-close",
    text: "×",
    attrs: { type: "button", "aria-label": "Close" },
  });
  const head = el("header", { className: "pop-head" });
  const statsBox = el("div");
  const chartCanvas = el("div", { className: "pop-chart" });
  const status = el("div", { className: "pop-status", attrs: { "aria-live": "polite" } });
  const matchList = el("ol", { className: "pop-matches" });
  const matchesBox = el("section", { className: "pop-section" }, [el("h3", { text: "Latest matches" }), matchList]);
  const compareLink = el("a", { className: "pop-link", text: "Head to head with another player →" });
  const scroller = el("div", { className: "pop-scroll" }, [
    head,
    statsBox,
    el("section", { className: "pop-section" }, [
      el("h3", { text: "Rating after every match" }),
      el("div", { className: "pop-chart-box" }, [chartCanvas, status]),
      el("p", { className: "chart-hint", text: "To zoom, drag the slider under the chart." }),
    ]),
    matchesBox,
    el("footer", { className: "pop-foot" }, [compareLink]),
  ]);
  const inner = el("div", { className: "pop-inner" }, [closeButton, scroller]);
  const dialog = el("dialog", { className: "player-pop", attrs: { "aria-labelledby": "pop-name" } }, [inner]);
  document.body.append(dialog);
  keepPlaceholdersInTheme(dialog);
  const morph = morphDialog(dialog, inner);

  let chart: RatingChart | null = null;
  let requestId = 0;

  async function showHistory(player: PlayerEntry): Promise<void> {
    const id = ++requestId;
    status.replaceChildren(el("span", { text: "Loading rating history…" }));
    chartCanvas.classList.add("is-loading");
    try {
      // The history downloads while the window grows. The chart code is only
      // loaded and drawn once the window has landed: running ECharts during
      // the pop-out made it stutter. After the first open it is cached.
      const historyRequest = loadHistory(player.player_sk);
      // Closed before it landed: skip the chart, so it cannot make the
      // closing animation stutter. The next open starts a fresh request.
      if (!(await morph.settled()) || id !== requestId) return;
      const [chartModule, history] = await Promise.all([import("./chart"), historyRequest]);
      if (id !== requestId) return; // A newer player was opened meanwhile.
      if (!chart) {
        chart = new chartModule.RatingChart(chartCanvas);
        onThemeChange(() => chart?.refreshTheme());
      }
      chart.show([{ player, points: history.points }]);
      matchList.replaceChildren(...recentMatches(history.points));
      matchesBox.hidden = history.points.length === 0;
      status.replaceChildren();
    } catch (error) {
      if (id !== requestId) return;
      chart?.clear();
      const message = error instanceof Error ? error.message : String(error);
      const retry = el("button", { className: "btn", text: "Try again", attrs: { type: "button" } });
      retry.addEventListener("click", () => void showHistory(player));
      status.replaceChildren(el("span", { text: message }), retry);
    } finally {
      if (id === requestId) chartCanvas.classList.remove("is-loading");
    }
  }

  function fill(entry: PopupPlayer): void {
    const { player } = entry;
    const country = titleCase(player.country);
    const where = [player.org && player.org !== player.country ? `${country} · ${player.org}` : country];
    if (player.age !== null) where.push(`Age ${player.age}`);
    const traitText = traits(player);
    head.replaceChildren(
      avatar(player, player.gender, 88),
      el("div", { className: "pop-who" }, [
        el("h2", { className: "pop-name", attrs: { id: "pop-name" } }, [
          document.createTextNode(player.name),
          styleBadge(player),
        ]),
        el("div", { className: "pop-meta" }, [flag(player), el("span", { text: where.join(" · ") })]),
        traitText ? el("div", { className: "pop-traits", text: traitText }) : null,
      ]),
    );
    statsBox.replaceChildren(stats(player, entry, trendDays));
    compareLink.href = h2hUrl(player.player_sk);
    // Loading state for the chart and matches (showHistory fills them).
    // Clear any previous player's chart immediately so it cannot linger behind
    // the loading indicator or a failed history fetch.
    chart?.clear();
    status.replaceChildren(el("span", { text: "Loading rating history…" }));
    chartCanvas.classList.add("is-loading");
    matchesBox.hidden = true;
    scroller.scrollTop = 0;
  }

  // ---------- Opening and closing ----------
  //
  // Open: push a history entry. Close by ×, Esc or a click outside: go back
  // past that entry. Close by the Back button: the entry is already gone.

  const onPopupEntry = (): boolean => (history.state as { popup?: string } | null)?.popup === HISTORY_STATE;
  // Set while our own history.back() is on its way; open() waits for it.
  let goingBack: Promise<void> | null = null;

  const close = (): void => morph.close();
  closeButton.addEventListener("click", close);
  // A click on the dimmed page around the window lands on the dialog itself.
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) close();
  });
  dialog.addEventListener("close", () => {
    if (!onPopupEntry()) return; // Back button: nothing to undo.
    goingBack = new Promise((resolve) => {
      window.addEventListener("popstate", () => resolve(), { once: true });
    });
    history.back();
  });
  window.addEventListener("popstate", () => {
    if (goingBack) {
      goingBack = null; // Our own step back after closing.
      return;
    }
    if (dialog.open) close();
    // Forward button onto an old pop-up entry: skip past it.
    else if (onPopupEntry()) history.back();
  });
  // Reload or return while on a pop-up entry: the pop-up is gone, so drop it.
  if (onPopupEntry()) history.back();

  return {
    open: (entry, origin) => {
      fill(entry);
      const alreadyOpen = dialog.open;
      // Start the pop-out first, so showHistory waits for this opening.
      if (!alreadyOpen) morph.open(origin);
      void showHistory(entry.player);
      if (alreadyOpen) return;
      void (goingBack ?? Promise.resolve()).then(() => {
        if (dialog.open) history.pushState({ popup: HISTORY_STATE }, "", location.href);
      });
    },
  };
}
