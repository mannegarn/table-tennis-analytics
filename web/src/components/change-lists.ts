// The tabs Risers and Fallers: whose rating rose and fell the most in a period. They come as a pair, so no
// page can have one without the other (src/structure.test.ts checks that no page makes its own).

import type { Gender } from "@/data/types";
import { biggestDrops, biggestRises, type ChangeOf, type Rated } from "@/stats/player-lists";
import { factLines, roundedChange } from "./fact-rows";
import type { PageList } from "./list-tabs";

interface ChangeLists<T> {
  /** After "Whose rating rose the most", e.g. "in 2025". */
  when: string;
  /** Everyone with a change, in any order. */
  pick: (gender: Gender) => readonly T[];
  playersOf: (item: T) => string;
  change: ChangeOf<T>;
  row: (item: T, gender: Gender, place?: number) => HTMLElement;
  /** Who counts. */
  hint: string;
  empty: string;
}

export function changeLists<T>({ when, pick, playersOf, change, row, hint, empty }: ChangeLists<T>): PageList[] {
  const shared = {
    of: ["player", "players"] as const,
    plainIntro: true,
    explained: "ratings" as const,
    hints: [hint],
    playersOf,
    row,
    empty,
  };
  return [
    factLines({
      ...shared,
      id: "risers",
      tab: "Risers",
      intro: `Whose rating rose the most ${when}.`,
      order: "biggest rise first",
      pick: (gender) => biggestRises(pick(gender), change),
    }),
    factLines({
      ...shared,
      id: "fallers",
      tab: "Fallers",
      intro: `Whose rating fell the most ${when}.`,
      order: "biggest drop first",
      pick: (gender) => biggestDrops(pick(gender), change),
    }),
  ];
}

/** For players with a rating before and after the period. */
export const BEFORE_AND_AFTER: ChangeOf<Rated<object>> = {
  exact: ({ before, after }) => after - before,
  shown: roundedChange,
};
