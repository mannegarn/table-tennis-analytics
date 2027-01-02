// The lists of a page, one at a time. Every page with lists of men and women is built with this, so
// they all look and work the same:
//
//        [ Titles | Wins | Matches ]        tabs, if there is more than one list (?list=wins)
//             What the list is              not on phones if it only repeats the tab (plainIntro)
//             Hide left-handers             what a page adds, if anything
//        [ Men        ] [ Women      ]      the columns of the Ratings page (gender-columns.ts)
//
// In the heading of a column: how many lines there are, the order as a button that turns it round
// (?dir=up), and the small print behind an "i" (list-info.ts). When a page passes its header
// (.page-head) in options, lists with players get the shared Filters button there (player-filter.ts).
//
// There is no choice of how many lines: more come as you scroll (lazy.ts). So little stands above a
// list that it starts on the first screen of a phone. list-tabs.spec.ts checks that.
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
import { countOf, formatWhole } from "@/lib/format";
import { forgetImagesIn, renderInChunks } from "@/lib/lazy";
import { savedPlace } from "@/lib/place";
import { GENDER_LABEL, GENDERS } from "@/stats/players";
import type { RatingPart } from "@/stats/rating-parts";
import { type ChoiceGroup, choiceGroup } from "./choice-group";
import { type GenderPanel, type GenderSwitch, genderPanel, setCount } from "./gender-columns";
import { listInfo } from "./list-info";
import { turnedOrder } from "./list-order";
import { showErrorIn } from "./notice";
import { type LinePlayers, type LineTest, nobodyFits, placeHeadFilters, playerFilter } from "./player-filter";
import { fadeWhileMore } from "./scroll-row";
import { type OrderWords, orderButton } from "./scroll-table";
import { scrollToLists } from "./top-end";
import "./list-tabs.css";

/** This many lines are drawn at once, and more as you scroll. */
const CHUNK = 50;

export interface ListText {
  /** In the address. */
  id: string;
  /** On the tab. Short: all tabs of a page should fit on a phone. */
  tab: string;
  /** One sentence above the lists: what they are. */
  intro?: string;
  /** The tab, the title of the page and the order already say it, so phones leave it out. */
  plainIntro?: boolean;
  /** Above the lists, such as "Hide left-handers". */
  tools?: Node | null;
  /** The small print: what is counted, and what opens. */
  hints?: (string | Node | null)[];
  /** The part of "How the ratings work" that the small print links to. Without it: which matches count. */
  explained?: RatingPart;
}

/** What stands in one of the two columns. */
interface Column {
  element: HTMLElement;
  /** How many lines there are. 0 for something that is not a list: then there is no order to turn. */
  length: number;
  /** Draw the lines, at least this many at once. */
  show: (atOnce: number) => void;
  /** For the heading: "45 titles", "lowest chance first". */
  count: readonly [text: string, order?: string];
  /** Before another list takes its place. */
  leave: () => void;
}

/** The filters of the page, for a list that can use them. */
export interface Filtering {
  /** Null: everyone. */
  fits: LineTest | null;
  clear: () => void;
}

/** For a list that sorts itself, such as by date, and keeps that in the address in its own way. */
export interface OwnOrder {
  /** "newest first" and "oldest first". */
  words: OrderWords;
  turned: boolean;
  turn: (turned: boolean) => void;
}

/** One list of a page. Made with one of the functions above. */
export interface PageList extends ListText {
  /** The two orders, for a list that can be turned round. */
  orders?: OrderWords | null;
  ownOrder?: OwnOrder | undefined;
  /** The players of every line, for the filters. Without it the list has none. */
  people?: ((gender: Gender) => readonly LinePlayers[]) | undefined;
  /** turned: the last line first. */
  column: (gender: Gender, turned: boolean, filtering: Filtering) => Column;
}

