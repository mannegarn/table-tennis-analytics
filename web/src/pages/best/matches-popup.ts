// The window behind a win rate: the player, the numbers of their line on the list, and every match
// that counts for it, newest first. Same window as on Ratings, with other things in it.
//
// The numbers come from best.json, so they are there at once. The matches come from the player's
// history, which is on its way when the mouse rests on the line (preload-player.ts).

import { showErrorIn } from "@/components/notice";
import { matchPlaceholders, popHead, popMatch, popStats } from "@/components/player-pop";
import { keepPlaceholdersInTheme, nameWithFlag } from "@/components/player-ui";
import { popWindow } from "@/components/pop-window";
import { loadHistory, peekHistory } from "@/data/load";
import type { BestData, BestRow, Gender, HistoryPoint } from "@/data/types";
import { el } from "@/lib/dom";
import { capitalise, countOf, formatDecimal, formatSigned, formatWhole } from "@/lib/format";
import { renderInChunks } from "@/lib/lazy";
import { type BestKind, isKind, isServeKind, type MatchKind } from "@/stats/match-kinds";
import { GENDERS } from "@/stats/players";
import { listText } from "./lists";

/** What the window shows. It is kept in the history, so only plain values. */
interface MatchesView {
  list: MatchKind;
  player: string;
  /** How far it was scrolled. */
  y: number;
}

const CHUNK_SIZE = 40;
/** Enough empty lines to fill the window, so it has its size from the start. */
const MAX_PLACEHOLDERS = 12;

/** Always one decimal, so the numbers in a list line up. */
export const percent = (rate: number): string => `${formatDecimal(rate)}%`;

/** "41 wins, 6 losses". At deuce it is sets that are won and lost, on serve it is points. */
export function recordLine({ played, won }: Pick<BestRow, "played" | "won">, list: BestKind): string {
  const lost = played - won;
  if (isServeKind(list)) return `${formatWhole(won)} of ${formatWhole(played)} points won`;
  if (list === "deuce") return `${won} sets won, ${lost} lost`;
  return `${countOf(won, "win", "wins")}, ${countOf(lost, "loss", "losses")}`;
}

function rowOf(data: BestData, { list, player }: MatchesView): { gender: Gender; row: BestRow } | null {
  for (const gender of GENDERS) {
    const row = data.lists[list][gender].find((r) => r.player === player);
    if (row) return { gender, row };
  }
  return null;
}

export interface MatchesPopup {
  open: (list: MatchKind, player: string, photo: HTMLElement) => void;
  /** Open the window again after a return to the page. */
  restore: () => void;
}

/** photoOf finds the photo that opens this player, if they are on the page. */
export function matchesPopup(data: BestData, photoOf: (player: string) => HTMLElement | null): MatchesPopup {
  const head = el("header", { className: "pop-head" });
  const statsBox = el("div");
  const heading = el("h3");
  const status = el("div", { className: "pop-status", attrs: { "aria-live": "polite" } });
  const matchList = el("ol", { className: "pop-matches" });
  const content = el("div", { className: "player-pop" }, [
    head,
    statsBox,
    el("section", { className: "pop-section" }, [heading, status, matchList]),
  ]);
  keepPlaceholdersInTheme(content);

  let view: MatchesView = { list: "left_handers", player: "", y: 0 };
  let requestId = 0;
  let stopChunks = (): void => {};

  function drawMatches(points: HistoryPoint[]): void {
    const { list, player, y } = view;
    const matches = points.filter((point) => isKind(point, list)).reverse();
    if (list === "deuce") heading.textContent += `, in ${countOf(matches.length, "match", "matches")}`;
    matchList.replaceChildren();
    stopChunks = renderInChunks({
      list: matchList,
      items: matches,
      chunkSize: CHUNK_SIZE,
      // Back to a place far down needs every line there.
      firstChunk: y > 0 ? matches.length : 0,
      root: content,
      rootMargin: "600px 0px",
      renderItem: (point) =>
        popMatch(
          player,
          point,
          list === "deuce" && point.deuce ? `Won ${point.deuce[0]} of ${point.deuce[1]}` : undefined,
        ),
    });
    content.scrollTop = y;
  }

  async function loadMatches(): Promise<void> {
    const id = ++requestId;
    status.replaceChildren();
    try {
      const request = loadHistory(view.player);
      // Not while the window grows: that would make it stutter.
      if (!(await popup.settled()) || id !== requestId) return;
      const { points } = await request;
      if (id === requestId) drawMatches(points);
    } catch (error) {
      if (id !== requestId) return;
      matchList.replaceChildren();
      showErrorIn(status, error, () => void loadMatches());
    }
  }

  function fill(next: MatchesView): void {
    view = next;
    requestId++;
    stopChunks();
    status.replaceChildren();
    const found = rowOf(data, view);
    const player = data.players[view.player];
    content.classList.toggle("is-empty", !found);
    if (!found || !player) {
      // Newer data came in between, and this player left the list.
      head.replaceChildren(
        el("h2", { className: "pop-name", text: "Not on this list any more", attrs: { id: "pop-name" } }),
      );
      statsBox.replaceChildren();
      heading.textContent = "";
      matchList.replaceChildren();
      return;
    }
    const { gender, row } = found;
    const text = listText(view.list);
    head.replaceChildren(
      ...popHead(player, gender, {
        id: "pop-name",
        lines: [el("div", { className: "pop-meta", text: text.when })],
      }),
    );
    // The flag stands before the name, as on the list.
    head.querySelector(".pop-name")?.replaceChildren(nameWithFlag(player.name, player));
    statsBox.replaceChildren(
      popStats([
        { label: "Win rate", value: percent(row.rate), note: recordLine(row, view.list) },
        { label: "Compare", value: percent(row.other_rate), note: capitalise(text.other) },
        { label: "Difference", value: formatSigned(row.rate - row.other_rate), note: "Percentage points" },
      ]),
    );
    heading.textContent = `${row.played} ${text.counted}`;
    const ready = peekHistory(view.player);
    if (ready) drawMatches(ready.points);
    else matchList.replaceChildren(...matchPlaceholders(Math.min(row.played, MAX_PLACEHOLDERS)));
  }

  const popup = popWindow<MatchesView>({
    name: "pps-matches",
    labelledBy: "pop-name",
    content,
    fill,
    shown: ({ player, y }) => {
      content.scrollTop = y;
      if (rowOf(data, view) && !peekHistory(player)) void loadMatches();
    },
    buttonFor: ({ player }) => photoOf(player),
  });
  // Leaving through a line: Back then finds the list where it was.
  content.addEventListener("click", (event) => {
    if (event.target instanceof Element && event.target.closest("a")) popup.keep({ ...view, y: content.scrollTop });
  });

  return {
    open: (list, player, photo) => popup.open({ list, player, y: 0 }, photo),
    restore: popup.restore,
  };
}
