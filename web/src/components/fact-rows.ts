// Lines with a photo, a few words and one number, and lists of them for the tabs of a page.

import type { Gender, RecentRise, RecentUpset } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDate, formatScore, formatWhole, formatWholeSigned } from "@/lib/format";
import { h2hUrl } from "@/lib/links";
import { infoHint } from "./info-panel";
import { type Lines, lineList, type PageList, ripple } from "./list-tabs";
import { type Medal, withMedal } from "./medal";
import { avatar, flagInList, nameWithFlag } from "./player-ui";
import { podiumClass, rankMark } from "./rank-mark";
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
  /** In a ranking: 1 for the first. */
  place?: number | undefined;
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
  /** Behind the name, for who won a title. */
  medal?: Medal | undefined;
}

/** Text, or a link in its place. */
const words = (tag: "span" | "small", className: string, content: string | Node): HTMLElement =>
  typeof content === "string" ? el(tag, { className, text: content }) : el(tag, { className }, [content]);

/** Place, photo, name with the lines under it, and the number: the inside of one line. */
export function factParts({
  player,
  gender,
  place,
  value,
  valueNote,
  line,
  notes,
  photo,
  name = nameWithFlag(player.name, player),
  medal,
}: Fact): (HTMLElement | null)[] {
  return [
    place === undefined ? null : rankMark(place),
    photo ?? avatar(player, gender, PHOTO_SIZE),
    el("span", { className: "fact-who" }, [
      medal ? withMedal(name, medal) : name,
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
export function upsetRow(upset: RecentUpset, gender: Gender, chance: string, place?: number): HTMLElement {
  const { winner, loser, score, date, event } = upset;
  return factRow(
    {
      player: winner,
      gender,
      place,
      value: chance,
      valueNote: CHANCE_NOTE,
      line: beat(loser.name, score),
      notes: [`${formatDate(date)}, ${event}`],
    },
    h2hUrl(winner.player_sk, loser.player_sk),
  );
}

/** From the two rounded ratings shown beside it, so the sum always adds up. */
type Change = Pick<RecentRise, "before" | "after">;
const roundedChange = ({ before, after }: Change): number => Math.round(after) - Math.round(before);
export const ratingChange = (r: Change): string => formatWholeSigned(roundedChange(r));
/** Not for a change of less than a point, which would show as "+0". */
export const hasRise = (r: Change): boolean => roundedChange(r) > 0;
export const hasDrop = (r: Change): boolean => roundedChange(r) < 0;

/** A rating that went up or down over some matches. */
export function changeRow(r: Omit<RecentRise, "rise">, gender: Gender, href: string, place?: number): HTMLElement {
  return factRow(
    {
      player: r.player,
      gender,
      place,
      value: ratingChange(r),
      notes: [`From ${formatWhole(r.before)} to ${formatWhole(r.after)}, ${r.matches} matches`],
    },
    href,
    hasRise(r) ? "is-rise" : "",
  );
}

/** One line per item. empty is said when there are none. */
export function factList<T>(items: T[], row: (item: T) => HTMLElement, empty: string): HTMLElement {
  if (items.length === 0) return infoHint(empty);
  return el(
    "ol",
    { className: "link-list" },
    items.map((item, i) => el("li", { attrs: ripple(i) }, [row(item)])),
  );
}

interface FactLines<T> extends Lines<T> {
  /** The line of one item. It passes the place on to factParts(). */
  row: (item: T, gender: Gender, place?: number) => HTMLElement;
}

/** The men's and the women's list of such lines, as a list of a page (list-tabs.ts). */
export function factLines<T>({ row, ...list }: FactLines<T>): PageList {
  return lineList({
    ...list,
    className: "link-list",
    line(item, gender, index, added) {
      const place = list.places === false ? undefined : index + 1;
      return el("li", { className: podiumClass(place), attrs: ripple(added) }, [row(item, gender, place)]);
    },
  });
}
