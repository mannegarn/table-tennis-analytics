// The lists of a page, one at a time. Every page with lists of men and women is built with this, so
// they all look and work the same:
//
//        [ Titles | Wins | Matches ]        tabs, if there is more than one list (?list=wins)
//             What the list is
//          SHOW [ 10 20 50 All ]            how many lines (top-choice.ts, ?top=50)
//            ( v Most wins first )          the order, and a tap turns it round (?dir=up)
//        [ Men        ] [ Women      ]      the columns of the Ratings page (gender-columns.ts)
//               [ Show 20 ]
//             Small print
//
// A page only says which lists it has, what the words are and how one line looks:
//
//   listTabs(columns, [
//     factLines({ id: "upsets", tab: "Upsets", of: ["upset", "upsets"], pick, row, ... }),   // fact-rows.ts
//     rankedList({ id: "pairs", tab: "Most played", items, ... }),                           // ranked-lists.ts
//     ownList({ id: "number-one", tab: "Number one", content }),                             // anything else
//   ]).element
//
// Why tabs and not one list under the other: every list starts at the same place on the screen, and
// nothing is hidden below a long one.

import type { Gender } from "@/data/types";
import { readChoice, saveChoice } from "@/lib/address";
import { el } from "@/lib/dom";
import { countOf } from "@/lib/format";
import { forgetImagesIn, renderInChunks } from "@/lib/lazy";
import { savedPlace } from "@/lib/place";
import { GENDER_LABEL, GENDERS } from "@/stats/players";
import { type ChoiceGroup, choiceGroup } from "./choice-group";
import { type GenderPanel, type GenderSwitch, genderPanel, setCount } from "./gender-columns";
import { infoHint } from "./info-panel";
import { turnedOrder } from "./list-order";
import { fadeWhileMore } from "./scroll-row";
import { type OrderWords, orderButton } from "./scroll-table";
import { type Top, topChoice } from "./top-choice";
import "./list-tabs.css";

/** With "All", this many lines are drawn at once, and more as you scroll. */
const CHUNK = 50;

export interface ListText {
  /** In the address. */
  id: string;
  /** On the tab. Short: all tabs of a page should fit on a phone. */
  tab: string;
  /** One sentence above the lists: what they are. */
  intro?: string;
  /** Beside the choice of how many, such as "Hide left-handers". */
  tools?: Node | null;
  /** Small print under the lists: what is counted, and what opens. */
  hints?: (string | Node | null)[];
}

/** What stands in one of the two columns. */
interface Column {
  element: HTMLElement;
  /** How many lines there are. 0 for something that is not a list: then there is nothing to choose. */
  length: number;
  /** Draw this many of them. The ones that are there stay as they are. */
  show: (limit: number, atOnce: number) => void;
  /** For the heading, once so many show: "Top 10 of 45 titles", "lowest chance first". */
  count: (limit: number) => readonly [text: string, order?: string];
  /** Before another list takes its place. */
  leave: () => void;
}

/** One list of a page. Made with one of the functions above. */
export interface PageList extends ListText {
  /** The two orders, for a list that can be turned round. */
  orders?: OrderWords | null;
  /** turned: the last line first. */
  column: (gender: Gender, turned: boolean) => Column;
}

export interface Lines<T> extends ListText {
  /** What is counted: "title", "titles". */
  of: readonly [one: string, more: string];
  /** "most wins first". A button turns it round, with the words of list-order.ts. */
  order: string;
  /** False for a list with a button of its own for that. */
  turns?: boolean;
  pick: (gender: Gender) => readonly T[];
  /** False for a list that is no ranking, such as the newest matches. */
  places?: boolean;
  /** What to say when there are none. */
  empty?: string | ((gender: Gender) => string);
}

interface LineList<T> extends Lines<T> {
  /** For the <ol>. */
  className?: string;
  /** Makes one <li>. added: how many new ones come before it, for the ripple. */
  line: (item: T, gender: Gender, index: number, added: number) => HTMLElement;
}

/** The style that lets new lines come in one after the other (gender-columns.css). */
export const ripple = (added: number): Record<string, string> => ({ style: `--i: ${Math.min(added, 12)}` });

