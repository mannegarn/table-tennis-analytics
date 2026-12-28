// Which year the page opens with. Tested in usual-year.test.ts.

import type { YearsData } from "@/data/types";
import { GENDERS } from "@/stats/players";

/** Lines per list at first. A button shows the rest. */
export const SHORT = 5;

/** The newest year with a full page. In January, few players have enough matches for a win rate. */
export function usualYear(years: YearsData["years"]): string {
  const full = years.find((year) => GENDERS.every((gender) => year[gender].rates.length >= SHORT));
  return (full ?? years[0])?.year ?? "";
}
