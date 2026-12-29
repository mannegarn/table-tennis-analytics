// Who wins most often against left-handers, in finals and so on. One choice in the header, and for
// it the highest win rates and, behind a second tab, who does better than against other opponents.
// A line opens the matches behind it.
//
// All of it comes from best.json (app/lib/best_against.py).

import { type ChoiceGroup, choiceGroup } from "@/components/choice-group";
import { type Fact, factParts, nameLink, PHOTO_SIZE } from "@/components/fact-rows";
import { genderSwitch } from "@/components/gender-columns";
import { lineList, listTabs, type PageList, ripple } from "@/components/list-tabs";
import { openOnTap, photoButton } from "@/components/player-pop";
import { preloadOnHover } from "@/components/preload-player";
import { podiumClass } from "@/components/rank-mark";
import { switchControl } from "@/components/switch-control";
import type { BestData, BestRow, Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { formatMonth, formatSigned, formatWhole } from "@/lib/format";
import { playerUrl } from "@/lib/links";
import { KIND_NAMES } from "@/stats/match-kinds";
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
  UNDER_PRESSURE,
  withoutOwn,
} from "./lists";
import { matchesPopup, percent, recordLine } from "./matches-popup";

/** Short enough for one line on a phone. */
const versus = (text: string): string => text.replace(/^against/i, "vs");

/** "Against left-handers" in the middle of a sentence. */
const lowerFirst = (text: string): string => text.charAt(0).toLowerCase() + text.slice(1);

/** The win rate as a bar, with a line at the one to compare it with. The row says both in words. */
function rateBar({ rate, other_rate }: BestRow): HTMLElement {
  const fill = el("i");
  fill.style.width = `${rate}%`;
  const mark = el("b");
  mark.style.left = `${other_rate}%`;
  return el("span", { className: "rate-bar", attrs: { "aria-hidden": "true" } }, [fill, mark]);
}

/** The chosen opponents, and what both of their lists need. */
interface Choice {
  data: BestData;
  key: ListKey;
  hideOwn: boolean;
  /** "Hide left-handers". */
  tools: HTMLElement | null;
  /** The matches behind a line. The window grows out of the photo. */
  open: (list: ListKey, player: string, photo: HTMLElement) => void;
}

/** One player: the name opens their page, the rest of the line their matches. */
function playerLine(
  { data, key, open }: Choice,
  { player: sk }: BestRow,
  gender: Gender,
  index: number,
  added: number,
  words: Pick<Fact, "value" | "line" | "notes">,
  bar: HTMLElement | null = null,
): HTMLElement {
  const player = data.players[sk];
  if (!player) return el("li"); // The export has everyone who is on a list.
  const photo = photoButton(player, gender, PHOTO_SIZE);
  const name = nameLink(player, playerUrl(sk));
  const place = index + 1;
  const row = el("li", { className: `row fact-row ${podiumClass(place)}`.trim(), attrs: ripple(added) }, [
    ...factParts({ player, gender, place, photo, name, ...words }),
    bar,
  ]);
  row.dataset.player = sk;
  preloadOnHover(row, sk, { chart: false });
  openOnTap(row, photo, () => open(key, sk, photo));
  return row;
}

const PLAYERS = ["player", "players"] as const;

function highestRates(choice: Choice): PageList {
  const { data, key, hideOwn, tools } = choice;
  const { mark, counted, note, other, when } = listText(key);
  const list = data.lists[key];
  return lineList({
    id: "win-rate",
    tab: "Highest win rate",
    intro: `The highest win rates ${lowerFirst(when)}.`,
    of: PLAYERS,
    order: "highest win rate first",
    tools,
    hints: [
      `The line in each bar is ${mark}. Players need ${list.minimum} or more ${counted}, and a match in the last ${data.active_days} days. Open a line to see the matches.`,
      note || null,
    ],
    pick: (gender) => withoutOwn(list[gender], hideOwn),
    className: "best-list",
    empty: "Nobody.",
    line: (row, gender, index, added) =>
      playerLine(
        choice,
        row,
        gender,
        index,
        added,
        { value: percent(row.rate), line: recordLine(row, key), notes: [`${percent(row.other_rate)} ${other}`] },
        rateBar(row),
      ),
  });
}

