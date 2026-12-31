// The lists: their words, and their place in the address (?list=finals).
//
// Who is on a list, and the fewest matches for it, comes from app/lib/best_against.py
// and app/lib/serve_points.py, who is strongest from app/lib/strongest.py,
// app/lib/matchup_ratings.py and app/lib/serve_ratings.py.

import type { BestRow } from "@/data/types";
import { readChoice, saveChoice } from "@/lib/address";
import {
  type BestKind,
  KIND_NAMES,
  LIST_ADDRESS,
  type ListKey,
  POINT_DATA,
  SERVE_NAMES,
  UNIT_NAMES,
  type UnitKind,
} from "@/stats/match-kinds";
import { RATING_NAMES, ratingTitle, typeOf } from "@/stats/rating-names";
import type { RatingPart } from "@/stats/rating-parts";

export type { ListKey };

/** What every choice of the page has. */
interface ListName {
  key: ListKey;
  /** In the pop-up, under the name. */
  when: string;
  /** Of the page. */
  title: string;
}

/** A list of win rates, with up to three tabs. */
interface ListText extends ListName {
  key: BestKind;
  /** Players of this kind can be on the list themselves. In "Hide left-handers". */
  own?: string;
  /** After "Players with 30 or more". */
  counted: string;
  /** After the win rate to compare with, e.g. "87.4% against right-handers". */
  other: string;
  /** After "The line in each bar is". */
  mark: string;
  /** What a visitor may need to know to read the list. */
  note: string;
  /** What is counted, if not matches. */
  unit?: "sets" | "points";
  /** Titles of the lists of differences between the two win rates: who does better, and who does worse. */
  differences?: { better: string; worse: string };
  /** Nearly everyone does worse, so the list "Better" starts with who drops least. */
  drops?: boolean;
  /** The other way round: everyone does better. */
  gains?: boolean;
  /** For the tab with the ratings: what it is, and what a visitor needs to know. */
  strongest?: { intro: string; note: string };
}

/** The set-rating or the points-rating: one list. */
interface UnitText extends ListName {
  key: UnitKind;
  intro: string;
  note: string;
}

/** The rating by only the matches against these opponents (app/lib/matchup_ratings.py, ADR 0040).
    Finals have the same kind of rating. */
const onlyAgainst = (opponents: string, extra = ""): ListText["strongest"] => ({
  intro: `${typeOf("opponent")}: only matches against ${opponents}.`,
  note: `Worked out from these matches alone, by how strong each opponent was. An adjusted match-rating would mostly repeat the Ratings page. All matches count the same, old or new, so it shows who has done best, not who would win today. The ± shows how uncertain each rating is.${extra}`,
});

/** Opponents of one kind. */
const AGAINST: readonly ListText[] = [
  {
    key: "left_handers",
    when: "Against left-handers",
    own: "left-handers",
    title: "Best against left-handers",
    counted: "matches against left-handers",
    other: "against right-handers",
    mark: "the win rate against right-handers",
    note: "",
    differences: {
      better: "Better against left-handers than right-handers",
      worse: "Worse against left-handers than right-handers",
    },
    strongest: onlyAgainst("left-handers"),
  },
  {
    key: "choppers",
    when: "Against defenders",
    own: "defenders",
    title: "Best against defenders",
    counted: "matches against defenders",
    other: "against attackers",
    mark: "the win rate against attackers",
    note: "Defenders, also called choppers, return the ball with backspin from far behind the table. There are few of them, so these win rates come from only a few matches.",
    differences: { better: "Better against defenders than attackers", worse: "Worse against defenders than attackers" },
    strongest: onlyAgainst("defenders", " Most players have met only a few defenders, so it is large here."),
  },
  {
    key: "chinese",
    when: "Against Chinese players",
    own: "Chinese players",
    title: "Best against Chinese players",
    counted: "matches against Chinese players",
    other: "against all others",
    mark: "the win rate against all others",
    note: "Chinese players are stronger than most opponents, so nearly everyone wins less often against them.",
    differences: { better: "Smallest drop against Chinese players", worse: "Biggest drop against Chinese players" },
    strongest: onlyAgainst("Chinese players"),
    drops: true,
  },
];

/** The average for players with the same chances. Other matches are no fair comparison: close
    matches pull everyone towards 50%, so the best players would always seem to drop. */
const expected = "expected";

const LUCK =
  "The expected win rate is the average for players with the same win chances. A difference from it can easily be luck.";