/** A list with one <li> per item. For the usual ones there are factLines() and rankedList(). */
export function lineList<T>(list: LineList<T>): PageList {
  const { of, order, turns = true, pick, line, places = true, empty = "None yet.", className = "", ...text } = list;
  const other = turns ? turnedOrder(order) : null;
  return {
    ...text,
    orders: other ? [order, other] : null,
    column(gender, turned) {
      const best = pick(gender);
      const back = turned && other !== null;
      const items = back ? [...best].reverse() : best;
      /** Turned round, a line keeps its place: the first one is then number 45 of 45. */
      const placeOf = (i: number): number => (back ? items.length - 1 - i : i);
      // place.ts counts the lines of every ".rows", to draw as many after Back.
      const element = el("ol", { className: `rows ${className}`.trim() });
      if (items.length === 0) {
        const words = typeof empty === "string" ? empty : empty(gender);
        element.append(el("li", { className: "row-none", text: words }));
      }
      const all = countOf(items.length, ...of);
      let leave = (): void => {};
      return {
        element,
        length: items.length,
        show(limit, atOnce) {
          if (items.length === 0) return;
          leave();
          const end = Math.min(limit, items.length);
          for (const extra of [...element.children].slice(end)) {
            forgetImagesIn(extra);
            extra.remove();
          }
          const from = element.childElementCount;
          leave = renderInChunks({
            list: element,
            items: items.slice(from, end),
            chunkSize: CHUNK,
            firstChunk: atOnce - from,
            renderItem: (item, i) => line(item, gender, placeOf(from + i), i % CHUNK),
          });
        },
        count: (limit) => [
          items.length === 0
            ? `No ${of[1]}`
            : places && limit < items.length
              ? `${back ? "Last" : "Top"} ${limit} of ${all}`
              : all,
          items.length === 0 ? "" : back ? other : order,
        ],
        leave: () => {
          leave();
          forgetImagesIn(element);
        },
      };
    },
  };
}

interface OwnList extends ListText {
  content: (gender: Gender) => HTMLElement;
  /** In the heading, as for the other lists. */
  count?: (gender: Gender) => readonly [text: string, order?: string];
}

/** Something else than a list of lines, such as the podium of an event. */
export function ownList({ content, count, ...text }: OwnList): PageList {
  return {
    ...text,
    column: (gender) => ({
      element: content(gender),
      length: 0,
      show: () => {},
      count: () => count?.(gender) ?? [""],
      leave: () => {},
    }),
  };
}

const firstUpper = (text: string): string => text.charAt(0).toUpperCase() + text.slice(1);

export interface ListTabs {
  element: HTMLElement;
  /** After another choice on the page, such as another year: the new lists. The chosen tab stays. */
  redraw: (lists: PageList[]) => void;
}

interface Options {
  /** The chosen list in the address, for a page that uses "list" for something else. */
  key?: string;
  /** How many lines at first. 10 on a page with tabs. 20 on a page with one long list, as on Ratings. */
  usualTop?: Top;
  /** For a page about only the men or only the women. Then columns is null: there is nothing to slide. */
  genders?: readonly Gender[];
}

