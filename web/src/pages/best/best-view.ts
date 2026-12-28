// Who wins most often against left-handers, in finals and so on: one choice in the header, and the
// men and women with the highest win rates for it. Below them, who does better than against other
// opponents. A line opens the matches behind it.
//
// All of it comes from best.json (app/lib/best_against.py).

import { type ChoiceGroup, choiceGroup } from "@/components/choice-group";
import { type Fact, factParts, nameLink, PHOTO_SIZE } from "@/components/fact-rows";
import { type GenderSwitch, genderSwitch, setCount } from "@/components/gender-columns";
import { genderSection, type SectionText } from "@/components/gender-section";
import { openOnTap, photoButton } from "@/components/player-pop";
import { preloadOnHover } from "@/components/preload-player";
import { podiumClass, rankMark } from "@/components/ranked-lists";
import { switchControl } from "@/components/switch-control";
import { thinLink } from "@/components/thin-link";
import type { BestData, BestRow, Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatMonth, formatSigned, formatWhole } from "@/lib/format";
import { forgetImagesIn } from "@/lib/lazy";
import { playerUrl } from "@/lib/links";
import { KIND_NAMES } from "@/stats/match-kinds";
import { GENDERS } from "@/stats/players";
import {
  AGAINST,
  byDifference,
  differenceOf,
  forgetOwn,
  hidesOwn,
  type ListKey,
  listInAddress,
  listText,
  saveList,
  saveOwn,
  saveTop,
  shownRows,
  TOPS,
  type Top,
  topInAddress,
  UNDER_PRESSURE,
} from "./lists";
import { matchesPopup, percent, recordLine } from "./matches-popup";

/** ID of the second section, for the link to it. */
const DIFFERENCES = "differences";

/** Short enough for one line on a phone. */
const versus = (text: string): string => text.replace(/^against/i, "vs");

/** "Better against ..." and "Against ..." in the middle of a sentence. */
const lowerFirst = (text: string): string => text.charAt(0).toLowerCase() + text.slice(1);

/** The win rate as a bar, with a line at the one to compare it with. The row says both in words. */
function rateBar({ rate, other_rate }: BestRow): HTMLElement {
  const fill = el("i");
  fill.style.width = `${rate}%`;
  const mark = el("b");
  mark.style.left = `${other_rate}%`;
  return el("span", { className: "rate-bar", attrs: { "aria-hidden": "true" } }, [fill, mark]);
}

/** What every list on the page needs. */
interface Page {
  data: BestData;
  columns: GenderSwitch;
  /** The matches behind a line. The window grows out of the photo. */
  open: (list: ListKey, player: string, photo: HTMLElement) => void;
}

/** One player: the name opens their page, the rest of the line their matches. */
function playerLine(
  { data, open }: Page,
  list: ListKey,
  gender: Gender,
  { player: sk }: BestRow,
  index: number,
  words: Pick<Fact, "value" | "line" | "notes">,
  bar: HTMLElement | null = null,
): HTMLElement {
  const player = data.players[sk];
  if (!player) return el("li"); // The export has everyone who is on a list.
  const photo = photoButton(player, gender, PHOTO_SIZE);
  const name = nameLink(player, playerUrl(sk));
  const place = index + 1;
  const row = el(
    "li",
    { className: `row fact-row${podiumClass(place)}`, attrs: { style: `--i: ${Math.min(index, 12)}` } },
    [rankMark(place), ...factParts({ player, gender, photo, name, ...words }), bar],
  );
  row.dataset.player = sk;
  preloadOnHover(row, sk, { chart: false });
  openOnTap(row, photo, () => open(list, sk, photo));
  return row;
}

interface PlayerLists {
  element: HTMLElement;
  /** After another choice of how many, or of who is left out. */
  draw: (top: Top, hideOwn: boolean) => void;
}

/** A list of players for the men and one for the women. Both lists on the page are made with this. */
function playerLists(
  { columns }: Page,
  { order, ...text }: SectionText & { order: string },
  pick: (gender: Gender) => readonly BestRow[],
  line: (row: BestRow, gender: Gender, index: number) => HTMLElement,
): PlayerLists {
  const lists = { men: el("ol", { className: "rows best-list" }), women: el("ol", { className: "rows best-list" }) };
  const { element, panels } = genderSection(columns, text, (gender) => lists[gender]);
  return {
    element,
    draw(top, hideOwn) {
      for (const gender of GENDERS) {
        const { rows, of } = shownRows(pick(gender), top, hideOwn);
        forgetImagesIn(lists[gender]);
        lists[gender].replaceChildren(
          ...(rows.length > 0
            ? rows.map((row, index) => line(row, gender, index))
            : [el("li", { className: "row-none", text: "Nobody." })]),
        );
        const panel = panels[gender];
        const all = countOf(of, "player", "players");
        if (panel) setCount(panel, rows.length < of ? `Top ${rows.length} of ${all}` : all, order);
      }
    },
  };
}

