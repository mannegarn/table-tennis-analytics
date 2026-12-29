// Which year the page opens with. Tested in usual-year.test.ts.

import type { YearsData } from "@/data/types";
import { GENDERS } from "@/stats/players";

/** Players on a list that is worth opening the page with. */
const ENOUGH = 10;

/** The newest year with a full page. In January, few players have enough matches yet. */
export function usualYear(years: YearsData["years"]): string {
  const full = years.find((year) => GENDERS.every((gender) => year[gender].players.length >= ENOUGH));
  return (full ?? years[0])?.year ?? "";
}
