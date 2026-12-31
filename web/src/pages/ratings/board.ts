// One list, men or women: its title, the line that counts it, and its rows.

import { type GenderPanel, genderPanel, setCount } from "@/components/gender-columns";
import type { Gender, GenderBoard, Player } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatMonth } from "@/lib/format";
import { forgetImagesIn, renderInChunks } from "@/lib/lazy";
import { activeFilterCount } from "@/stats/player-filters";
import { CHUNK_SIZE, playerRow, type RowContext } from "./player-row";
import { boardView, isRatingOrder, SORTS, type ViewState } from "./view/board-view";

export interface Board extends GenderPanel {
  gender: Gender;
  /** The players, of today or of a past month (showMonth). */
  data: GenderBoard;
  list: HTMLOListElement;
  /** The month beside the title. Empty for today. */
  month: HTMLElement;
  stopScrolling: () => void;
}

export function createBoard(gender: Gender, data: GenderBoard): Board {
  const list = el("ol", { className: "rows" });
  const { section, heading, count, swap } = genderPanel(gender, list);
  const month = el("span", { className: "month-tag" });
  heading.append(month);
  return { section, heading, gender, data, list, month, count, swap, stopScrolling: () => {} };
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

  const shown = boardView(board.data, view);
  const size = shown.length;
  const filtered = activeFilterCount(view.filters) > 0;
  const kind = filtered ? "matching " : view.hideInactive ? "active " : "";
  const text = size === 0 ? `No ${kind}players` : countOf(size, `${kind}player`, `${kind}players`);
  setCount(board, text, size > 1 ? SORTS[view.sort][view.dir] : "", isRatingOrder(view));

  const players = shown.map(({ player }) => player);
  if (size === 0) {
    const clear = el("button", { className: "btn", text: "Clear filters", attrs: { type: "button" } });
    clear.addEventListener("click", context.clearFilters);
    board.list.append(
      el("li", { className: "no-rows" }, [
        el("p", { text: "No players match these filters." }),
        filtered ? clear : null,
      ]),
    );
    board.stopScrolling = () => {};
    return players;
  }
  board.stopScrolling = renderInChunks({
    list: board.list,
    items: shown,
    chunkSize: CHUNK_SIZE,
    firstChunk,
    renderItem: (item, index) => playerRow(item, index + 1, board, view, context),
  });
  return players;
}