/** The biggest differences between the two win rates. Null for finals and so on: there a difference is mostly luck. */
function differences(choice: Choice): PageList | null {
  const { data, key, hideOwn, tools } = choice;
  const { difference, drops, other, when } = listText(key);
  if (!difference) return null;
  const list = data.lists[key];
  return lineList({
    id: "difference",
    tab: drops ? "Smallest drop" : "Biggest difference",
    intro: `${difference}.`,
    of: PLAYERS,
    order: drops ? "smallest drop first" : "biggest difference first",
    tools,
    hints: [
      `The number is the win rate ${lowerFirst(when)} minus the one ${other}, in percentage points. "80% of 35" means 35 matches, 80% of them won. Players need ${list.minimum} or more matches against each, and a match in the last ${data.active_days} days. Part of a difference can be luck, the more so with few matches.`,
    ],
    pick: (gender) => byDifference(withoutOwn(list[gender], hideOwn), list.minimum, drops),
    className: "best-list",
    empty: "Nobody.",
    line: (row, gender, index, added) =>
      playerLine(choice, row, gender, index, added, {
        value: formatSigned(differenceOf(row)),
        line: `${percent(row.rate)} of ${formatWhole(row.played)} ${versus(when)}`,
        notes: [`${percent(row.other_rate)} of ${formatWhole(row.other_played)} ${versus(other)}`],
      }),
  });
}

export function bestPage(app: HTMLElement, data: BestData, bar: HTMLElement): void {
  let key = listInAddress();
  let hideOwn = hidesOwn(key);
  const popup = matchesPopup(data, (player) =>
    // By ID, and those have only digits.
    /^\d+$/.test(player) ? app.querySelector<HTMLElement>(`[data-player="${player}"] .photo`) : null,
  );

  const title = el("h1");
  const describe = (): void => {
    title.textContent = listText(key).title;
    document.title = `${title.textContent} · PingPongStats`;
  };
  /** For both tabs, so it is one switch that goes along. */
  let hideSwitch: HTMLElement | null = null;
  const makeSwitch = (): void => {
    const { own } = listText(key);
    hideSwitch = own
      ? switchControl(`Hide ${own}`, hideOwn, (on) => {
          hideOwn = on;
          saveOwn(key, on);
          lists.redraw(pageLists());
        })
      : null;
  };
  const pageLists = (): PageList[] => {
    const choice: Choice = { data, key, hideOwn, tools: hideSwitch, open: popup.open };
    return [highestRates(choice), differences(choice)].filter((list) => list !== null);
  };

  const groups: ChoiceGroup<ListKey>[] = [];
  const choices = (label: string, options: typeof AGAINST): HTMLElement => {
    const group = choiceGroup(
      label,
      options.map((option) => ({ value: option.key, label: KIND_NAMES[option.key] })),
      key,
      (picked) => {
        forgetOwn(); // That was about the list you leave.
        key = picked;
        hideOwn = hidesOwn(key);
        saveList(key);
        for (const each of groups) each.choose(key); // Only one of the two groups has a chosen button.
        describe();
        makeSwitch();
        lists.redraw(pageLists());
      },
    );
    groups.push(group);
    return el("div", { className: "best-choice" }, [
      el("span", { text: label, attrs: { "aria-hidden": "true" } }),
      group.element,
    ]);
  };

  describe();
  makeSwitch();
  // "list" in the address is the choice in the header here.
  const lists = listTabs(genderSwitch(bar), pageLists(), { key: "by" });
  app.replaceChildren(
    el("section", { className: "table-hero" }, [
      title,
      el("p", { className: "lead", text: `Rated singles matches since ${formatMonth(data.from)}.` }),
      el("div", { className: "controls" }, [choices("Against", AGAINST), choices("Under pressure", UNDER_PRESSURE)]),
    ]),
    lists.element,
  );
  popup.restore();
}
