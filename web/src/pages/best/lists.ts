// The seven lists: their words, and their place in the address (?list=finals&show=women).
//
// Who is on a list, and the fewest matches for it, comes from app/lib/best_against.py.

import type { BestData, Gender } from "@/data/types";

export type ListKey = keyof BestData["lists"];

interface ListText {
  key: ListKey;
  /** In the address. */
  address: string;
  /** On the button. */
  label: string;
  /** Of the page. */
  title: string;
  /** After "Players with 30 or more". */
  counted: string;
  /** The win rate to compare with, e.g. "87.4% against right-handers". */
  other: (rate: string) => string;
  /** After "The line in each bar is". */
  mark: string;
  /** What a visitor may need to know to read the list. */
  note: string;
}

/** Opponents of one kind. */
export const AGAINST: readonly ListText[] = [
  {
    key: "left_handers",
    address: "left-handers",
    label: "Left-handers",
    title: "Best against left-handers",
    counted: "matches against left-handers",
    other: (rate) => `${rate} against right-handers`,
    mark: "the win rate against right-handers",
    note: "",
  },
  {
    key: "penholders",
    address: "penholders",
    label: "Penholders",
    title: "Best against penholders",
    counted: "matches against penholders",
    other: (rate) => `${rate} against shakehand players`,
    mark: "the win rate against shakehand players",
    note: "Penholders hold the bat like a pen. There are few of them, so these records are short. Those met most often are strong players, so a lower win rate than usual is normal.",
  },
  {
    key: "choppers",
    address: "defenders",
    label: "Defenders",
    title: "Best against defenders",
    counted: "matches against defenders",
    other: (rate) => `${rate} against attackers`,
    mark: "the win rate against attackers",
    note: "Defenders, also called choppers, return the ball with backspin from far behind the table. There are few of them, so these records are short.",
  },
  {
    key: "chinese",
    address: "chinese-players",
    label: "Chinese players",
    title: "Best against Chinese players",
    counted: "matches against Chinese players",
    other: (rate) => `${rate} against all others`,
    mark: "the win rate against all others",
    note: "Chinese players themselves are left out. They are stronger than most opponents, so nearly everyone wins less often against them.",
  },
];

/** The average for players with the same chances. Other matches are no fair comparison: close
    matches pull everyone towards 50%, so the best players would always seem to drop. */
const expected = (rate: string): string => `${rate} expected`;

const LUCK =
  "Expected is the average for players with the same win chances before these matches. A difference from it can easily be luck, so this is not a ranking of who handles pressure best.";

/** Where it matters most. */
export const UNDER_PRESSURE: readonly ListText[] = [
  {
    key: "finals",
    address: "finals",
    label: "Finals",
    title: "Win rates in finals",
    counted: "finals of singles events",
    other: expected,
    mark: "the expected win rate",
    note: `Few players reach many finals, so these records are short. ${LUCK}`,
  },
  {
    key: "deciders",
    address: "deciding-sets",
    label: "Deciding sets",
    title: "Win rates in deciding sets",
    counted: "matches that went to the last set",
    other: expected,
    mark: "the expected win rate",
    note: LUCK,
  },
  {
    key: "deuce",
    address: "sets-at-deuce",
    label: "Sets at deuce",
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

export interface View {
  list: ListKey;
  /** On a small screen, where one of the two is shown. */
  show: Gender;
}

/** Address bar query, without "?". Empty for the list the page starts with. */
export function viewToQuery({ list, show }: View): string {
  const query = new URLSearchParams();
  if (list !== FIRST.key) query.set("list", listText(list).address);
  if (show !== "men") query.set("show", show);
  return query.toString();
}

/** Anything unknown in the address is ignored. */
export function viewFromQuery(search: string): View {
  const query = new URLSearchParams(search);
  const found = LISTS.find((list) => list.address === query.get("list"));
  return { list: (found ?? FIRST).key, show: query.get("show") === "women" ? "women" : "men" };
}
