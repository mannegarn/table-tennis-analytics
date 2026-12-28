// A men's and a women's list inside one panel, that slide with Both / Men / Women in the top bar.

import type { Gender } from "@/data/types";
import { factList } from "./fact-rows";
import { type GenderSwitch, innerPanel } from "./gender-columns";

/** Any content for the men and the women, each under its own small heading. */
export function slidingPair(columns: GenderSwitch, content: (gender: Gender) => HTMLElement): HTMLElement {
  const panel = (gender: Gender) => innerPanel(gender, content(gender));
  return columns.add({ men: panel("men"), women: panel("women") }).element;
}

/** One line per item. empty is said when there are none. */
export function slidingLists<T>(
  columns: GenderSwitch,
  pick: (gender: Gender) => T[],
  row: (item: T, gender: Gender) => HTMLElement,
  empty: string,
): HTMLElement {
  return slidingPair(columns, (gender) => factList(pick(gender), (item) => row(item, gender), empty));
}
