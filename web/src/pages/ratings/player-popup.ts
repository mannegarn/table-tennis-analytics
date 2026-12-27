// Player pop-up: tap a row on the ratings page to see that player's stats,
// rating history chart and latest matches in a glass window.
//
// The window grows out of the tapped player's photo and shrinks back into it
// (src/components/morph.ts). The chart code (ECharts, over 500 kB) loads only the first
// time a pop-up opens, so the ratings page itself stays small and fast.
//
// Opening adds a history entry, so the phone's Back button closes the
// pop-up instead of leaving the page.

import { CHART_KEY, lazyChart } from "@/components/lazy-chart";
import { morphDialog } from "@/components/morph";
import { showErrorIn } from "@/components/notice";
import { playerStats, traitsText } from "@/components/player-facts";
import { avatar, detailsLink, keepPlaceholdersInTheme, styleBadge, whereLine } from "@/components/player-ui";
import { loadHistory, peekHistory } from "@/data/load";
import type { HistoryPoint, PlayerEntry } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDate, formatLongDate, formatScore, formatSigned } from "@/lib/format";
import { h2hUrl, playerUrl } from "@/lib/links";
import { GENDER_LABEL } from "@/stats/players";
import { eventWithRound } from "@/stats/rounds";
import { type PastMonth, pointsUntil, type Snapshot } from "@/stats/snapshot";

const RECENT_MATCHES = 5;
const HISTORY_STATE = "pps-player-popup";
// With the history already here, the chart is drawn as soon as the window
// lands (320ms). Say "Loading" only if it takes clearly longer than that.
const PATIENCE_MS = 700;

export interface PopupPlayer {
  player: PlayerEntry;
  /** Rank on the board the player was opened from. */
  ratingRank: number;
  /** What that rank counts, e.g. "active players". */
  rankPool: string;
}

export interface PlayerPopup {
  /** Open for a player as they are now, or were in a past month. It grows out of origin (their photo on the row). */
  open: (entry: PopupPlayer, origin: Element | null, now: Snapshot) => void;
}

function stats({ player, ratingRank, rankPool }: PopupPlayer, { data }: Snapshot): HTMLElement {
  const rank = { value: `#${ratingRank}`, note: `${GENDER_LABEL[player.gender]}, ${rankPool}` };
  return el(
    "div",
    { className: "pop-stats" },
    playerStats(player, rank, data).map(({ label, value, note, className }) =>
      el("div", { className: "pop-stat" }, [
        el("span", { className: "pop-stat-label", text: label }),
        el("span", { className: `pop-stat-value num ${className}`.trim(), text: value }),
        el("span", { className: "pop-stat-note", text: note }),
      ]),
    ),
  );
}

/** One line per match, newest first. Each one opens all matches between the two. */
function recentMatches(playerSk: string, points: HistoryPoint[]): HTMLElement[] {
  return points
    .slice(-RECENT_MATCHES)
    .reverse()
    .map((p) => {
      const opponent = p.opponent_org ? `${p.opponent} (${p.opponent_org})` : p.opponent;
      const line = el("a", { className: "pop-match", attrs: { href: h2hUrl(playerSk, p.opponent_sk) } }, [
        el("span", { className: `pop-result result-${p.result}`, text: p.result }),
        el("div", { className: "pop-match-main" }, [
          el("span", { className: "pop-match-who", text: `${formatScore(p.score)} vs ${opponent}`.trim() }),
          el("span", { className: "pop-match-event", text: `${formatDate(p.date)} · ${eventWithRound(p)}` }),
        ]),
        el("span", { className: `pop-delta num ${p.delta >= 0 ? "up" : "down"}`, text: formatSigned(p.delta) }),
      ]);
      return el("li", {}, [line]);
    });
}

/** Empty lines that hold the room for matches still on their way, so the window does not grow. */
function matchPlaceholders(count: number): HTMLElement[] {
  return Array.from({ length: Math.min(count, RECENT_MATCHES) }, () =>
    el("li", { attrs: { "aria-hidden": "true" } }, [
      el("div", { className: "pop-match" }, [
        el("span"),
        el("div", { className: "pop-match-main" }, [
          el("span", { className: "pop-match-who", text: "\u00a0" }),
          el("span", { className: "pop-match-event", text: "\u00a0" }),
        ]),
      ]),
    ]),
  );
}

