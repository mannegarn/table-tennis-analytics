// The lists: their words, and their place in the address (?list=finals).
//
// Who is on a list, and the fewest matches for it, comes from app/lib/best_against.py
// and app/lib/serve_points.py, who is strongest from app/lib/strongest.py,
// app/lib/matchup_ratings.py and app/lib/serve_ratings.py.

import type { BestRow } from "@/data/types";
import { readChoice, saveChoice } from "@/lib/address";
import { type BestKind, KIND_NAMES, SERVE_NAMES, UNIT_NAMES, type UnitKind } from "@/stats/match-kinds";
import { RATING_NAMES, ratingTitle } from "@/stats/rating-names";
import type { RatingPart } from "@/stats/rating-parts";

/** A list of win rates, or the set-rating or points-rating. */
export type ListKey = BestKind | UnitKind;

/** What every choice of the page has. */
interface ListName {
  key: ListKey;
  /** In the address. */
  address: string;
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

/** The match-rating, moved up or down by the results against these opponents. trust: how much the
    change is worth. It predicted later matches better against defenders. For the others the gain was
    small enough to be chance (tried on the newest fifth of the data, December 2026). */
const adjusted = (opponents: string, trust: string): ListText["strongest"] => ({
  intro: `The match-rating, adjusted for results against ${opponents}.`,
  note: `The small number is the change from the match-rating, and the ± shows how unsure it is. Winning more often than the win chances said moves a player up, and a strong opponent counts for more than a weak one. ${trust}`,
});

/** Opponents of one kind. */
const AGAINST: readonly ListText[] = [
  {
    key: "left_handers",
    address: "left-handers",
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
    strongest: adjusted(
      "left-handers",
      "Most changes are small and can be luck, so this list is close to the ranking on match-rating.",
    ),
  },
  {
    key: "penholders",
    address: "penholders",
    when: "Against penholders",
    own: "penholders",
    title: "Best against penholders",
    counted: "matches against penholders",
    other: "against shakehand players",
    mark: "the win rate against shakehand players",
    note: "Penholders hold the bat like a pen. There are few of them, so these win rates come from only a few matches. Those met most often are strong players, so a lower win rate than usual is normal.",
    differences: {
      better: "Better against penholders than shakehand players",
      worse: "Worse against penholders than shakehand players",
    },
    strongest: adjusted("penholders", "These changes come from only a few matches and can easily be luck."),
  },
  {
    key: "choppers",
    address: "defenders",
    when: "Against defenders",
    own: "defenders",
    title: "Best against defenders",
    counted: "matches against defenders",
    other: "against attackers",
    mark: "the win rate against attackers",
    note: "Defenders, also called choppers, return the ball with backspin from far behind the table. There are few of them, so these win rates come from only a few matches.",
    differences: { better: "Better against defenders than attackers", worse: "Worse against defenders than attackers" },
    strongest: adjusted(
      "defenders",
      "We tested it on later matches: here the change made the win chances better, so some players really are better or worse against defenders.",
    ),
  },
  {
    key: "chinese",
    address: "chinese-players",
    when: "Against Chinese players",
    own: "Chinese players",
    title: "Best against Chinese players",
    counted: "matches against Chinese players",
    other: "against all others",
    mark: "the win rate against all others",
    note: "Chinese players are stronger than most opponents, so nearly everyone wins less often against them.",
    differences: { better: "Smallest drop against Chinese players", worse: "Biggest drop against Chinese players" },
    strongest: adjusted("Chinese players", "Most changes can be luck. The biggest ones are more likely to be real."),
    drops: true,
  },
];

/** The average for players with the same chances. Other matches are no fair comparison: close
    matches pull everyone towards 50%, so the best players would always seem to drop. */
const expected = "expected";

const LUCK =
  "The expected win rate is what players with the same win chances would reach on average. A difference from it can easily be luck, so this list does not show who handles pressure best.";

/** The same is true for the ratings. On later matches all three were further off than a coin toss
    (tried on the newest fifth of the data, December 2026). */
const luckyRating = (what: string): string =>
  `This rating counts only ${what}. Beating a strong player raises it more than beating a weak one. It is mostly luck: we tested it on later matches, and its win chances were further off than a coin toss. The match-rating did better. The ± shows how unsure each rating is.`;

/** Where it matters most. */
const UNDER_PRESSURE: readonly ListText[] = [
  {
    key: "finals",
    address: "finals",
    when: "In finals",
    title: "Win rates in finals",
    counted: "finals of singles events",
    other: expected,
    mark: "the expected win rate",
    note: `Few players reach many finals, so these win rates come from only a few matches. ${LUCK}`,
    strongest: { intro: "The highest finals-rating. Mostly luck.", note: luckyRating("finals") },
  },
  {
    key: "deciders",
    address: "deciding-sets",
    when: "In deciding sets",
    title: "Win rates in deciding sets",
    counted: "matches that went to the last set",
    other: expected,
    mark: "the expected win rate",
    note: LUCK,
    strongest: {
      intro: "The highest deciding-set-rating. Mostly luck.",
      note: luckyRating("matches that went to the last set"),
    },
  },
  {
    key: "deuce",
    address: "sets-at-deuce",
    when: "At deuce",
    title: "Win rates at deuce",
    counted: "sets that reached 10–10",
    other: expected,
    mark: "the expected win rate",
    note: `This list counts sets, not matches. ${LUCK}`,
    unit: "sets",
    strongest: {
      intro: "The highest deuce-rating. Mostly luck.",
      note: luckyRating("sets that reached 10–10"),
    },
  },
];

const POINTS =
  "This list counts points, in matches with a record of every point: most WTT matches, and many in the German Bundesliga of the men and the Japanese T.League.";

/** The points-rating, moved up or down by the points of one kind. On later matches that said more
    than a rating from only these points (tried on the newest fifth of the data, December 2026). */
const pointRating = (name: string, what: string, better: string): ListText["strongest"] => ({
  intro: `The highest ${name}: the points-rating, adjusted for points ${what}.`,
  note: `The small number is the change from the points-rating, and the ± shows how unsure it is. A plus means ${better} than the player's level. The changes are small: a strong player is usually strong both when serving and when receiving. These ratings are closer together than match-ratings and cannot be compared with them.`,
});

/** Points won on the own serve, and on the serve of the opponent. */
const PER_POINT: readonly ListText[] = [
  {
    key: "serve",
    address: "serving",
    when: "When serving",
    title: "Best servers",
    counted: "points on their own serve",
    other: "when receiving",
    mark: "the rate when receiving",
    note: POINTS,
    unit: "points",
    gains: true,
    differences: { better: "Biggest gain when serving", worse: "Smallest gain when serving" },
    strongest: pointRating(RATING_NAMES.serve, "on their own serve", "a better serve"),
  },
  {
    key: "receive",
    address: "receiving",
    when: "When receiving",
    title: "Best at receiving",
    counted: "points on the serve of the opponent",
    other: "when serving",
    mark: "the rate when serving",
    note: `The one who serves wins more often, so nearly everyone has a lower rate here. ${POINTS}`,
    unit: "points",
    differences: { better: "Smallest drop when receiving", worse: "Biggest drop when receiving" },
    drops: true,
    strongest: pointRating(RATING_NAMES.receive, "when receiving", "better receiving"),
  },
];

/** Every match, but counted in sets or in points. */
const BY_UNIT: readonly UnitText[] = [
  {
    key: "sets",
    address: "sets",
    when: ratingTitle("sets"),
    title: "Highest set-rating",
    intro: "Counts the share of sets won, not only who won the match.",
    note: "A 3–0 win raises this rating more than a 3–2 win.",
  },
  {
    key: "points",
    address: "points",
    when: ratingTitle("points"),
    title: "Highest points-rating",
    intro: "Counts the share of points won, not only who won the match.",
    note: "A clear win raises this rating more than a close one. Even the best win only a little over half of all points, so these ratings are closer together than match-ratings. Points are not known for every match.",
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
  penholders: "opponents",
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
  (LISTS.find((list) => list.address === address) ?? FIRST).key;

export const listInAddress = (): ListKey => listOf(new URLSearchParams(location.search).get("list"));
export const saveList = (key: ListKey): void => saveChoice("list", listName(key).address, FIRST.address);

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
