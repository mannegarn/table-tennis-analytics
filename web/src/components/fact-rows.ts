// Men's and women's lists of lines with a photo, a few words and one number.

import type { Gender, RecentRise, RecentUpset } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDate, formatScore, formatWhole } from "@/lib/format";
import { h2hUrl } from "@/lib/links";
import { infoHint } from "./info-panel";
import { avatar, flagInList, nameWithFlag } from "./player-ui";
import "./fact-rows.css";

/** "beat Truls Möregårdh 4–1". \u2060 is an invisible joiner: it keeps "4–1" on one line. */
export const beat = (loser: string, score: string | null): string =>
  `beat ${loser} ${formatScore(score).replace("–", "\u2060–\u2060")}`.trim();

export const PHOTO_SIZE = 44;

/** Below a win chance, which is a bare percentage without it. */
export const CHANCE_NOTE = "chance before";

export interface Fact {
  player: RecentUpset["winner"];
  gender: Gender;
  /** The number on the right. */
  value?: string;
  /** Small, below the number: what it is. */
  valueNote?: string;
  /** Under the name. */
  line?: string | Node;
  /** Small and grey, below that. */
  notes: (string | Node)[];
  /** Instead of the usual ones, e.g. a photo that is a button. */
  photo?: HTMLElement;
  name?: HTMLElement;
}

/** Text, or a link in its place. */
const words = (tag: "span" | "small", className: string, content: string | Node): HTMLElement =>
  typeof content === "string" ? el(tag, { className, text: content }) : el(tag, { className }, [content]);

/** Photo, name with the lines under it, and the number: the inside of one line. */
export function factParts({
  player,
  gender,
  value,
  valueNote,
  line,
  notes,
  photo,
  name,
}: Fact): (HTMLElement | null)[] {
  return [
    photo ?? avatar(player, gender, PHOTO_SIZE),
    el("span", { className: "fact-who" }, [
      name ?? nameWithFlag(player.name, player),
      line ? words("span", "fact-line", line) : null,
      ...notes.map((note) => words("small", "", note)),
    ]),
    value
      ? el("span", { className: "fact-value" }, [
          el("strong", { className: "num", text: value }),
          valueNote ? el("small", { text: valueNote }) : null,
        ])
      : null,
  ];
}

/** The name as a link of its own, for a line with more than one. */
export const nameLink = (player: Fact["player"], href: string): HTMLElement =>
  el("span", { className: "flag-name" }, [
    flagInList(player),
    el("a", { className: "fact-name", text: player.name, attrs: { href } }),
  ]);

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
      valueNote: CHANCE_NOTE,
      line: beat(loser.name, score),
      notes: [`${formatDate(date)}, ${event}`],
    },
    h2hUrl(winner.player_sk, loser.player_sk),
  );
}

/** From the two rounded ratings shown beside it, so the sum always adds up. */
export const rise = (r: Pick<RecentRise, "before" | "after">): string =>
  `+${Math.round(r.after) - Math.round(r.before)}`;

/** A rating that went up over some matches. */
export function riseRow(r: Omit<RecentRise, "rise">, gender: Gender, href: string): HTMLElement {
  return factRow(
    {
      player: r.player,
      gender,
      value: rise(r),
      notes: [`From ${formatWhole(r.before)} to ${formatWhole(r.after)}, ${r.matches} matches`],
    },
    href,
    "is-rise",
  );
}

/** One line per item. empty is said when there are none. */
export function factList<T>(items: T[], row: (item: T) => HTMLElement, empty: string): HTMLElement {
  if (items.length === 0) return infoHint(empty);
  return el(
    "ol",
    { className: "link-list" },
    // --i: they ripple in one after the other (gender-columns.css).
    items.map((item, i) => el("li", { attrs: { style: `--i: ${Math.min(i, 12)}` } }, [row(item)])),
  );
}
