// The rank by match-rating, set-rating and points-rating: only the ranks, because three ratings for one
// player confuse more than they tell.

import { infoHint, infoPanel } from "@/components/info-panel";
import type { Panel } from "@/components/page-tabs";
import type { HistoryFile, PlayerEntry } from "@/data/types";
import { ratingTitle } from "@/stats/rating-names";
import { fact, factRowOf } from "./fact";

/** Null for a player without a place on the usual list: then there is nothing to compare with. */
export function ranksPanel({ defaultRank, gender }: PlayerEntry, ranks: HistoryFile["ranks"]): Panel {
  if (!defaultRank || !ranks) return null;
  const place = (label: string, rank: number | undefined): HTMLElement[] =>
    rank === undefined ? [] : [fact(label, [`#${rank}`])];
  return () =>
    infoPanel("Rank in each rating", [
      factRowOf([
        ...place(ratingTitle("match"), defaultRank),
        ...place(ratingTitle("sets"), ranks.sets),
        ...place(ratingTitle("points"), ranks.points),
      ]),
      infoHint(
        `Among the active ${gender}. The match-rating counts who won, the set-rating the share of sets, and the points-rating the share of points. Someone who often loses close matches ranks higher on points-rating. Points are not known for every match.`,
      ),
    ]);
}