export function listTabs(
  columns: GenderSwitch | null,
  lists: PageList[],
  { key = "list", usualTop = "10", genders = GENDERS }: Options = {},
): ListTabs {
  let all = lists;
  const ids = lists.map(({ id }) => id);
  let chosen = readChoice(key, ids, ids[0] ?? "");
  const listNow = (): PageList | undefined => all.find(({ id }) => id === chosen) ?? all[0];

  // ---------- The parts above and below the columns ----------

  const tabsBox = el("div", { className: "list-tabs-row" });
  const fadeTabs = fadeWhileMore(tabsBox);
  const intro = el("p", { className: "list-intro", attrs: { "aria-live": "polite" } });
  const toolsBox = el("div", { className: "list-tools-own" });
  const hintsBox = el("div", { className: "list-hints" });
  const top = topChoice(usualTop, () => resize(true));
  /** Goes along to the other tabs, as the number of lines does. */
  let turned = readChoice("dir", ["down", "up"], "down") === "up";
  const order = orderButton(turned, (next) => {
    turned = next;
    saveChoice("dir", next ? "up" : "down", "down");
    draw();
  });

  /** Only new buttons if there are other tabs, so the pill of the same ones can slide. */
  let names = "";
  let tabs: ChoiceGroup<string> | null = null;
  function drawTabs(): void {
    const next = all.map(({ id, tab }) => `${id}:${tab}`).join();
    tabs?.choose(chosen);
    if (next === names) return;
    names = next;
    const choices = all.map(({ id, tab }) => ({ value: id, label: tab }));
    tabs = all.length > 1 ? choiceGroup("Lists on this page", choices, chosen, pick) : null;
    tabsBox.replaceChildren(...(tabs ? [tabs.element] : []));
    fadeTabs();
  }
  function pick(id: string): void {
    chosen = id;
    saveChoice(key, id, all[0]?.id ?? "");
    draw();
  }

  // ---------- The columns ----------

  const boards = genders.map((gender) => {
    const element: HTMLElement = el("div");
    return { gender, panel: genderPanel(gender, element), column: null as Column | null, element };
  });
  const panelOf = (gender: Gender): GenderPanel | undefined => boards.find((board) => board.gender === gender)?.panel;
  const [men, women] = [panelOf("men"), panelOf("women")];
  const pair =
    columns && men && women
      ? columns.add({ men, women }).element
      : el(
          "div",
          { className: "boards is-alone" },
          boards.map(({ panel }) => panel.section),
        );

  /** How many lines the lists have that you see now, and those of both. */
  function fitTop(): void {
    order.element.hidden = !listNow()?.orders || boards.every(({ column }) => (column?.length ?? 0) < 2);
    const lengths = (seen: readonly Gender[]): number[] =>
      boards.map(({ gender, column }) => (seen.includes(gender) ? (column?.length ?? 0) : 0));
    top.fit(Math.max(...lengths(columns?.shown() ?? genders)), Math.max(...lengths(genders)));
  }

  /** After another number of lines. more: chosen by the visitor, so nothing has to come back. */
  function resize(more = false): void {
    const limit = top.limit();
    // Back on this page, as many are drawn as there were, so you can return to your place.
    const atOnce = more ? 0 : Math.max(0, ...(savedPlace()?.rows ?? []));
    for (const { panel, column } of boards) {
      column?.show(limit, atOnce);
      setCount(panel, ...(column?.count(limit) ?? [""]));
    }
    fitTop();
  }

  let first = true;
  function draw(): void {
    const list = listNow();
    if (!list) return;
    drawTabs();
    intro.textContent = list.intro ?? "";
    toolsBox.replaceChildren(...(list.tools ? [list.tools] : []));
    if (list.orders) order.say([firstUpper(list.orders[0]), firstUpper(list.orders[1])]);
    hintsBox.replaceChildren(
      ...(list.hints ?? []).flatMap((hint) => (typeof hint === "string" ? infoHint(hint) : (hint ?? []))),
    );
    for (const board of boards) {
      board.column?.leave();
      const column = list.column(board.gender, turned);
      board.element.replaceWith(column.element);
      board.element = column.element;
      board.column = column;
      if (all.length > 1) board.panel.section.setAttribute("aria-label", `${list.tab}: ${GENDER_LABEL[board.gender]}`);
    }
    resize(!first);
    first = false;
  }

  columns?.onChange(fitTop);
  // The button has the focus. If it goes away, that moves on to the first new line.
  top.button.addEventListener("click", () => {
    if (!top.button.hidden) return;
    for (const gender of columns?.shown() ?? genders) {
      const { element } = boards.find((board) => board.gender === gender) ?? {};
      const line = element?.children[top.before()]?.querySelector<HTMLElement>("a, summary, button");
      if (line) return line.focus({ preventScroll: true });
    }
  });
  draw();

  return {
    element: el("div", { className: "list-tabs" }, [
      tabsBox,
      intro,
      el("div", { className: "list-tools" }, [top.control, order.element, toolsBox]),
      pair,
      top.button,
      hintsBox,
    ]),
    redraw(next) {
      all = next;
      const now = listNow()?.id ?? "";
      if (now !== chosen) pick(now);
      else draw();
    },
  };
}
