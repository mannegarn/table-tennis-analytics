// The three lists of match-ups on the head to head page, made from surprises.json: the most
// played, the most surprising and the most one-sided pairs. Tested in surprises.test.ts.

import type { SurpriseRow } from "@/data/types";

/** The most played pairs first: they are the best known players. */
export const MATCH_UP_LISTS = ["played", "surprising", "one-sided"] as const;
export type MatchUpList = (typeof MATCH_UP_LISTS)[number];

/** A pair on one of the lists. Player A stands first. */
export interface MatchUp
  extends Pick<
    SurpriseRow,
    "a_sk" | "a_name" | "b_sk" | "b_name" | "meetings" | "wins_a" | "wins_b" | "expected_a" | "expected_b"
  > {
  last_meeting: string | null;
  /**
   * The chance of a record like this or more one-sided. On the surprising list it is worked out from the
   * ratings, on the one-sided list as if both players were equally good. The played list has none.
   */
  chance: number | null;
}

/** Same key for a pair whichever player comes first. */
function pairKey(skA: string, skB: string): string {
  return skA < skB ? `${skA}|${skB}` : `${skB}|${skA}`;
}

/**
 * Chance of winning at least `wins` out of `total` matches if each match were
 * a 50/50 coin flip: sum_{k=wins..total} C(total, k) / 2^total.
 */
export function fairCoinChance(wins: number, total: number): number {
  if (total <= 0 || wins <= 0) return 1;
  if (wins > total) return 0;
  let dist = [1];
  for (let match = 0; match < total; match++) {
    const next = new Array<number>(dist.length + 1).fill(0);
    for (let k = 0; k < dist.length; k++) {
      const half = dist[k]! * 0.5;
      next[k]! += half;
      next[k + 1]! += half;
    }
    dist = next;
  }
  let tail = 0;
  for (let k = wins; k <= total; k++) tail += dist[k]!;
  return Math.min(tail, 1);
}

function compareText(a: string, b: string): number {
  return a < b ? -1 : a > b ? 1 : 0;
}

/** The newest last meeting first, then an order that is always the same. */
function newestFirst(a: MatchUp, b: MatchUp): number {
  return (
    compareText(b.last_meeting ?? "", a.last_meeting ?? "") ||
    compareText(pairKey(a.a_sk, a.b_sk), pairKey(b.a_sk, b.b_sk))
  );
}

/** The player with more wins as player A. With as many wins each, the order stays. */
function winnerFirst(row: SurpriseRow): Omit<MatchUp, "chance"> {
  const { a_sk, a_name, b_sk, b_name, meetings, wins_a, wins_b, expected_a, expected_b, last_meeting } = row;
  if (wins_a >= wins_b) {
    return { a_sk, a_name, b_sk, b_name, meetings, wins_a, wins_b, expected_a, expected_b, last_meeting };
  }
  return {
    a_sk: b_sk,
    a_name: b_name,
    b_sk: a_sk,
    b_name: a_name,
    meetings,
    wins_a: wins_b,
    wins_b: wins_a,
    expected_a: expected_b,
    expected_b: expected_a,
    last_meeting,
  };
}

/**
 * The least likely record between two equal players first, so 14–3 stands above 7–0.
 * Ties: the higher win rate, then more matches.
 */
function oneSided(rows: SurpriseRow[]): MatchUp[] {
  const rate = ({ wins_a, meetings }: MatchUp): number => (meetings > 0 ? wins_a / meetings : 0);
  return rows
    .map((row) => {
      const pair = winnerFirst(row);
      return { ...pair, chance: fairCoinChance(pair.wins_a, pair.meetings) };
    })
    .sort((a, b) => a.chance - b.chance || rate(b) - rate(a) || b.meetings - a.meetings || newestFirst(a, b));
}

function mostPlayed(rows: SurpriseRow[]): MatchUp[] {
  return rows
    .map((row) => ({ ...winnerFirst(row), chance: null }))
    .sort((a, b) => b.meetings - a.meetings || newestFirst(a, b));
}

/** The pairs of the men or the women in the order of a list, number one first. */
export function matchUps(list: MatchUpList, rows: SurpriseRow[]): MatchUp[] {
  // Surprises come in the right order, with the player who did better than expected first.
  if (list === "surprising") return rows;
  return list === "one-sided" ? oneSided(rows) : mostPlayed(rows);
}

export interface ListPlace {
  list: MatchUpList;
  /** 1 is the top of the list. */
  place: number;
}

/** The lists where these two are in the first `top`, whichever player comes first. */
export function listPlaces(rows: SurpriseRow[], skA: string, skB: string, top: number): ListPlace[] {
  const key = pairKey(skA, skB);
  return MATCH_UP_LISTS.flatMap((list) => {
    const index = matchUps(list, rows).findIndex((pair) => pairKey(pair.a_sk, pair.b_sk) === key);
    return index >= 0 && index < top ? [{ list, place: index + 1 }] : [];
  });
}

/**
 * How rare a record is, in words: "about 1 in 52" for rare ones, a percentage
 * once it is more common than 1 in 10.
 */
export function chanceText(chance: number): string {
  // surprises.json keeps 6 decimals, so anything rarer than that arrives as 0.
  if (chance < 1e-6) return "less than 1 in a million";
  // Never "100%": the record was not certain, only very likely.
  if (chance >= 0.1) return `a ${Math.min(Math.round(chance * 100), 99)}% chance`;
  return `about 1 in ${Math.round(1 / chance).toLocaleString("en-GB")}`;
}