export function createPlayerPopup(): PlayerPopup {
  const closeButton = el("button", {
    className: "sheet-close pop-close",
    text: "×",
    attrs: { type: "button", "aria-label": "Close" },
  });
  const head = el("header", { className: "pop-head" });
  const pastNote = el("p", { className: "pop-past" });
  const statsBox = el("div");
  const chartCanvas = el("div", { className: "pop-chart" });
  const status = el("div", { className: "pop-status", attrs: { "aria-live": "polite" } });
  const matchList = el("ol", { className: "pop-matches" });
  const matchesBox = el("section", { className: "pop-section" }, [el("h3", { text: "Latest matches" }), matchList]);
  const compareLink = el("a", { className: "pop-link", text: "Head to head with another player →" });
  const scroller = el("div", { className: "pop-scroll" }, [
    head,
    pastNote,
    statsBox,
    el("section", { className: "pop-section" }, [
      el("h3", { text: "Rating over time" }),
      el("div", { className: "pop-chart-box" }, [chartCanvas, status]),
      el("p", { className: "chart-hint", text: `${CHART_KEY} To zoom, drag the slider under the chart.` }),
    ]),
    matchesBox,
    el("footer", { className: "pop-foot" }, [compareLink]),
  ]);
  const inner = el("div", { className: "pop-inner" }, [closeButton, scroller]);
  const dialog = el("dialog", { className: "player-pop", attrs: { "aria-labelledby": "pop-name" } }, [inner]);
  document.body.append(dialog);
  keepPlaceholdersInTheme(dialog);
  const morph = morphDialog(dialog, inner);

  const chart = lazyChart(chartCanvas);
  let requestId = 0;

  /** The matches up to the month on the lists, or all of them. */
  const upTo = (points: HistoryPoint[], past: PastMonth | null): HistoryPoint[] =>
    past ? pointsUntil(points, past.end) : points;

  function showMatches(playerSk: string, points: HistoryPoint[]): void {
    matchList.replaceChildren(...recentMatches(playerSk, points));
    matchesBox.hidden = points.length === 0;
  }

  async function showHistory(player: PlayerEntry, past: PastMonth | null): Promise<void> {
    const id = ++requestId;
    const sayLoading = (): void => status.replaceChildren(el("span", { text: "Loading rating history…" }));
    let patience: number | undefined;
    if (peekHistory(player.player_sk)) {
      status.replaceChildren();
      patience = window.setTimeout(sayLoading, PATIENCE_MS);
    } else {
      sayLoading();
    }
    chartCanvas.classList.add("is-loading");
    try {
      // The history downloads while the window grows. The chart code is only
      // loaded and drawn once the window has landed: running ECharts during
      // the pop-out made it stutter. After the first open it is cached.
      const historyRequest = loadHistory(player.player_sk);
      // Closed before it landed: skip the chart, so it cannot make the
      // closing animation stutter. The next open starts a fresh request.
      if (!(await morph.settled()) || id !== requestId) return;
      const [history] = await Promise.all([historyRequest, chart.load()]);
      if (id !== requestId) return; // A newer player was opened meanwhile.
      const points = upTo(history.points, past);
      chart.show([{ player, points }], past?.end);
      showMatches(player.player_sk, points);
      status.replaceChildren();
    } catch (error) {
      if (id !== requestId) return;
      chart.clear();
      matchesBox.hidden = true;
      showErrorIn(status, error, () => void showHistory(player, past));
    } finally {
      window.clearTimeout(patience); // Also when closed early or replaced.
      if (id === requestId) chartCanvas.classList.remove("is-loading");
    }
  }

  function fill(entry: PopupPlayer, now: Snapshot): void {
    const { player } = entry;
    const { data, past } = now;
    const traits = traitsText(player);
    head.replaceChildren(
      avatar(player, player.gender, 88),
      el("div", { className: "pop-who" }, [
        el("h2", { className: "pop-name", attrs: { id: "pop-name" } }, [
          document.createTextNode(player.name),
          styleBadge(player),
        ]),
        el("div", { className: "pop-meta" }, [whereLine(player, data, past?.month)]),
        traits ? el("div", { className: "pop-traits", text: traits }) : null,
      ]),
      detailsLink(player.name, playerUrl(player.player_sk)),
    );
    pastNote.hidden = past === null;
    if (past)
      pastNote.textContent = `As it was on ${formatLongDate(past.end)}. Player details opens the page of today.`;
    statsBox.replaceChildren(stats(entry, now));
    compareLink.href = h2hUrl(player.player_sk);
    // Loading state for the chart and matches (showHistory fills them).
    // Clear any previous player's chart immediately so it cannot linger behind
    // the loading indicator or a failed history fetch.
    chart.clear();
    chartCanvas.classList.add("is-loading");
    matchesBox.hidden = false;
    matchList.replaceChildren(...matchPlaceholders(player.matches));
    // Preloaded on hover (src/pages/ratings/preload.ts): the matches can be there from the start.
    const ready = peekHistory(player.player_sk);
    if (ready) showMatches(player.player_sk, upTo(ready.points, past));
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
    // Not the second click of a double click on a row: that one lands here too.
    if (event.target === dialog && event.detail < 2) close();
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
    open: (entry, origin, now) => {
      fill(entry, now);
      const alreadyOpen = dialog.open;
      // Start the pop-out first, so showHistory waits for this opening.
      if (!alreadyOpen) morph.open(origin);
      void showHistory(entry.player, now.past);
      if (alreadyOpen) return;
      void (goingBack ?? Promise.resolve()).then(() => {
        if (dialog.open) history.pushState({ popup: HISTORY_STATE }, "", location.href);
      });
    },
  };
}
