// Lists of the men and the women with rows like the ones on the Ratings page: place, picture, name,
// a few words and one number. Used for pairs of players, leagues and countries, and without the
// places for events.

import type { Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { formatWhole } from "@/lib/format";
import { GENDERS } from "@/stats/players";
import { type GenderSwitch, setCount } from "./gender-columns";
import { genderSection } from "./gender-section";
import { longLists } from "./long-lists";
import "./ranked-lists.css";

/** Rows per list at the start. */
const FIRST_ROWS = 20;

/** The lowest, average and highest rating, drawn as a line from low to high. */
export interface RatingRange {
  lowest: number;
  average: number;
  highest: number;
}

export interface RankedItem {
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

export interface RankedList {
  /** "43 competitions". */
  count: string;
  /** "strongest matches first". */
  order: string;
  items: RankedItem[];
  /** What to say when there are none. */
  empty?: string;
}

/** The ends of every line on the page, so the lines can be compared. */
type Scale = readonly [low: number, high: number];

function scaleOf(lists: RankedList[]): Scale {
  const ranges = lists.flatMap(({ items }) => items.flatMap(({ range }) => range ?? []));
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
  return el("div", { className: "rating-range" }, [el("div", {}, [from, fill, mark, to])]);
}

/** The place in a list. The first three are balls (gender-columns.css: the row needs podiumClass too). */
export const rankMark = (place: number): HTMLElement =>
  el("span", { className: place <= 3 ? "rank num ball" : "rank num", text: String(place) });
export const podiumClass = (place: number): string => (place <= 3 ? ` podium rank-${place}` : "");

/** added: how many new rows come before it. They ripple in one after the other. place: null for none. */
function rankedRow(
  { picture, name, href, line, note, range, value, valueNote }: RankedItem,
  place: number | null,
  added: number,
  scale: Scale,
): Node {
  const link = el("a", { className: "ranked-name", attrs: { href } });
  link.append(name);
  return el(
    "li",
    { className: `row${place === null ? "" : podiumClass(place)}`, attrs: { style: `--i: ${Math.min(added, 12)}` } },
    [
      place === null ? null : rankMark(place),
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
    ],
  );
}

export interface RankedLists {
  element: HTMLElement;
  /** Draw both lists again, after another choice. */
  redraw: () => void;
}

/** pick makes the list of the men or the women. places: false for a list that is no ranking. */
export function rankedLists(
  columns: GenderSwitch,
  pick: (gender: Gender) => RankedList,
  { places = true }: { places?: boolean } = {},
): RankedLists {
  const drawn = { men: el("ol", { className: "rows" }), women: el("ol", { className: "rows" }) };

  let lists = { men: pick("men"), women: pick("women") };
  let scale = scaleOf([lists.men, lists.women]);
  const rows = longLists(columns, {
    first: FIRST_ROWS,
    lists: drawn,
    all: (gender) => lists[gender].items,
    row: (gender, index, added) =>
      rankedRow(lists[gender].items[index] as RankedItem, places ? index + 1 : null, added, scale),
  });
  const { element, panels } = genderSection(
    columns,
    { className: places ? "ranked" : "ranked no-places", more: rows.button },
    (gender) => drawn[gender],
  );
  const draw = (): void => {
    for (const gender of GENDERS) {
      const { count, order } = lists[gender];
      const panel = panels[gender];
      if (panel) setCount(panel, count, order);
    }
    rows.draw();
    for (const gender of GENDERS) {
      const { items, empty } = lists[gender];
      if (items.length === 0 && empty) drawn[gender].append(el("li", { className: "row-none", text: empty }));
    }
  };
  draw();
  return {
    element,
    redraw: () => {
      lists = { men: pick("men"), women: pick("women") };
      scale = scaleOf([lists.men, lists.women]);
      draw();
    },
  };
}
