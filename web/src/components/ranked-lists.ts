// Ranked lists of the men and the women that look and slide like the ones on the Ratings page:
// place, picture, name, a few words and one number. Used for players, leagues and countries.

import type { Gender } from "@/data/types";
import { readChoice, saveChoice } from "@/lib/address";
import { el } from "@/lib/dom";
import { formatWhole } from "@/lib/format";
import { GENDERS, SHOWS } from "@/stats/players";
import { addToBar, genderColumns, genderPanel } from "./gender-columns";
import "./ranked-lists.css";

/** The lowest, average and highest rating, drawn as a line from low to high. */
export interface RatingRange {
  lowest: number;
  average: number;
  highest: number;
}

export interface RankedItem {
  /** Photo or flag. */
  picture: Node | null;
  name: string | Node;
  href: string;
  /** Under the name. */
  line: string;
  /** Small, below that. */
  note?: string;
  range?: RatingRange;
  /** The number on the right, which the list is sorted by. */
  value: string;
}

export interface RankedList {
  /** "43 competitions". */
  count: string;
  /** "strongest matches first". */
  order: string;
  items: RankedItem[];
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
  fill.style.left = place(lowest);
  fill.style.right = `calc(100% - ${place(highest)})`;
  mark.style.left = place(average);
  const end = (label: string, rating: number): HTMLElement =>
    el("span", { className: "num", text: formatWhole(rating), attrs: { title: `${label} rated player` } });
  return el("div", { className: "rating-range" }, [
    end("Lowest", lowest),
    el("span", { className: "range-bar", attrs: { "aria-hidden": "true" } }, [fill, mark]),
    end("Highest", highest),
  ]);
}

function rankedRow({ picture, name, href, line, note, range, value }: RankedItem, index: number, scale: Scale): Node {
  const place = index + 1;
  const podium = place <= 3 ? ` podium rank-${place}` : "";
  const link = el("a", { className: "ranked-name", attrs: { href } });
  link.append(name);
  return el("li", { className: `row${podium}`, attrs: { style: `--i: ${Math.min(index, 12)}` } }, [
    el("span", { className: podium ? "rank num ball" : "rank num", text: String(place) }),
    el("span", { className: "ranked-picture" }, [picture]),
    el("div", { className: "ranked-who" }, [
      link,
      el("span", { className: "ranked-line", text: line }),
      note ? el("small", { text: note }) : null,
      range ? rangeLine(range, scale) : null,
    ]),
    el("strong", { className: "ranked-value num", text: value }),
  ]);
}

export interface RankedLists {
  element: HTMLElement;
  /** Draw both lists again, after another choice. */
  redraw: () => void;
}

/** pick makes the list of the men or the women. bar is the row in the top bar, for Both / Men / Women. */
export function rankedLists(bar: HTMLElement, pick: (gender: Gender) => RankedList): RankedLists {
  const make = (gender: Gender) => {
    const list = el("ol", { className: "rows" });
    return { ...genderPanel(gender, list), list };
  };
  const panels = { men: make("men"), women: make("women") };
  const columns = genderColumns(panels, readChoice("show", SHOWS, "both"), (show) => saveChoice("show", show, "both"));
  columns.boardsBox.classList.add("ranked");
  addToBar(bar, columns.toggle);

  const redraw = (): void => {
    const lists = { men: pick("men"), women: pick("women") };
    const scale = scaleOf([lists.men, lists.women]);
    for (const gender of GENDERS) {
      const { count, order, items } = lists[gender];
      panels[gender].count.replaceChildren(
        el("span", { text: count }),
        el("span", { className: "count-order", text: order }),
      );
      panels[gender].list.replaceChildren(...items.map((item, i) => rankedRow(item, i, scale)));
    }
  };
  redraw();
  return { element: columns.deckBox, redraw };
}
