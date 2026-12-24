// Pure helpers for the match-up lists (surprises.json). Tested in surprises.test.ts.

import type { Gender, SurpriseRow, SurprisesData } from "@/data/types";

/** Same key for a pair whichever player comes first. */
export function pairKey(skA: string, skB: string): string {
  return skA < skB ? `${skA}|${skB}` : `${skB}|${skA}`;
}

export interface SurpriseEntry {
  row: SurpriseRow;
  gender: Gender;
  /** How many pairs are on that gender's list. */
  listSize: number;
}

/**
 * One pair ranked by dominance (50/50 coin-flip chance). Player A is always
 * the player with at least as many wins (`wins_a >= wins_b`).
 */
export interface DominantRow {
  /** 1 is the most one-sided record on that gender's list. */
  rank: number;
  a_sk: string;
  a_name: string;
  b_sk: string;
  b_name: string;
  meetings: number;
  wins_a: number;
  wins_b: number;
  expected_a: number;
  expected_b: number;
  /** Chance of a record at least this one-sided if every match were 50/50. */
  fairChance: number;
  last_meeting: string | null;
}

export interface DominantEntry {
  row: DominantRow;
  gender: Gender;
  /** How many pairs are on that gender's list. */
  listSize: number;
}

/** Find any listed pair on the surprise list by its two player IDs. */
export function indexSurprises(data: SurprisesData): Map<string, SurpriseEntry> {
  const index = new Map<string, SurpriseEntry>();
  for (const gender of ["men", "women"] as const) {
    const rows = data[gender];
    for (const row of rows) {
      index.set(pairKey(row.a_sk, row.b_sk), { row, gender, listSize: rows.length });
    }
  }
  return index;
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

/**
 * Rank a gender's pairs by dominance, putting the player with more wins first.
 * Rarest 50/50 chance first; ties break by win rate, meetings, newest meeting,
 * and pair key.
 */
export function dominantRows(rows: SurpriseRow[]): DominantRow[] {
  const oriented = rows.map((row): Omit<DominantRow, "rank"> => {
    const flip = row.wins_b > row.wins_a;
    const winsA = flip ? row.wins_b : row.wins_a;
    const winsB = flip ? row.wins_a : row.wins_b;
    return {
      a_sk: flip ? row.b_sk : row.a_sk,
      a_name: flip ? row.b_name : row.a_name,
      b_sk: flip ? row.a_sk : row.b_sk,
      b_name: flip ? row.a_name : row.b_name,
      meetings: row.meetings,
      wins_a: winsA,
      wins_b: winsB,
      expected_a: flip ? row.expected_b : row.expected_a,
      expected_b: flip ? row.expected_a : row.expected_b,
      fairChance: fairCoinChance(winsA, winsA + winsB),
      last_meeting: row.last_meeting,
    };
  });

  oriented.sort((a, b) => {
    if (a.fairChance !== b.fairChance) return a.fairChance - b.fairChance;
    const totalA = a.wins_a + a.wins_b;
    const totalB = b.wins_a + b.wins_b;
    const rateA = totalA > 0 ? a.wins_a / totalA : 0;
    const rateB = totalB > 0 ? b.wins_a / totalB : 0;
    if (rateA !== rateB) return rateB - rateA;
    if (a.meetings !== b.meetings) return b.meetings - a.meetings;
    const dateOrder = compareText(b.last_meeting ?? "", a.last_meeting ?? "");
    if (dateOrder !== 0) return dateOrder;
    return compareText(pairKey(a.a_sk, a.b_sk), pairKey(b.a_sk, b.b_sk));
  });

  return oriented.map((row, index) => ({ ...row, rank: index + 1 }));
}

/** Find any listed pair on the dominant list by its two player IDs. */
export function indexDominant(data: SurprisesData): Map<string, DominantEntry> {
  const index = new Map<string, DominantEntry>();
  for (const gender of ["men", "women"] as const) {
    const rows = dominantRows(data[gender]);
    for (const row of rows) {
      index.set(pairKey(row.a_sk, row.b_sk), { row, gender, listSize: rows.length });
    }
  }
  return index;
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
