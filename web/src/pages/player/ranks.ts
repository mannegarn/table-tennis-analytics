// Where this player stands if sets or points are counted instead of matches: two numbers, not two more
// ratings, because three ratings for one player confuse more than they tell.

import { infoHint, infoPanel } from "@/components/info-panel";
import type { Panel } from "@/components/page-tabs";
import type { HistoryFile, PlayerEntry } from "@/data/types";
import { fact, factRowOf } from "./fact";

/** Null for a player without a place on the usual list: then there is nothing to compare with. */
export function ranksPanel({ defaultRank, gender }: PlayerEntry, ranks: HistoryFile["ranks"]): Panel {
  if (!defaultRank || !ranks) return null;
  const place = (label: string, rank: number | undefined): HTMLElement[] =>
    rank === undefined ? [] : [fact(label, [`#${rank}`])];
  return () =>
    infoPanel("Rank by matches, sets and points", [
      factRowOf([
        ...place("By matches", defaultRank),
        ...place("By sets", ranks.sets),
        ...place("By points", ranks.points),
      ]),
      infoHint(
        `The rating on this site counts matches. These are the same sums, once for matches, once for sets and once for points, among the active ${gender}. Someone who often loses close matches stands higher by points than by matches. Points are not known for every match.`,
      ),
    ]);
}