/** The same is true for these two ratings. On later matches both were further off than a coin toss
    (tried on the newest fifth of the data, December 2026). */
const luckyRating = (what: string): string =>
  `Worked out from ${what} alone. It leaves out the match-ratings of the opponents: only close matches get this far, so with them strong players would look weak. Mostly luck: on later matches its win chances were further off than a coin toss, and the match-rating did better. The ± shows how uncertain each rating is.`;

/** Where it matters most. */
const UNDER_PRESSURE: readonly ListText[] = [
  {
    key: "finals",
    when: "In finals",
    title: "Win rates in finals",
    counted: "finals of singles events",
    other: expected,
    mark: "the expected win rate",
    note: `Few players reach many finals, so these win rates come from only a few matches. ${LUCK}`,
    // Tried on the newest 155 finals, December 2026: log loss 0.684, a coin toss 0.693, the match-rating 0.591.
    strongest: {
      intro: `${typeOf("finals")}: only finals. Mostly luck.`,
      note: "Worked out from finals alone, by how strong each opponent was. All finals count the same, old or new. Mostly luck: on later finals its win chances were hardly better than a coin toss, and the match-rating did better. The ± shows how uncertain each rating is.",
    },
  },
  {
    key: "deciders",
    when: "In deciding sets",
    title: "Win rates in deciding sets",
    counted: "matches that went to the last set",
    other: expected,
    mark: "the expected win rate",
    note: LUCK,
    strongest: {
      intro: `${typeOf("deciders")}: only matches that went to the last set. Mostly luck.`,
      note: luckyRating("matches that went to the last set"),
    },
  },
  {
    key: "deuce",
    when: "At deuce",
    title: "Win rates at deuce",
    counted: "sets that reached 10–10",
    other: expected,
    mark: "the expected win rate",
    note: `This list counts sets, not matches. ${LUCK}`,
    unit: "sets",
    strongest: {
      intro: `${typeOf("deuce")}: only sets that reached 10–10. Mostly luck.`,
      note: luckyRating("sets that reached 10–10"),
    },
  },
];

/** The points-rating, moved up or down by the points of one kind. On later matches that said more
    than a rating from only these points (tried on the newest fifth of the data, December 2026). */
const pointRating = (kind: "serve" | "receive", what: string, better: string): ListText["strongest"] => ({
  intro: `${typeOf(kind)}: the points-rating, changed by the points ${what}.`,
  note: `The ${RATING_NAMES[kind]} starts from the points-rating and moves up or down with the points ${what}. Adjusted, because on later matches this said more than a rating from only these points. The small number is the change, with its ±. A plus means ${better} than the player's level. These ratings cannot be compared with match-ratings.`,
});

/** Points won on the own serve, and on the serve of the opponent. */
const PER_POINT: readonly ListText[] = [
  {
    key: "serve",
    when: "When serving",
    title: "Best servers",
    counted: "points on their own serve",
    other: "when receiving",
    mark: "the rate when receiving",
    note: POINT_DATA,
    unit: "points",
    gains: true,
    differences: { better: "Biggest gain when serving", worse: "Smallest gain when serving" },
    strongest: pointRating("serve", "on their own serve", "a better serve"),
  },
  {
    key: "receive",
    when: "When receiving",
    title: "Best at receiving",
    counted: "points on the serve of the opponent",
    other: "when serving",
    mark: "the rate when serving",
    note: `The player who serves wins more points, so the rates here are lower. ${POINT_DATA}`,
    unit: "points",
    differences: { better: "Smallest drop when receiving", worse: "Biggest drop when receiving" },
    drops: true,
    strongest: pointRating("receive", "when receiving", "better receiving"),
  },
];

/** Every match, but counted in sets or in points. */
const BY_UNIT: readonly UnitText[] = [
  {
    key: "sets",
    when: ratingTitle("sets"),
    title: "Highest set-rating",
    intro: `${typeOf("sets")}: the share of sets won, not only who won the match.`,
    note: "A 3–0 win counts for more than a 3–2 win, which can even lower the rating.",
  },
  {
    key: "points",
    when: ratingTitle("points"),
    title: "Highest points-rating",
    intro: `${typeOf("points")}: the share of points won, not only who won the match.`,
    note: "A clear win raises this rating more than a close one. Even the best win only about 55 to 60% of their points, so these ratings are closer together than match-ratings. Points are not known for every match.",
  },
];

