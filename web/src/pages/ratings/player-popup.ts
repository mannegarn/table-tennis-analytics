// Player pop-up: tap a photo or a row on the ratings page to see that player's stats,
// rating history chart and latest matches in a glass window.
//
// The window grows out of the tapped player's photo and shrinks back into it. Back closes it
// instead of leaving the page (src/components/pop-window.ts). The chart code (ECharts, over 500 kB) loads only the first
// time a pop-up opens, so the ratings page itself stays small and fast.

import { CHART_KEY, canZoom, lazyChart, MIN_FOR_CHART } from "@/components/lazy-chart";
import { showErrorIn } from "@/components/notice";
import { playerStats, statNote, traitsText } from "@/components/player-facts";
import { avatar, detailsLink, keepPlaceholdersInTheme, styleBadge, whereLine } from "@/components/player-ui";
import { popWindow } from "@/components/pop-window";
import { loadHistory, peekHistory } from "@/data/load";
import type { HistoryPoint, PlayerEntry } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDate, formatLongDate, formatScore, formatSigned } from "@/lib/format";
import { h2hUrl, playerUrl } from "@/lib/links";
import { GENDER_LABEL } from "@/stats/players";
import { eventWithRound } from "@/stats/rounds";
import { type PastMonth, pointsUntil, type Snapshot } from "@/stats/snapshot";

const RECENT_MATCHES = 5;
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
  /**
   * Open for a player as they are now, or were in a past month. It grows out of photo, their
   * button on the row, which has the focus again after closing.
   */
  open: (entry: PopupPlayer, photo: HTMLElement, now: Snapshot) => void;
}

function stats({ player, ratingRank, rankPool }: PopupPlayer, { data }: Snapshot): HTMLElement {
  const rank = { value: `#${ratingRank}`, note: `${GENDER_LABEL[player.gender]}, ${rankPool}` };
  return el(
    "div",
    { className: "pop-stats" },
    playerStats(player, rank, data).map((stat) => {
      const { label, value, className } = stat;
      const noteLine = el("span", { className: "pop-stat-note" });
      noteLine.append(statNote(stat));
      return el("div", { className: "pop-stat" }, [
        el("span", { className: "pop-stat-label", text: label }),
        el("span", { className: `pop-stat-value num ${className}`.trim(), text: value }),
        noteLine,
      ]);
    }),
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
  const head = el("header", { className: "pop-head" });
  const pastNote = el("p", { className: "pop-past" });
  const statsBox = el("div");
  const chartCanvas = el("div", { className: "pop-chart" });
  const status = el("div", { className: "pop-status", attrs: { "aria-live": "polite" } });
  const chartHint = el("p", { className: "chart-hint" });
  const chartBox = el("div", { className: "pop-chart-box" }, [chartCanvas, status]);
  const chartSection = el("section", { className: "pop-section" }, [
    el("h3", { text: "Rating over time" }),
    chartBox,
    chartHint,
  ]);
  const matchList = el("ol", { className: "pop-matches" });
  const matchesBox = el("section", { className: "pop-section" }, [el("h3", { text: "Latest matches" }), matchList]);
  const compareLink = el("a", { className: "pop-link", text: "Head to head with another player →" });
  const content = el("div", { className: "player-pop" }, [
    head,
    pastNote,
    statsBox,
    chartSection,
    matchesBox,
    el("footer", { className: "pop-foot" }, [compareLink]),
  ]);
  keepPlaceholdersInTheme(content);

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
    const hasChart = player.matches >= MIN_FOR_CHART;
    // Without a chart the empty lines are enough.
    const sayLoading = (): void =>
      status.replaceChildren(...(hasChart ? [el("span", { text: "Loading rating history…" })] : []));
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
      if (!(await popup.settled()) || id !== requestId) return;
      const [history] = await Promise.all([historyRequest, hasChart ? chart.load() : undefined]);
      if (id !== requestId) return; // A newer player was opened meanwhile.
      const points = upTo(history.points, past);
      if (hasChart) chart.show([{ player, points }], { until: past?.end, zoom: canZoom(points.length) });
      showMatches(player.player_sk, points);
      status.replaceChildren();
    } catch (error) {
      if (id !== requestId) return;
      chart.clear();
      matchList.replaceChildren();
      matchesBox.hidden = hasChart; // Without a chart the message is in here.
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
    const hasChart = player.matches >= MIN_FOR_CHART;
    chartSection.hidden = !hasChart;
    chartHint.textContent = canZoom(player.matches)
      ? `${CHART_KEY} To zoom, drag the slider under the chart.`
      : CHART_KEY;
    (hasChart ? chartBox : matchesBox).append(status);
    matchesBox.hidden = false;
    matchList.replaceChildren(...matchPlaceholders(player.matches));
    // Preloaded on hover (src/pages/ratings/preload.ts): the matches can be there from the start.
    const ready = peekHistory(player.player_sk);
    if (ready) showMatches(player.player_sk, upTo(ready.points, past));
    content.scrollTop = 0;
  }

  /** What the next opening shows. It is too much for the history. */
  let next: { entry: PopupPlayer; now: Snapshot } | null = null;
  const popup = popWindow<string>({
    name: "pps-player-popup",
    labelledBy: "pop-name",
    content,
    fill: () => next && fill(next.entry, next.now),
    // It has started to open, so showHistory can wait until it is there.
    shown: () => next && void showHistory(next.entry.player, next.now.past),
  });
  // Reload or return while it was open: the pop-up is gone, so drop its history entry.
  popup.restore();

  return {
    open: (entry, photo, now) => {
      next = { entry, now };
      popup.open(entry.player.player_sk, photo);
    },
  };
}
