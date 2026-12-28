// The seven lists: their words, and their place in the address (?list=finals).
//
// Who is on a list, and the fewest matches for it, comes from app/lib/best_against.py.

import type { BestRow } from "@/data/types";
import { readChoice, saveChoice } from "@/lib/address";
import type { MatchKind } from "@/stats/match-kinds";

export type ListKey = MatchKind;

interface ListText {
  key: ListKey;
  /** In the address. */
  address: string;
  /** In the pop-up, under the name. */
  when: string;
  /** Players of this kind can be on the list themselves. In "Hide left-handers". */
  own?: string;
  /** Of the page. */
  title: string;
  /** After "Players with 30 or more". */
  counted: string;
  /** After the win rate to compare with, e.g. "87.4% against right-handers". */
  other: string;
  /** After "The line in each bar is". */
  mark: string;
  /** What a visitor may need to know to read the list. */
  note: string;
  /** Title of the second list: the differences between the two win rates. */
  difference?: string;
  /** Nearly everyone does worse, so that list has those too. Without it, only who does better. */
  drops?: boolean;
}

/** Opponents of one kind. */
export const AGAINST: readonly ListText[] = [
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
    difference: "Better against left-handers than right-handers",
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
    difference: "Better against penholders than shakehand players",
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
    difference: "Better against defenders than attackers",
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
    difference: "Smallest drop against Chinese players",
    drops: true,
  },
];

/** The average for players with the same chances. Other matches are no fair comparison: close
    matches pull everyone towards 50%, so the best players would always seem to drop. */
const expected = "expected";

const LUCK =
  "The expected win rate is what players with the same win chances would reach on average. A difference from it can easily be luck, so this list does not show who handles pressure best.";

/** Where it matters most. */
export const UNDER_PRESSURE: readonly ListText[] = [
  {
    key: "finals",
    address: "finals",
    when: "In finals",
    title: "Win rates in finals",
    counted: "finals of singles events",
    other: expected,
    mark: "the expected win rate",
    note: `Few players reach many finals, so these win rates come from only a few matches. ${LUCK}`,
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
  },
];

const LISTS = [...AGAINST, ...UNDER_PRESSURE];
const [FIRST] = AGAINST as [ListText];

export const listText = (key: ListKey): ListText => LISTS.find((list) => list.key === key) ?? FIRST;

/** The list with this name in the address. The first one for anything unknown. */
export const listOf = (address: string | null): ListKey =>
  (LISTS.find((list) => list.address === address) ?? FIRST).key;

export const listInAddress = (): ListKey => listOf(new URLSearchParams(location.search).get("list"));
export const saveList = (key: ListKey): void => saveChoice("list", listText(key).address, FIRST.address);

/** How many players of each list show. */
export const TOPS = ["10", "20", "50", "all"] as const;
export type Top = (typeof TOPS)[number];
export const topInAddress = (): Top => readChoice("top", TOPS, "10");
export const saveTop = (top: Top): void => saveChoice("top", top, "10");

/** Chinese players meet each other all the time. The first question is who else can beat them. */
const usualOwn = (key: ListKey): "show" | "hide" => (key === "chinese" ? "hide" : "show");
/** Left-handers on the list against left-handers, and so on. */
export const hidesOwn = (key: ListKey): boolean => readChoice("own", ["show", "hide"], usualOwn(key)) === "hide";
/** For another list: that one starts with what is usual for it. */
export const forgetOwn = (): void => saveChoice("own", "", "");
export const saveOwn = (key: ListKey, hide: boolean): void => saveChoice("own", hide ? "hide" : "show", usualOwn(key));

/** In percentage points, with one decimal like the win rates themselves. */
export const differenceOf = ({ rate, other_rate }: BestRow): number => Math.round((rate - other_rate) * 10) / 10;

/**
 * The players with the biggest difference first. fewest: matches needed against the others too, or
 * the difference could come from there.
 */
export function byDifference(rows: readonly BestRow[], fewest: number, drops = false): BestRow[] {
  return rows
    .filter((row) => row.other_played >= fewest && (drops || differenceOf(row) > 0))
    .sort((a, b) => differenceOf(b) - differenceOf(a) || b.played - a.played);
}

/** The players that show, and how many there are to choose from. */
export function shownRows(rows: readonly BestRow[], top: Top, hideOwn: boolean): { rows: BestRow[]; of: number } {
  const all = rows.filter((row) => !(hideOwn && row.own_group));
  return { rows: top === "all" ? all : all.slice(0, Number(top)), of: all.length };
}
