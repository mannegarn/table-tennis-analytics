// One list, men or women: its title, the line that counts it, and its rows.

import type { Gender, GenderBoard, Player } from "@/data/types";
import { el } from "@/lib/dom";
import { formatMonth, formatWhole } from "@/lib/format";
import { forgetImagesIn, renderInChunks } from "@/lib/lazy";
import { GENDER_LABEL } from "@/stats/players";
import { CHUNK_SIZE, playerRow, type RowContext } from "./player-row";
import { activeFilterCount, boardView, isRatingOrder, SORTS, type ViewState } from "./view/board-view";

export interface Board {
  /** The panel with the title and the list. */
  section: HTMLElement;
  gender: Gender;
  /** The players, of today or of a past month (showMonth). */
  data: GenderBoard;
  list: HTMLOListElement;
  /** The month beside the title. Empty for today. */
  month: HTMLElement;
  count: HTMLElement;
  stopScrolling: () => void;
  /** Slides to the other list. Only seen when one list shows at a time. */
  swap: HTMLButtonElement;
}

export function createBoard(gender: Gender, data: GenderBoard): Board {
  const list = el("ol", { className: "rows" });
  const count = el("span", { className: "count", attrs: { "aria-live": "polite" } });
  const title = GENDER_LABEL[gender];
  const month = el("span", { className: "month-tag" });
  const swap = el("button", {
    className: "board-swap",
    text: gender === "men" ? "Women ›" : "‹ Men",
    attrs: { type: "button", "aria-label": gender === "men" ? "Show women" : "Show men" },
  });
  const section = el("section", { className: `board panel board-${gender}`, attrs: { "aria-label": title } }, [
    el("header", { className: "board-head" }, [el("h2", {}, [el("span", { text: title }), month]), count, swap]),
    list,
  ]);
  return { section, gender, data, list, month, count, swap, stopScrolling: () => {} };
}

/** Give a board the players of a month, or of today (null). drawBoard() then draws them. */
export function showMonth(board: Board, data: GenderBoard, month: string | null): void {
  board.data = data;
  // The heading sticks to the top, so far down the list it still says which month this is.
  board.month.textContent = month ? formatMonth(month) : "";
}

/** Draw one board, with at least firstChunk rows; returns the players who pass the filters. */
export function drawBoard(board: Board, view: ViewState, context: RowContext, firstChunk = 0): Player[] {
  board.stopScrolling();
  forgetImagesIn(board.list);
  board.list.classList.remove("is-stepping");
  board.list.replaceChildren();

  const { pool: players, shown } = boardView(board.data, view);
  const poolSize = players.length;
  const filtered = activeFilterCount(view.filters) > 0;
  const kind = filtered ? "matching " : view.hideInactive ? "active " : "";
  const label = `${kind}${poolSize === 1 ? "player" : "players"}`;
  const pool = formatWhole(poolSize);
  let text: string;
  if (poolSize === 0) text = `No ${kind}players`;
  // Everyone fits: no "Top N of".
  else if (shown.length === poolSize) text = `${pool} ${label}`;
  else if (isRatingOrder(view)) text = `Top ${shown.length} of ${pool} ${label}`;
  else text = `${shown.length} of ${pool} ${label}`;
  // The order is its own piece: with one list at a time it is always the second line
  // (ratings.css). The usual order is only said there, so the heading keeps its height.
  const usual = isRatingOrder(view) ? " is-usual" : "";
  board.count.replaceChildren(
    el("span", { text }),
    ...(poolSize > 1 ? [el("span", { className: `count-order${usual}`, text: SORTS[view.sort][view.dir] })] : []),
  );

  if (shown.length === 0) {
    board.list.append(el("li", { className: "no-rows", text: "No players match these filters." }));
    board.stopScrolling = () => {};
    return players;
  }
  board.stopScrolling = renderInChunks({
    list: board.list,
    items: shown,
    chunkSize: view.limit === "all" ? CHUNK_SIZE : shown.length || 1,
    firstChunk,
    renderItem: (item, index) => playerRow(item, index + 1, board.gender, view, context),
  });
  return players;
}
