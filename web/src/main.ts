// Home page: men's and women's Glicko-2 ratings side by side.

import "./styles/base.css";
import "./styles/home.css";
import "./styles/filters.css";
import "./styles/popup.css";
import "./styles/tt-theme.css";

import {
  activeFilterCount,
  type BoardShow,
  boardView,
  DEFAULT_DIR,
  INACTIVE_DAYS,
  type Limit,
  type RankedPlayer,
  type SortDir,
  type SortKey,
} from "./board-view";
import { loadLeaderboard, loadRecent, playerUrl } from "./data";
import { el } from "./dom";
import { createFilterSheet, filterOptions } from "./filter-sheet";
import { createPlayerPopup, type PopupPlayer } from "./player-popup";
import { preloadOnHover } from "./preload";
import { viewFromQuery, viewToQuery } from "./view-url";
import { forgetImagesIn, renderInChunks } from "./lazy";
import { savedPlace } from "./place";
import { avatar, flag, formatDate, formatRatingWhole, keepPlaceholdersInTheme, styleBadge } from "./player-ui";
import { errorNotice, loadingMessage, mountShell } from "./shell";
import { slidingPill } from "./sliding-pill";
import { recentStrip } from "./recent-view";
import type { Gender, GenderBoard, LeaderboardData, RecentData } from "./types";

const LIMITS: Limit[] = [10, 20, 50, 100, "all"];
const CHUNK_SIZE = 50; // Rows added per scroll step when showing "All".
const PHOTO_SIZE = 72;

const SORTS: { key: SortKey; label: string }[] = [
  { key: "rating", label: "Rating" },
  { key: "peak_rating", label: "Peak" },
  { key: "win_pct", label: "Win %" },
  { key: "matches", label: "Matches" },
  { key: "age", label: "Age" },
  { key: "trend", label: "Form" },
];

/** How each sort reads in words, for each direction. */
const ORDER_TEXT: Record<SortKey, Record<SortDir, string>> = {
  rating: { desc: "highest rated first", asc: "lowest rated first" },
  peak_rating: { desc: "highest peak first", asc: "lowest peak first" },
  win_pct: { desc: "highest win % first", asc: "lowest win % first" },
  matches: { desc: "most matches first", asc: "fewest matches first" },
  age: { desc: "oldest first", asc: "youngest first" },
  trend: { desc: "biggest risers first", asc: "biggest fallers first" },
};

const winPctFormat = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 1 });

// The view starts from the address bar, so shared links open as they were.
const state = viewFromQuery(location.search);

// Details on or off is a personal choice, like the theme, so it is kept in
// this browser rather than in the address bar.
const DETAILS_KEY = "pps-details";

function loadDetails(): boolean {
  try {
    return localStorage.getItem(DETAILS_KEY) === "on";
  } catch {
    return false; // Storage can be blocked (private mode).
  }
}

function saveDetails(on: boolean): void {
  try {
    localStorage.setItem(DETAILS_KEY, on ? "on" : "off");
  } catch {
    // Storage can be blocked. The switch still works for this visit.
  }
}

// Fixed icon (no data in it), so innerHTML is safe.
const FILTER_SVG =
  '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h10M18 7h2M4 17h4M12 17h8"/>' +
  '<circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/></svg>';

/** True for the normal order: rating, highest first. */
function isRatingOrder(): boolean {
  return state.sort === "rating" && state.dir === "desc";
}

// ---------- One player row ----------

function trendBadge(trend: number, trendDays: number): HTMLElement {
  const rounded = Math.sign(trend) * Math.round(Math.abs(trend));
  const title = `Change in the last ${trendDays} days`;
  if (rounded === 0) {
    return el("span", { className: "trend flat", text: "±0", attrs: { title } });
  }
  const up = rounded > 0;
  return el("span", {
    className: `trend ${up ? "up" : "down"}`,
    text: `${up ? "▲" : "▼"} ${formatRatingWhole(Math.abs(rounded))}`,
    attrs: { title },
  });
}

