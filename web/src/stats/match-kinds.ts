// The lists of the page "Best against" as kinds of matches: against left-handers, in finals and
// so on. Which match is of which kind comes from match_kinds in app/lib/best_against.py.
// Pure functions, tested in match-kinds.test.ts.

import type { BestData, HistoryPoint } from "@/data/types";

export type MatchKind = keyof BestData["lists"];

/** The words for them, the same on every page. */
export const KIND_NAMES: Readonly<Record<MatchKind, string>> = {
  left_handers: "Left-handers",
  penholders: "Penholders",
  choppers: "Defenders",
  chinese: "Chinese players",
  finals: "Finals",
  deciders: "Deciding sets",
  deuce: "Sets at deuce",
};

/** The ones that say who the opponent is. */
export const OPPONENT_KINDS = ["left_handers", "penholders", "choppers", "chinese"] as const;

const ALL_KINDS = Object.keys(KIND_NAMES) as MatchKind[];

export const isKind = (point: HistoryPoint, kind: MatchKind): boolean =>
  kind === "deuce" ? point.deuce !== undefined : (point.kinds?.includes(kind) ?? false);

/** The kinds of one match, in words. */
export const kindNames = (point: HistoryPoint): string[] =>
  ALL_KINDS.filter((kind) => isKind(point, kind)).map((kind) => KIND_NAMES[kind]);
