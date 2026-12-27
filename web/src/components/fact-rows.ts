// Men's and women's lists of lines with a photo, a few words and one number. Used by the
// last 30 days and the records.

import type { Gender, RecentUpset } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDate, formatScore } from "@/lib/format";
import { h2hUrl } from "@/lib/links";
import { GENDER_LABEL, GENDERS } from "@/stats/players";
import { infoHint, infoPair } from "./info-panel";
import { avatar, nameWithFlag } from "./player-ui";
import "./fact-rows.css";

/** "beat Truls Möregårdh 4–1". \u2060 is an invisible joiner: it keeps "4–1" on one line. */
export const beat = (loser: string, score: string | null): string =>
  `beat ${loser} ${formatScore(score).replace("–", "\u2060–\u2060")}`.trim();

export interface Fact {
  player: RecentUpset["winner"];
  gender: Gender;
  /** The number on the right. */
  value?: string;
  /** Under the name. */
  line?: string;
  /** Small and grey, below that. */
  notes: string[];
}

/** Photo, name with the lines under it, and the number: the inside of one line. */
export function factParts({ player, gender, value, line, notes }: Fact): (HTMLElement | null)[] {
  return [
    avatar(player, gender, 44),
    el("span", { className: "fact-who" }, [
      nameWithFlag(player.name, player),
      line ? el("span", { className: "fact-line", text: line }) : null,
      ...notes.map((text) => el("small", { text })),
    ]),
    value ? el("strong", { className: "num", text: value }) : null,
  ];
}

/** One line that opens another page. */
export function factRow(fact: Fact, href: string, className = ""): HTMLElement {
  return el("a", { className: `fact-row ${className}`.trim(), attrs: { href } }, factParts(fact));
}

/** A win against the odds. It opens the two players side by side. */
export function upsetRow(upset: RecentUpset, gender: Gender, chance: string): HTMLElement {
  const { winner, loser, score, date, event } = upset;
  return factRow(
    {
      player: winner,
      gender,
      value: chance,
      line: beat(loser.name, score),
      notes: [`${formatDate(date)}, ${event}`],
    },
    h2hUrl(winner.player_sk, loser.player_sk),
  );
}

/** Men and women side by side, one line per item. With genders, only those. */
export function genderLists<T>(
  pick: (gender: Gender) => T[],
  row: (item: T, gender: Gender) => HTMLElement,
  empty: string,
  genders: readonly Gender[] = GENDERS,
): HTMLElement {
  return infoPair(
    genders.map((gender) => {
      const items = pick(gender);
      return el("div", {}, [
        el("h3", { text: GENDER_LABEL[gender] }),
        items.length > 0
          ? el(
              "ol",
              { className: "link-list" },
              items.map((item) => el("li", {}, [row(item, gender)])),
            )
          : infoHint(empty),
      ]);
    }),
  );
}