function highestRates(page: Page, key: ListKey): PlayerLists {
  const { data } = page;
  const { mark, counted, note, other, difference } = listText(key);
  const list = data.lists[key];
  return playerLists(
    page,
    {
      title: "Highest win rate",
      id: "win-rates",
      order: "highest win rate first",
      long: true,
      // With "All", the other lists are far down.
      tools: difference
        ? el("p", { className: "best-jump" }, [
            document.createTextNode("Further down: "),
            thinLink(lowerFirst(difference), `#${DIFFERENCES}`),
          ])
        : null,
      hints: [
        `The line in each bar is ${mark}. Players need ${list.minimum} or more ${counted}, and a match in the last ${data.active_days} days. Open a line to see the matches.`,
        note || null,
      ],
    },
    (gender) => list[gender],
    (row, gender, index) =>
      playerLine(
        page,
        key,
        gender,
        row,
        index,
        { value: percent(row.rate), line: recordLine(row, key), notes: [`${percent(row.other_rate)} ${other}`] },
        rateBar(row),
      ),
  );
}

/** The biggest differences between the two win rates. Null for finals and so on: there a difference is mostly luck. */
function differences(page: Page, key: ListKey): PlayerLists | null {
  const { data } = page;
  const { difference, drops, other, when } = listText(key);
  if (!difference) return null;
  const list = data.lists[key];
  const sorted = {
    men: byDifference(list.men, list.minimum, drops),
    women: byDifference(list.women, list.minimum, drops),
  };
  return playerLists(
    page,
    {
      title: difference,
      id: DIFFERENCES,
      long: true,
      order: drops ? "smallest drop first" : "biggest difference first",
      hints: [
        `The number is the win rate ${lowerFirst(when)} minus the one ${other}, in percentage points. "80% of 35" means 35 matches, 80% of them won. Players need ${list.minimum} or more matches against each, and a match in the last ${data.active_days} days. Part of a difference can be luck, the more so with few matches.`,
      ],
    },
    (gender) => sorted[gender],
    (row, gender, index) =>
      playerLine(page, key, gender, row, index, {
        value: formatSigned(differenceOf(row)),
        line: `${percent(row.rate)} of ${formatWhole(row.played)} ${versus(when)}`,
        notes: [`${percent(row.other_rate)} of ${formatWhole(row.other_played)} ${versus(other)}`],
      }),
  );
}

export function bestPage(app: HTMLElement, data: BestData, bar: HTMLElement): void {
  let list = listInAddress();
  // These two are for both sections.
  let top = topInAddress();
  let hideOwn = hidesOwn(list);
  const columns = genderSwitch(bar);
  const title = el("h1");
  const panels = el("div");
  const hideBox = el("div");
  const popup = matchesPopup(data, (player) =>
    // By ID, and those have only digits.
    /^\d+$/.test(player) ? panels.querySelector<HTMLElement>(`[data-player="${player}"] .photo`) : null,
  );
  const page: Page = { data, columns, open: popup.open };

  let sections: PlayerLists[] = [];
  const draw = (): void => {
    for (const section of sections) section.draw(top, hideOwn);
  };
  const showList = (): void => {
    title.textContent = listText(list).title;
    document.title = `${title.textContent} · PingPongStats`;
    const { own } = listText(list);
    hideOwn = hidesOwn(list);
    hideBox.replaceChildren(
      ...(own
        ? [
            switchControl(`Hide ${own}`, hideOwn, (on) => {
              hideOwn = on;
              saveOwn(list, on);
              draw();
            }),
          ]
        : []),
    );
    sections = [highestRates(page, list), differences(page, list)].filter((section) => section !== null);
    draw();
    panels.replaceChildren(...sections.map(({ element }) => element));
  };
  const tops = choiceGroup<Top>(
    "How many players",
    TOPS.map((value) => ({ value, label: value === "all" ? "All" : value })),
    top,
    (value) => {
      top = value;
      saveTop(top);
      draw();
    },
  );

  const groups: ChoiceGroup<ListKey>[] = [];
  const choices = (label: string, lists: typeof AGAINST): HTMLElement => {
    const group = choiceGroup(
      label,
      lists.map(({ key }) => ({ value: key, label: KIND_NAMES[key] })),
      list,
      (key) => {
        forgetOwn(); // That was about the list you leave.
        list = key;
        saveList(key);
        for (const each of groups) each.choose(key); // Only one of the two groups has a chosen button.
        showList();
      },
    );
    groups.push(group);
    return el("div", { className: "best-choice" }, [
      el("span", { text: label, attrs: { "aria-hidden": "true" } }),
      group.element,
    ]);
  };

  showList();
  app.replaceChildren(
    el("section", { className: "table-hero" }, [
      title,
      el("p", { className: "lead", text: `Rated singles matches since ${formatMonth(data.from)}.` }),
      el("div", { className: "controls" }, [
        choices("Against", AGAINST),
        choices("Under pressure", UNDER_PRESSURE),
        el("div", { className: "best-choice" }, [
          el("span", { text: "Show", attrs: { "aria-hidden": "true" } }),
          el("div", { className: "best-tools" }, [tops.element, hideBox]),
        ]),
      ]),
    ]),
    panels,
  );
  popup.restore();
}
