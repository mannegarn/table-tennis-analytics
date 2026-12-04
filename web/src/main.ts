// Home page: men's and women's Glicko-2 ratings side by side.

import "./styles/base.css";
import "./styles/home.css";

import { graphUrl, loadLeaderboard } from "./data";
import { el } from "./dom";
import { forgetImagesIn, renderInChunks } from "./lazy";
import { avatar, flag, formatRating, keepPlaceholdersInTheme } from "./player-ui";
import { mountShell } from "./shell";
import type { Gender, GenderBoard, LeaderboardData, Player } from "./types";

type Limit = 10 | 20 | 50 | 100 | "all";

const LIMITS: Limit[] = [10, 20, 50, 100, "all"];
const CHUNK_SIZE = 50; // Rows added per scroll step when showing "All".
const INACTIVE_DAYS = 365;
const DAY_MS = 24 * 60 * 60 * 1000;

const state: { limit: Limit; hideInactive: boolean } = {
  limit: 20,
  hideInactive: true,
};

/** Active = a match within INACTIVE_DAYS of the latest match in the data. */
function isActive(player: Player, latestMatchDate: string | null): boolean {
  if (!latestMatchDate) return true;
  if (!player.last_match_date) return false;
  const cutoff = Date.parse(latestMatchDate) - INACTIVE_DAYS * DAY_MS;
  return Date.parse(player.last_match_date) >= cutoff;
}

// ---------- One player row ----------

function trendBadge(trend: number, trendDays: number): HTMLElement {
  const rounded = Math.round(trend * 10) / 10;
  const title = `Change in the last ${trendDays} days`;
  if (rounded === 0) {
    return el("span", { className: "trend flat", text: "±0", attrs: { title } });
  }
  const up = rounded > 0;
  return el("span", {
    className: `trend ${up ? "up" : "down"}`,
    text: `${up ? "▲" : "▼"} ${formatRating(Math.abs(rounded))}`,
    attrs: { title },
  });
}

function playerRow(
  player: Player,
  position: number,
  gender: Gender,
  trendDays: number,
): HTMLLIElement {
  const metaText = [player.org ?? player.country, `${player.wins}–${player.losses}`]
    .filter(Boolean)
    .join(" · ");

  return el("li", { className: "row" }, [
    el("span", {
      className: "rank num",
      text: String(position),
      attrs: { title: `Rank ${player.rank} including inactive players` },
    }),
    avatar(player, gender),
    el("div", { className: "who" }, [
      el("div", { className: "name" }, [
        el("a", {
          text: player.name,
          attrs: {
            href: graphUrl(player.player_sk),
            title: `See ${player.name}'s rating over time`,
          },
        }),
      ]),
      el("div", { className: "meta", attrs: { title: player.country } }, [
        flag(player),
        el("span", { text: metaText }),
      ]),
    ]),
    el("div", { className: "score" }, [
      el("div", { className: "rating num", text: formatRating(player.rating) }),
      el("div", { className: "sub" }, [
        el("span", {
          className: "rd",
          text: `±${Math.round(player.rd)}`,
          attrs: { title: "Rating deviation: lower means more certain" },
        }),
        trendBadge(player.trend, trendDays),
      ]),
    ]),
  ]);
}

// ---------- One board (men or women) ----------

interface Board {
  gender: Gender;
  data: GenderBoard;
  list: HTMLOListElement;
  count: HTMLElement;
  stopScrolling: () => void;
}

function createBoard(gender: Gender, data: GenderBoard): { section: HTMLElement; board: Board } {
  const list = el("ol", { className: "rows" });
  const count = el("span", { className: "count", attrs: { "aria-live": "polite" } });
  const title = gender === "men" ? "Men" : "Women";
  const section = el("section", { className: "board panel", attrs: { "aria-label": title } }, [
    el("header", { className: "board-head" }, [el("h2", { text: title }), count]),
    list,
  ]);
  return { section, board: { gender, data, list, count, stopScrolling: () => {} } };
}

function drawBoard(board: Board, trendDays: number): void {
  board.stopScrolling();
  forgetImagesIn(board.list);
  board.list.replaceChildren();

  const pool = state.hideInactive
    ? board.data.players.filter((p) => isActive(p, board.data.latest_match_date))
    : board.data.players;
  const shown = state.limit === "all" ? pool : pool.slice(0, state.limit);
  const label = state.hideInactive ? "active players" : "players";
  board.count.textContent =
    state.limit === "all"
      ? `${pool.length.toLocaleString("en-GB")} ${label}`
      : `Top ${shown.length} of ${pool.length.toLocaleString("en-GB")} ${label}`;

  board.stopScrolling = renderInChunks({
    list: board.list,
    items: shown,
    chunkSize: state.limit === "all" ? CHUNK_SIZE : shown.length || 1,
    renderItem: (player, index) => playerRow(player, index + 1, board.gender, trendDays),
  });
}

// ---------- Controls ----------

function limitControl(onChange: () => void): HTMLElement {
  const buttons = LIMITS.map((limit) => {
    const button = el("button", {
      text: limit === "all" ? "All" : `Top ${limit}`,
      attrs: { type: "button", "aria-pressed": String(limit === state.limit) },
    });
    button.addEventListener("click", () => {
      if (state.limit === limit) return;
      state.limit = limit;
      for (const b of buttons) b.setAttribute("aria-pressed", String(b === button));
      onChange();
    });
    return button;
  });
  return el("div", { className: "seg", attrs: { role: "group", "aria-label": "How many players" } }, buttons);
}

function inactiveControl(onChange: () => void): HTMLElement {
  const input = el("input", { attrs: { type: "checkbox", role: "switch" } });
  input.checked = state.hideInactive;
  input.addEventListener("change", () => {
    state.hideInactive = input.checked;
    onChange();
  });
  return el("label", { className: "switch" }, [
    input,
    el("span", { className: "switch-track", attrs: { "aria-hidden": "true" } }),
    el("span", { text: `Hide inactive (no match in ${INACTIVE_DAYS} days)` }),
  ]);
}

// ---------- Page ----------

function snapshotText(data: LeaderboardData): string {
  const built = data.snapshot.marts_built_at_utc ?? data.snapshot.exported_at_utc;
  const parts = [`Senior singles. Players with at least ${data.min_matches} rated matches.`];
  if (built) parts.push(`Data built ${built}.`);
  return parts.join(" ");
}

function renderPage(app: HTMLElement, data: LeaderboardData): void {
  const men = createBoard("men", data.men);
  const women = createBoard("women", data.women);
  const boards = [men.board, women.board];
  const redraw = (): void => {
    for (const board of boards) drawBoard(board, data.trend_days);
  };

  app.replaceChildren(
    el("h1", { text: "Glicko-2 ratings" }),
    el("p", { className: "lead", text: snapshotText(data) }),
    el("div", { className: "controls" }, [limitControl(redraw), inactiveControl(redraw)]),
    el("div", { className: "boards" }, [men.section, women.section]),
  );
  redraw();
  keepPlaceholdersInTheme(app);
}

async function start(): Promise<void> {
  mountShell("ratings");
  const app = document.querySelector<HTMLElement>("#app");
  if (!app) return;
  app.replaceChildren(el("p", { className: "lead", text: "Loading ratings…" }));
  try {
    renderPage(app, await loadLeaderboard());
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    app.replaceChildren(el("p", { className: "note", text: message }));
  }
}

void start();