export interface Lines<T> extends ListText {
  /** What is counted: "title", "titles". */
  of: readonly [one: string, more: string];
  /** "most wins first". It is the button that turns the list round, with the words of list-order.ts. */
  order: string;
  /** To do that in another way. */
  ownOrder?: OwnOrder;
  pick: (gender: Gender) => readonly T[];
  /** player_sk of whom a line is about, for the filters. With two, one that fits is enough. */
  playersOf?: ((item: T, gender: Gender) => string | LinePlayers) | undefined;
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
  const { of, order, pick, line, playersOf, empty = "None yet.", className = "", ...text } = list;
  const other = list.ownOrder ? null : turnedOrder(order);
  const playersIn = (item: T, gender: Gender): LinePlayers => [playersOf?.(item, gender) ?? []].flat();
  return {
    ...text,
    orders: other ? [order, other] : null,
    people: playersOf && ((gender) => pick(gender).map((item) => playersIn(item, gender))),
    column(gender, turned, { fits, clear }) {
      const all = pick(gender);
      /** at: the place on the whole list. Turned round or with filters on, a line keeps it. */
      const best = all.map((item, at) => ({ item, at }));
      const left = fits && playersOf ? best.filter(({ item }) => fits(playersIn(item, gender))) : best;
      const back = turned && other !== null;
      const items = back ? left.reverse() : left;
      // place.ts counts the lines of every ".rows", to draw as many after Back.
      const element = el("ol", { className: `rows ${className}`.trim() });
      if (items.length === 0 && all.length > 0) element.append(nobodyFits(clear));
      else if (items.length === 0) {
        const words = typeof empty === "string" ? empty : empty(gender);
        element.append(el("li", { className: "row-none", text: words }));
      }
      let leave = (): void => {};
      return {
        element,
        length: items.length,
        show(atOnce) {
          if (items.length === 0) return;
          leave = renderInChunks({
            list: element,
            items,
            chunkSize: CHUNK,
            firstChunk: atOnce,
            renderItem: ({ item, at }, i) => line(item, gender, at, i % CHUNK),
          });
        },
        count: items.length === 0 ? [`No ${of[1]}`] : [shownOf(items.length, all.length, of), back ? other : order],
        leave: () => {
          leave();
          forgetImagesIn(element);
        },
      };
    },
  };
}

/** "56 of 208 players", or "208 players" for all of them. */
export const shownOf = (shown: number, all: number, of: readonly [one: string, more: string]): string =>
  `${shown < all ? `${formatWhole(shown)} of ` : ""}${countOf(all, ...of)}`;

interface OwnList extends ListText {
  content: (gender: Gender, filtering: Filtering) => HTMLElement;
  /** In the heading, as for the other lists. */
  count?: (gender: Gender, filtering: Filtering) => readonly [text: string, order?: string];
  /** For the filters, if the content uses them. */
  people?: (gender: Gender) => readonly LinePlayers[];
}

/** Something else than a list of lines, such as the podium of an event. */
export function ownList({ content, count, ...text }: OwnList): PageList {
  return {
    ...text,
    column: (gender, _turned, filtering) => ({
      element: content(gender, filtering),
      length: 0,
      show: () => {},
      count: count?.(gender, filtering) ?? [""],
      leave: () => {},
    }),
  };
}

export interface ListTabs {
  element: HTMLElement;
  /** After another choice on the page, such as another year: the new lists. The chosen tab stays. */
  redraw: (lists: PageList[]) => void;
}

interface Options {
  /** The chosen list in the address, for a page that uses "list" for something else. */
  key?: string;
  /** For a page about only the men or only the women. Then columns is null: there is nothing to slide. */
  genders?: readonly Gender[];
  /** The page header (.page-head) where the shared Filters button sits whenever a list has players. */
  head?: HTMLElement;
}

