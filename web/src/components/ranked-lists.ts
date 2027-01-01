// Lists with lines like the ones on the Ratings page: place, picture, name, a few words and one
// number. For pairs of players, leagues and countries, and without the places for events.

import type { Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { formatWhole } from "@/lib/format";
import { type Lines, lineList, type PageList, ripple } from "./list-tabs";
import { podiumClass, rankMark } from "./rank-mark";
import "./ranked-lists.css";

/** The lowest, average and highest rating, drawn as a line from low to high. */
export interface RatingRange {
  lowest: number;
  average: number;
  highest: number;
}

export interface RankedItem {
  /** player_sk of whom the line is about, for the filters. */
  players?: readonly string[];
  /** Photo or flag. Only made for the rows that are drawn. */
  picture: () => Node | null;
  name: string | Node;
  href: string;
  /** Under the name. */
  line: string;
  /** Small, below that. */
  note?: string;
  range?: RatingRange;
  /** The number on the right, which the list is sorted by. */
  value: string;
  /** Small, below the number: what it is. */
  valueNote?: string;
}

/** The ends of every line on the page, so the lines can be compared. */
type Scale = readonly [low: number, high: number];

function scaleOf(items: readonly RankedItem[]): Scale {
  const ranges = items.flatMap(({ range }) => range ?? []);
  return [Math.min(...ranges.map((r) => r.lowest)), Math.max(...ranges.map((r) => r.highest))];
}

function rangeLine({ lowest, average, highest }: RatingRange, [low, high]: Scale): HTMLElement {
  const place = (rating: number): string => `${((100 * (rating - low)) / (high - low || 1)).toFixed(1)}%`;
  const [fill, mark] = [el("i"), el("b")];
  const end = (label: string, rating: number): HTMLElement =>
    el("span", { className: "num", text: formatWhole(rating), attrs: { title: `${label} rated player` } });
  const [from, to] = [end("Lowest", lowest), end("Highest", highest)];
  // The two numbers stand at the ends of the bar, wherever those are.
  fill.style.left = place(lowest);
  from.style.right = `calc(100% - ${place(lowest)})`;
  fill.style.right = `calc(100% - ${place(highest)})`;
  to.style.left = place(highest);
  mark.style.left = place(average);
  return el(
    "div",
    {
      className: "rating-range",
      attrs: {
        role: "img",
        "aria-label": `Ratings from ${formatWhole(lowest)} to ${formatWhole(highest)}, average ${formatWhole(average)}`,
      },
    },
    [el("div", { attrs: { "aria-hidden": "true" } }, [from, fill, mark, to])],
  );
}

/** added: how many new rows come before it, for the ripple. place: undefined for none. */
function rankedRow(
  { picture, name, href, line, note, range, value, valueNote }: RankedItem,
  place: number | undefined,
  added: number,
  scale: Scale,
): HTMLElement {
  const link = el("a", { className: "ranked-name", attrs: { href } });
  link.append(name);
  return el("li", { className: `row ${podiumClass(place)}`.trim(), attrs: ripple(added) }, [
    place === undefined ? null : rankMark(place),
    el("span", { className: "ranked-picture" }, [picture()]),
    el("div", { className: "ranked-who" }, [
      link,
      el("span", { className: "ranked-line", text: line }),
      note ? el("small", { text: note }) : null,
      range ? rangeLine(range, scale) : null,
    ]),
    el("span", { className: "ranked-value" }, [
      el("strong", { className: "num", text: value }),
      valueNote ? el("small", { text: valueNote }) : null,
    ]),
  ]);
}

/** The men's and the women's list of such lines, as a list of a page (list-tabs.ts). */
export function rankedList({ places = true, ...list }: Lines<RankedItem>): PageList {
  // Made when the list is drawn, so not for a tab that nobody opens.
  let items: Record<Gender, readonly RankedItem[]> | null = null;
  let scale: Scale = [0, 1];
  return lineList({
    ...list,
    places,
    className: places ? "ranked" : "ranked no-places",
    pick(gender) {
      if (!items) {
        items = { men: list.pick("men"), women: list.pick("women") };
        scale = scaleOf([...items.men, ...items.women]);
      }
      return items[gender];
    },
    line: (item, _gender, index, added) => rankedRow(item, places ? index + 1 : undefined, added, scale),
  });
}
