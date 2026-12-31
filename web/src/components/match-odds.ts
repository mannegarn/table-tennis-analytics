// Small under a match: the ratings of both players just before it, and the win chance.
//
//   2,449 v 2,391 · 62% to win
//
// The first rating and the chance belong to the same player: the one the list is about, or the winner.
// Every list of matches has this line, so the words are only here.

import type { HistoryPoint } from "@/data/types";
import { el } from "@/lib/dom";
import { formatChance, formatWhole } from "@/lib/format";
import "./match-odds.css";

export interface Odds {
  before?: HistoryPoint["before"] | undefined;
  /** null or left out: only the ratings, for a line that has the chance in another place. */
  chance?: number | null | undefined;
}

/** "" for a match without a rating, such as a final that was not played to the end. */
export function oddsText({ before, chance }: Odds): string {
  const ratings = before ? `${formatWhole(before[0])} v ${formatWhole(before[1])}` : "";
  const odds = chance === null || chance === undefined ? "" : `${formatChance(chance)} to win`;
  return [ratings, odds].filter(Boolean).join(" · ");
}

export function matchOdds(odds: Odds): HTMLElement | null {
  const text = oddsText(odds);
  if (!text) return null;
  return el("small", {
    className: "match-odds num",
    text,
    attrs: { title: "The ratings before the match, and the win chance" },
  });
}