export interface ListGroup {
  label: string;
  lists: readonly (ListText | UnitText)[];
}

/** The choices of the page, in this order. */
export const LIST_GROUPS: readonly ListGroup[] = [
  { label: "Against", lists: AGAINST },
  { label: "Under pressure", lists: UNDER_PRESSURE },
  { label: "Per point", lists: PER_POINT },
  { label: "Ratings", lists: BY_UNIT },
];

/** The part of the page "How the ratings work" that explains each list. */
const EXPLAINED: Readonly<Record<ListKey, RatingPart>> = {
  left_handers: "opponents",
  choppers: "opponents",
  chinese: "opponents",
  finals: "pressure",
  deciders: "pressure",
  deuce: "pressure",
  serve: "serve-rating",
  receive: "receive-rating",
  sets: "set-rating",
  points: "points-rating",
};
export const explainedBy = (key: ListKey): RatingPart => EXPLAINED[key];

/** On the buttons. */
export const BUTTON_NAMES: Readonly<Record<ListKey, string>> = { ...KIND_NAMES, ...SERVE_NAMES, ...UNIT_NAMES };

const RATES: readonly ListText[] = [...AGAINST, ...UNDER_PRESSURE, ...PER_POINT];
const LISTS: readonly ListName[] = [...RATES, ...BY_UNIT];
const [FIRST] = AGAINST as [ListText];

const listName = (key: ListKey): ListName => LISTS.find((list) => list.key === key) ?? FIRST;
export const listTitle = (key: ListKey): string => listName(key).title;
export const listText = (key: BestKind): ListText => RATES.find((list) => list.key === key) ?? FIRST;
/** The words of the set-rating or the points-rating. Undefined for a list of win rates. */
export const unitText = (key: ListKey): UnitText | undefined => BY_UNIT.find((list) => list.key === key);
export const isUnitKind = (key: ListKey): key is UnitKind => key in UNIT_NAMES;

/** The list with this name in the address. The first one for anything unknown. */
export const listOf = (address: string | null): ListKey =>
  (LISTS.find(({ key }) => LIST_ADDRESS[key] === address) ?? FIRST).key;

export const listInAddress = (): ListKey => listOf(new URLSearchParams(location.search).get("list"));
export const saveList = (key: ListKey): void => saveChoice("list", LIST_ADDRESS[key], LIST_ADDRESS[FIRST.key]);

/** Chinese players meet each other all the time. The first question is who else can beat them. */
const usualOwn = (key: ListKey): "show" | "hide" => (key === "chinese" ? "hide" : "show");
/** Left-handers on the list against left-handers, and so on. */
export const hidesOwn = (key: ListKey): boolean => readChoice("own", ["show", "hide"], usualOwn(key)) === "hide";
/** For another list: that one starts with what is usual for it. */
export const forgetOwn = (): void => saveChoice("own", "", "");
export const saveOwn = (key: ListKey, hide: boolean): void => saveChoice("own", hide ? "hide" : "show", usualOwn(key));

/** A line of the tab "Strongest". */
export type RatedRow = BestRow & { rating: number };

/** In percentage points, with one decimal like the win rates themselves. */
export const differenceOf = ({ rate, other_rate }: BestRow): number => Math.round((rate - other_rate) * 10) / 10;

/**
 * Who does better, the biggest difference first, or who does worse, the biggest drop first. fewest: matches
 * needed against the others too, or the difference could come from there. If everyone does better, or nearly
 * everyone worse, both lists have all of them, from the other end.
 */
export function byDifference(
  rows: readonly BestRow[],
  fewest: number,
  side: "better" | "worse",
  all: boolean,
): BestRow[] {
  const sign = side === "better" ? 1 : -1;
  return rows
    .filter((row) => row.other_played >= fewest && (all || differenceOf(row) * sign > 0))
    .sort((a, b) => sign * (differenceOf(b) - differenceOf(a)) || b.played - a.played);
}

/** The highest rating first. Without ratings the list is empty, and the page leaves the tab out. */
export function byStrength(rows: readonly BestRow[]): RatedRow[] {
  return rows
    .filter((row): row is RatedRow => row.rating !== undefined)
    .sort((a, b) => b.rating - a.rating || b.played - a.played);
}

/** Without the players of the group itself, such as left-handers on the list against left-handers. */
export const withoutOwn = <T extends BestRow>(rows: readonly T[], hide: boolean): readonly T[] =>
  hide ? rows.filter((row) => !row.own_group) : rows;
