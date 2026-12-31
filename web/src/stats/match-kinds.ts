// The lists of the page "Best against" as kinds of matches: against left-handers, in finals and
// so on. Which match is of which kind comes from match_kinds in app/lib/best_against.py.
// Pure functions, tested in match-kinds.test.ts.

import type { BestData, HistoryPoint } from "@/data/types";
import { ratingTitle } from "./rating-names";

/** Every list of that page. */
export type BestKind = keyof BestData["lists"];
/** The two lists that count points. Which points a player won in one match is not in the data. */
export type ServeKind = Extract<BestKind, "serve" | "receive">;
/** The lists that count matches or sets, so a match can belong to one. */
export type MatchKind = Exclude<BestKind, ServeKind>;

export const isServeKind = (kind: BestKind): kind is ServeKind => kind === "serve" || kind === "receive";

/** The set-rating and the points-rating. They count every match, so they are no kind of match. */
export type UnitKind = keyof BestData["units"];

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

/** Where who won each point is known (`fct_match_serve_points`). WTT has none from before 2025.
    Counted in December 2026: 89% of the WTT matches since then, 77% of the Bundesliga, all of the T.League. */
export const POINT_DATA =
  "Point breakdown data is available for most matches in the WTT (since 2025), the German Bundesliga (men) and the Japanese T.League.";

export const SERVE_NAMES: Readonly<Record<ServeKind, string>> = { serve: "Serving", receive: "Receiving" };

export const UNIT_NAMES: Readonly<Record<UnitKind, string>> = {
  sets: ratingTitle("sets"),
  points: ratingTitle("points"),
};

/** A list of win rates, or the set-rating or points-rating. */
export type ListKey = BestKind | UnitKind;

/** The lists in the address of that page (?list=finals), for the page itself and for links to it. */
export const LIST_ADDRESS: Readonly<Record<ListKey, string>> = {
  left_handers: "left-handers",
  penholders: "penholders",
  choppers: "defenders",
  chinese: "chinese-players",
  finals: "finals",
  deciders: "deciding-sets",
  deuce: "sets-at-deuce",
  serve: "serving",
  receive: "receiving",
  sets: "sets",
  points: "points",
};

/** A list with matches to show behind each line. */
export const isMatchKind = (kind: string): kind is MatchKind => kind in KIND_NAMES;

/** The ones that say who the opponent is. */
export const OPPONENT_KINDS = ["left_handers", "penholders", "choppers", "chinese"] as const;

const ALL_KINDS = Object.keys(KIND_NAMES) as MatchKind[];

export const isKind = (point: HistoryPoint, kind: MatchKind): boolean =>
  kind === "deuce" ? point.deuce !== undefined : (point.kinds?.includes(kind) ?? false);

/** The kinds of one match, in words. */
export const kindNames = (point: HistoryPoint): string[] =>
  ALL_KINDS.filter((kind) => isKind(point, kind)).map((kind) => KIND_NAMES[kind]);