export function listTabs(
  columns: GenderSwitch | null,
  lists: PageList[],
  { key = "list", genders = GENDERS, head }: Options = {},
): ListTabs {
  let all = lists;
  const ids = lists.map(({ id }) => id);
  let chosen = readChoice(key, ids, ids[0] ?? "");
  const listNow = (): PageList | undefined => all.find(({ id }) => id === chosen) ?? all[0];

  // ---------- The parts above and below the columns ----------

  const tabsBox = el("div", { className: "list-tabs-row" });
  const fadeTabs = fadeWhileMore(tabsBox);
  const intro = el("p", { className: "list-intro", attrs: { "aria-live": "polite" } });
  const toolsBox = el("div", { className: "list-tools" });
  const info = listInfo();
  const status = el("div", { className: "status", attrs: { "aria-live": "polite" } });
  const filter = playerFilter(
    () => {
      status.replaceChildren();
      draw();
      scrollToLists(pair, "instant"); // The menu stays open while you scroll, so show the new list from its start.
    },
    (error, retry) => {
      pair.classList.remove("is-waiting");
      showErrorIn(status, error, () => {
        status.replaceChildren();
        retry();
      });
    },
  );
  if (head) placeHeadFilters(head, filter.button);
  /** Goes along to the other tabs. */
  let turned = readChoice("dir", ["down", "up"], "down") === "up";
  const turn = (next: boolean): void => {
    turned = next;
    saveChoice("dir", next ? "up" : "down", "down");
    draw();
  };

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
    const panel = genderPanel(gender, element);
    const order = orderButton(turned, (next) => {
      (listNow()?.ownOrder?.turn ?? turn)(next);
      scrollToLists(pair, "instant"); // The heading stays in view, so this can be far down the list.
    });
    order.element.classList.add("is-in-head");
    panel.count.append(order.element, info.button());
    return { gender, panel, order, column: null as Column | null, element };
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

  /** The order of a list: in words, or as a button if there is something to turn round. */
  function drawHeadings(list: PageList): void {
    const words = list.ownOrder?.words ?? list.orders;
    const canTurn = words && boards.some(({ column }) => (column?.length ?? 0) > 1);
    for (const { panel, order, column } of boards) {
      const [text, inWords = ""] = column?.count ?? [""];
      setCount(panel, text, canTurn ? "" : inWords);
      order.element.hidden = !canTurn;
      if (words) order.say(words);
      order.choose(list.ownOrder?.turned ?? turned);
    }
  }

  function draw(): void {
    const list = listNow();
    if (!list) return;
    drawTabs();
    intro.textContent = list.intro ?? "";
    intro.classList.toggle("is-plain", list.plainIntro ?? false);
    // Tools that stay are left alone, so a search box keeps its focus while you type.
    if (toolsBox.firstChild !== (list.tools ?? null)) toolsBox.replaceChildren(...(list.tools ? [list.tools] : []));
    info.fill(list.hints ?? [], list.explained ?? "matches");
    // Back on this page, as many are drawn as there were, so you can return to your place.
    const atOnce = isFirst ? Math.max(0, ...(savedPlace()?.rows ?? [])) : 0;
    isFirst = filter.waiting();
    pair.classList.toggle("is-waiting", filter.waiting());
    const { people } = list;
    const hasFilters = Boolean(people && head);
    filter.button.hidden = !hasFilters;
    if (!hasFilters) filter.close();
    const filtering: Filtering = { fits: filter.test(), clear: filter.clear };
    for (const board of boards) {
      board.column?.leave();
      const column = list.column(board.gender, turned, filtering);
      board.element.replaceWith(column.element);
      board.element = column.element;
      board.column = column;
      column.show(atOnce);
      if (all.length > 1) board.panel.section.setAttribute("aria-label", `${list.tab}: ${GENDER_LABEL[board.gender]}`);
    }
    drawHeadings(list);
    if (!people) return;
    const summary = boards.map(({ gender, column }) => `${GENDER_LABEL[gender]}: ${column?.count[0] ?? ""}.`);
    filter.update(() => genders.flatMap(people), summary.join(" "));
  }
  let isFirst = true;
  draw();

  return {
    element: el("div", { className: "list-tabs" }, [tabsBox, intro, toolsBox, status, pair, info.element]),
    redraw(next) {
      all = next;
      const now = listNow()?.id ?? "";
      if (now !== chosen) pick(now);
      else draw();
    },
  };
}