/** Opens the player pop-up. Set in renderPage(). */
let openPlayer: (entry: PopupPlayer, origin: Element | null) => void = () => {};

/**
 * A tap anywhere on the row opens the pop-up. The name stays a real link to
 * the player's own page, so Ctrl+click or a middle click opens that in a new tab.
 */
function openOnTap(row: HTMLLIElement, entry: PopupPlayer): void {
  row.addEventListener("click", (event) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.button !== 0) return;
    if (window.getSelection()?.type === "Range") return; // Selecting text, not tapping.
    event.preventDefault(); // Stops the name link, if that was the target.
    // The window grows out of the player's photo.
    openPlayer(entry, row.querySelector(".avatar"));
  });
}

function playerRow(
  { player, ratingRank }: RankedPlayer,
  position: number,
  gender: Gender,
  trendDays: number,
): HTMLLIElement {
  // --i staggers the fade-in, so a new batch of rows ripples in from the top.
  const stagger = Math.min((position - 1) % CHUNK_SIZE, 12);
  // The number is always the rating rank, so "3" means the same in any sort.
  // The top 3 get the ball badges (tt-theme.css).
  const podium = ratingRank <= 3 ? ` podium rank-${ratingRank}` : "";
  const basePool = state.hideInactive ? "among active players" : "including inactive players";
  const poolText =
    state.filters.minMatches > 1 ? `${basePool} (${state.filters.minMatches}+ matches)` : basePool;
  // Every row holds all the details. With Details off, home.css hides most
  // of them, so the switch flips at once without redrawing the boards.
  const row = el("li", { className: `row${podium}`, attrs: { style: `--i: ${stagger}` } }, [
    el("span", {
      className: "rank num",
      text: String(ratingRank),
      attrs: { title: `Rated #${ratingRank} ${poolText}` },
    }),
    avatar(player, gender, PHOTO_SIZE),
    el("div", { className: "who" }, [
      // The flag sits by the name, so it shows with Details on or off.
      el("div", { className: "name" }, [
        flag(player),
        el("a", {
          text: player.name,
          attrs: {
            href: playerUrl(player.player_sk),
            title: `Open ${player.name}`,
            "aria-haspopup": "dialog",
          },
        }),
        // Nearly everyone attacks, so in a list only defenders get an icon.
        player.style.toLowerCase() === "defender" ? styleBadge(player) : null,
      ]),
      el("div", { className: "meta" }, [
        el("span", { className: "org", text: player.org ?? player.country, attrs: { title: player.country } }),
        player.age === null ? null : el("span", { className: "age", text: `Age ${player.age}` }),
        el("span", {
          className: "peak",
          text: `Peak ${formatRatingWhole(player.peak_rating)}${player.peak_date ? ` (${formatDate(player.peak_date)})` : ""}`,
          attrs: { title: "Highest rating the player has reached" },
        }),
      ]),
      el(
        "div",
        {
          className: "record",
          attrs: { title: `${player.wins} wins, ${player.losses} losses` },
        },
        [
          el("span", { className: "win-pct", text: `${winPctFormat.format(player.win_pct)}% won` }),
          el("span", {
            className: "matches",
            text: `${player.matches.toLocaleString("en-GB")} ${player.matches === 1 ? "match" : "matches"}`,
          }),
          // Its own piece, so on a narrow screen it wraps instead of being cut.
          el("span", { className: "wl", text: `(${player.wins} W / ${player.losses} L)` }),
        ],
      ),
    ]),
    el("div", { className: "score" }, [
      el("div", { className: "rating num", text: formatRatingWhole(player.rating) }),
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
  preloadOnHover(row, player.player_sk);
  openOnTap(row, { player: { ...player, gender }, ratingRank, rankPool: poolText });
  return row;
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
  const section = el("section", { className: `board panel board-${gender}`, attrs: { "aria-label": title } }, [
    el("header", { className: "board-head" }, [
      el("h2", { text: title }),
      count,
    ]),
    list,
  ]);
  return { section, board: { gender, data, list, count, stopScrolling: () => {} } };
}

/** Draw one board, with at least firstChunk rows; returns how many players pass the filters. */
function drawBoard(board: Board, trendDays: number, firstChunk = 0): number {
  board.stopScrolling();
  forgetImagesIn(board.list);
  board.list.replaceChildren();

  const { poolSize, shown } = boardView(board.data, state);
  const filtered = activeFilterCount(state.filters) > 0;
  const kind = filtered ? "matching " : state.hideInactive ? "active " : "";
  const label = `${kind}${poolSize === 1 ? "player" : "players"}`;
  const pool = poolSize.toLocaleString("en-GB");
  let text: string;
  if (poolSize === 0) text = `No ${kind}players`;
  else if (shown.length === poolSize) text = `${pool} ${label}`; // Everyone fits: no "Top N of".
  else if (isRatingOrder()) text = `Top ${shown.length} of ${pool} ${label}`;
  else text = `${shown.length} of ${pool} ${label}`;
  if (poolSize > 1 && !isRatingOrder()) text += `, ${ORDER_TEXT[state.sort][state.dir]}`;
  board.count.textContent = text;

  if (shown.length === 0) {
    board.list.append(el("li", { className: "no-rows", text: "No players match these filters." }));
    board.stopScrolling = () => {};
    return poolSize;
  }
  board.stopScrolling = renderInChunks({
    list: board.list,
    items: shown,
    chunkSize: state.limit === "all" ? CHUNK_SIZE : shown.length || 1,
    firstChunk,
    renderItem: (item, index) => playerRow(item, index + 1, board.gender, trendDays),
  });
  return poolSize;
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
  const group = el("div", { className: "seg", attrs: { role: "group", "aria-label": "How many players" } }, buttons);
  slidingPill(group);
  return labelled("Show", group);
}

/**
 * Sort buttons. Tapping the chosen sort again flips its order; an arrow on
 * the chosen button shows which way it runs.
 */
function sortControl(onChange: () => void): HTMLElement {
  const arrow = el("span", { className: "sort-dir", attrs: { "aria-hidden": "true" } });
  const entries = SORTS.map(({ key, label }) => {
    const button = el("button", { text: label, attrs: { type: "button" } });
    button.addEventListener("click", () => {
      if (state.sort === key) {
        state.dir = state.dir === "asc" ? "desc" : "asc";
      } else {
        state.sort = key;
        state.dir = DEFAULT_DIR[key];
      }
      show();
      onChange();
    });
    return { key, label, button };
  });

  const show = (): void => {
    for (const { key, label, button } of entries) {
      const chosen = key === state.sort;
      const order = ORDER_TEXT[key][chosen ? state.dir : DEFAULT_DIR[key]];
      button.setAttribute("aria-pressed", String(chosen));
      button.setAttribute("aria-label", `Sort by ${label}, ${order}`);
      button.title = chosen ? `${order[0]?.toUpperCase()}${order.slice(1)}. Tap again to flip.` : `Sort ${order}`;
      if (chosen) {
        // ↓ = high to low, ↑ = low to high.
        arrow.textContent = state.dir === "desc" ? "↓" : "↑";
        button.append(arrow);
      }
    }
  };
  show();

  const group = el(
    "div",
    { className: "seg", attrs: { role: "group", "aria-label": "Sort players" } },
    entries.map((e) => e.button),
  );
  slidingPill(group);
  return labelled("Sort", group);
}

const SHOWS: { key: BoardShow; label: string }[] = [
  { key: "both", label: "Both" },
  { key: "men", label: "Men" },
  { key: "women", label: "Women" },
];

/** Scrolled down into a list: go back to the top of the boards. */
function backToBoardsTop(boards: HTMLElement, behavior: ScrollBehavior): void {
  const barHeight = document.querySelector(".topbar")?.getBoundingClientRect().height ?? 0;
  const boardsTop = boards.getBoundingClientRect().top + window.scrollY - barHeight - 12;
  if (window.scrollY > boardsTop) window.scrollTo({ top: boardsTop, behavior });
}

/**
 * Both / Men / Women, in the top bar so it is always in reach. Picking one
 * board hides the other and jumps back to the top of the list.
 */
function showControl(boards: HTMLElement, onChange: () => void): HTMLElement {
  const apply = (): void => {
    boards.dataset.show = state.show;
  };
  const buttons = SHOWS.map(({ key, label }) => {
    const button = el("button", {
      text: label,
      attrs: { type: "button", "aria-pressed": String(key === state.show) },
    });
    button.addEventListener("click", () => {
      if (state.show === key) return;
      state.show = key;
      for (const b of buttons) b.setAttribute("aria-pressed", String(b === button));
      apply();
      backToBoardsTop(boards, "smooth");
      onChange();
    });
    return button;
  });
  apply();
  const group = el("div", { className: "seg", attrs: { role: "group", "aria-label": "Which list" } }, buttons);
  slidingPill(group);
  return el("div", { className: "show-toggle" }, [group]);
}

/** A small label in front of a control group, e.g. "Sort". */
function labelled(text: string, control: HTMLElement): HTMLElement {
  return el("div", { className: "control-row" }, [
    el("span", { className: "control-label", text, attrs: { "aria-hidden": "true" } }),
    control,
  ]);
}

/** "Filters" button with a badge showing how many filters are on. */
function filterButton(onOpen: (button: HTMLButtonElement) => void): {
  button: HTMLButtonElement;
  update: () => void;
} {
  const icon = el("span", { className: "filter-icon" });
  icon.innerHTML = FILTER_SVG;
  const badge = el("span", { className: "filter-badge" });
  const button = el("button", { className: "filter-btn", attrs: { type: "button", "aria-haspopup": "dialog", "aria-expanded": "false" } }, [
    icon,
    el("span", { text: "Filters" }),
    badge,
  ]);
  button.addEventListener("click", () => onOpen(button));
  const update = (): void => {
    const count = activeFilterCount(state.filters);
    badge.textContent = count > 0 ? String(count) : "";
    badge.hidden = count === 0;
    button.setAttribute("aria-label", count > 0 ? `Filters, ${count} on` : "Filters");
  };
  return { button, update };
}

/** An on/off switch with a label. onChange gets the new value. */
function switchControl(label: string, checked: boolean, onChange: (on: boolean) => void): HTMLElement {
  const input = el("input", { attrs: { type: "checkbox", role: "switch" } });
  input.checked = checked;
  input.addEventListener("change", () => onChange(input.checked));
  return el("label", { className: "switch" }, [
    input,
    el("span", { className: "switch-track", attrs: { "aria-hidden": "true" } }),
    el("span", { text: label }),
  ]);
}

/** Off by default: inactive players are left out unless you ask for them. */
function inactiveControl(onChange: () => void): HTMLElement {
  return switchControl(`Show inactive (no match in ${INACTIVE_DAYS} days)`, !state.hideInactive, (on) => {
    state.hideInactive = !on;
    onChange();
  });
}

/**
 * Details off: rank, photo, name, style, rating and win %. Details on: also
 * country, age, matches, wins and losses, rating deviation and form.
 */
function detailsControl(boards: HTMLElement): HTMLElement {
  const show = (on: boolean): void => {
    boards.classList.toggle("compact", !on);
  };
  show(loadDetails());
  return switchControl("Details", loadDetails(), (on) => {
    saveDetails(on);
    show(on);
  });
}

// ---------- Page ----------

/** "20 December 2026". Dates have no time, so UTC keeps the day right everywhere. */
const longDate = new Intl.DateTimeFormat("en-GB", { dateStyle: "long", timeZone: "UTC" });

function snapshotText(data: LeaderboardData, minMatches: number): string {
  const latest = [data.men.latest_match_date, data.women.latest_match_date].filter((d) => d !== null).sort().at(-1);
  const eligibility =
    minMatches <= 1 ? "All rated players." : `Players with at least ${minMatches} rated matches.`;
  const upTo = latest ? ` up to ${longDate.format(new Date(latest))}` : "";
  return `Glicko-2 ratings from senior singles matches${upTo}. ${eligibility}`;
}

/** Keep the view in the address bar, so it can be shared. */
function saveViewInUrl(): void {
  const query = viewToQuery(state);
  // history.state is kept: the player pop-up marks its history entry there.
  history.replaceState(history.state, "", query ? `?${query}` : location.pathname);
}

function renderPage(app: HTMLElement, bar: HTMLElement, data: LeaderboardData, recent: RecentData | null): void {
  const men = createBoard("men", data.men);
  const women = createBoard("women", data.women);
  const boards = [men.board, women.board];

  // Dragging a slider fires many changes: draw the boards once per frame.
  let redrawQueued = false;
  const filtersChanged = (): void => {
    if (redrawQueued) return;
    redrawQueued = true;
    requestAnimationFrame(() => {
      redrawQueued = false;
      redraw();
      // The panel stays open while you scroll, so show the new list from its start.
      backToBoardsTop(boardsBox, "instant");
    });
  };
  const sheet = createFilterSheet(
    filterOptions([...data.men.players, ...data.women.players]),
    state.filters,
    filtersChanged,
  );
  const filters = filterButton((button) => sheet.toggle(button));
  const popup = createPlayerPopup(data.trend_days);
  openPlayer = popup.open;
  const boardsBox = el("div", { className: "boards" }, [men.section, women.section]);
  const lead = el("p", { className: "lead" });

  // Back on this page: as many rows as before, so the old place is there again.
  let rowsBefore = savedPlace()?.rows ?? [];

  function redraw(): void {
    // Rows show the number they are sorted by in bold, and keep it even with
    // Details off (home.css).
    boardsBox.dataset.sort = state.sort;
    lead.textContent = snapshotText(data, state.filters.minMatches);
    const [menCount = 0, womenCount = 0] = boards.map((board, i) =>
      drawBoard(board, data.trend_days, rowsBefore[i]),
    );
    rowsBefore = [];
    filters.update();
    const people = (n: number, one: string, many: string): string =>
      n === 0 ? `no ${many}` : `${n.toLocaleString("en-GB")} ${n === 1 ? one : many}`;
    const summary = `${people(menCount, "man", "men")} and ${people(womenCount, "woman", "women")} match.`;
    sheet.setSummary(`${summary[0]?.toUpperCase()}${summary.slice(1)}`);
    saveViewInUrl();
  }

  // Both / Men / Women goes in the top bar, just before the theme switch.
  bar.insertBefore(showControl(boardsBox, saveViewInUrl), bar.lastElementChild);

  app.replaceChildren(
    // The table-hero wrapper draws the header as a table (tt-theme.css part 3).
    el("section", { className: "table-hero" }, [
      el("h1", { text: "Table tennis player ratings" }),
      lead,
      el("div", { className: "controls" }, [
        limitControl(redraw),
        sortControl(redraw),
        el("div", { className: "control-foot" }, [
          el("div", { className: "switches" }, [detailsControl(boardsBox), inactiveControl(redraw)]),
          filters.button,
        ]),
      ]),
    ]),
    ...(recent ? [recentStrip(recent)] : []),
    boardsBox,
  );
  redraw();
  keepPlaceholdersInTheme(app);
}

function start(): void {
  const bar = mountShell("ratings");
  const app = document.querySelector<HTMLElement>("#app");
  if (!app) return;

  async function load(): Promise<void> {
    if (!app) return;
    app.replaceChildren(loadingMessage("Loading ratings…"));
    try {
      // Both at once, so the strip never pushes the boards down later. The
      // page also works without it.
      const [data, recent] = await Promise.all([loadLeaderboard(), loadRecent().catch(() => null)]);
      renderPage(app, bar, data, recent);
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      app.replaceChildren(errorNotice(message, () => void load()));
    }
  }

  void load();
}

start();
