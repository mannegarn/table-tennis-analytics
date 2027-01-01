// One line of the page "Best against", the same on every tab.

import { type Fact, factParts, factRow, nameLink, PHOTO_SIZE } from "@/components/fact-rows";
import { ripple } from "@/components/list-tabs";
import { openOnTap, photoButton } from "@/components/player-pop";
import { preloadOnHover } from "@/components/preload-player";
import { podiumClass } from "@/components/rank-mark";
import type { BestData, Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { playerStatsUrl, playerUrl } from "@/lib/links";
import { type BestKind, isMatchKind, type MatchKind } from "@/stats/match-kinds";
import type { ListKey } from "./lists";

/** The chosen opponents, and what all of their lists need. */
export interface Choice {
  data: BestData;
  key: BestKind;
  hideOwn: boolean;
  /** "Hide left-handers". */
  tools: HTMLElement | null;
  /** The matches behind a line. The window grows out of the photo. */
  open: (list: MatchKind, player: string, photo: HTMLElement) => void;
}

/** One player: the name opens their page, the rest of the line their matches. On the lists of points
    and the ratings there are no matches to show, so the whole line opens the Stats tab of the player. */
export function playerLine(
  { data, key, open }: Pick<Choice, "data" | "open"> & { key: ListKey },
  sk: string,
  gender: Gender,
  index: number,
  added: number,
  words: Pick<Fact, "value" | "valueNote" | "line" | "notes">,
  bar: HTMLElement | null = null,
): HTMLElement {
  const player = data.players[sk];
  if (!player) return el("li"); // The export has everyone who is on a list.
  const place = index + 1;
  if (!isMatchKind(key)) {
    const line = factRow({ player, gender, place, ...words }, playerStatsUrl(sk));
    if (bar) line.append(bar);
    preloadOnHover(line, sk, { chart: false });
    return el("li", { className: podiumClass(place), attrs: ripple(added) }, [line]);
  }
  const photo = photoButton(player, gender, PHOTO_SIZE, `Matches of ${player.name}`);
  const name = nameLink(player, playerUrl(sk));
  const row = el("li", { className: `row fact-row ${podiumClass(place)}`.trim(), attrs: ripple(added) }, [
    ...factParts({ player, gender, place, photo, name, ...words }),
    bar,
  ]);
  row.dataset.player = sk;
  preloadOnHover(row, sk, { chart: false });
  openOnTap(row, photo, () => open(key, sk, photo));
  return row;
}

export const PLAYERS = ["player", "players"] as const;

/** Lines without matches behind them are links as a whole. */
export const listClass = (key: ListKey): string => (isMatchKind(key) ? "best-list" : "best-list link-list");
