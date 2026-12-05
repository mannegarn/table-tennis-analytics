// Pure helpers for the surprise list (surprises.json). Tested in surprises.test.ts.

import type { Gender, SurpriseRow, SurprisesData } from "./types";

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

/** Find any listed pair by its two player IDs. */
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
