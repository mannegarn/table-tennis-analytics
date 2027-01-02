// Who wins most often against left-handers, in finals and so on. One choice in the header, and for
// it up to three tabs: the highest win rates, who is strongest (strongest.ts), and who does better
// than against other opponents.
// A line opens the matches behind it.
//
// All of it comes from best.json (app/lib/best_against.py, serve_points.py, strongest.py and
// matchup_ratings.py).

import { type ChoiceGroup, choiceGroup } from "@/components/choice-group";
import { choiceMenu } from "@/components/choice-menu";
import { genderSwitch } from "@/components/gender-columns";
import { lineList, listTabs, type PageList } from "@/components/list-tabs";
import { switchControl } from "@/components/switch-control";
import type { BestData, BestRow } from "@/data/types";
import { el } from "@/lib/dom";
import { formatMonth, formatSigned, formatWhole } from "@/lib/format";
import { isServeKind } from "@/stats/match-kinds";
import {
  BUTTON_NAMES,
  byDifference,
  differenceOf,
  explainedBy,
  forgetOwn,
  hidesOwn,
  isUnitKind,
  LIST_GROUPS,
  type ListGroup,
  type ListKey,
  listInAddress,
  listText,
  listTitle,
  saveList,
  saveOwn,
  withoutOwn,
} from "./lists";
import { matchesPopup, percent, recordLine } from "./matches-popup";
import { type Choice, listClass, PLAYERS, playerLine } from "./player-line";
import { strongest, strongestByUnit } from "./strongest";

/** "Against left-handers" in the middle of a sentence. */
const lowerFirst = (text: string): string => text.charAt(0).toLowerCase() + text.slice(1);

/** The same, short enough for one line on a phone: "vs left-handers", "serving". */
const versus = (text: string): string =>
  lowerFirst(text)
    .replace(/^against/, "vs")
    .replace(/^when /, "");

/** The win rate as a bar, with a line at the one to compare it with. The row says both in words. */
function rateBar({ rate, other_rate }: BestRow): HTMLElement {
  const fill = el("i");
  fill.style.width = `${rate}%`;
  const mark = el("b");
  mark.style.left = `${other_rate}%`;
  return el("span", { className: "rate-bar", attrs: { "aria-hidden": "true" } }, [fill, mark]);
}

function highestRates(choice: Choice): PageList {
  const { data, key, hideOwn, tools } = choice;
  const { mark, counted, note, other, when } = listText(key);
  const list = data.lists[key];
  return lineList({
    id: "win-rate",
    explained: explainedBy(key),
    tab: "Win rate", // Short, so three tabs fit on a phone.
    intro: `The highest win rates ${lowerFirst(when)}.`,
    plainIntro: true,
    of: PLAYERS,
    order: "highest win rate first",
    tools,
    hints: [
      `The line in each bar is ${mark}. Players need ${formatWhole(list.minimum)} or more ${counted}, and a match in the last ${data.active_days} days. ${isServeKind(key) ? "Open a line to see more of the player." : "Open a line to see the matches."}`,
      note || null,
    ],
    pick: (gender) => withoutOwn(list[gender], hideOwn),
    playersOf: ({ player }) => player,
    className: listClass(key),
    empty: "Nobody.",
    line: (row, gender, index, added) =>
      playerLine(
        choice,
        row.player,
        gender,
        index,
        added,
        { value: percent(row.rate), line: recordLine(row, key), notes: [`${percent(row.other_rate)} ${other}`] },
        rateBar(row),
      ),
  });
}

/** Both ends of the differences between the two win rates. None for finals and so on: there a difference is mostly luck. */
function differences(choice: Choice, side: "better" | "worse"): PageList | null {
  const { data, key, hideOwn, tools } = choice;
  const { differences: titles, drops = false, gains = false, other, when, unit = "matches" } = listText(key);
  if (!titles) return null;
  const list = data.lists[key];
  /** What the list has: gains if everyone gains, drops if nearly everyone drops. */
  const [size, what] = [
    (side === "worse" && gains) || (side === "better" && drops) ? "smallest" : "biggest",
    drops || (side === "worse" && !gains) ? "drop" : "gain",
  ];
  return lineList({
    id: side === "better" ? "difference" : "worse",
    explained: explainedBy(key),
    tab: side === "better" ? "Better" : "Worse",
    intro: `${titles[side]}.`,
    of: PLAYERS,
    order: `${size} ${what} first`,
    tools,
    hints: [
      `The number is the difference between the two win rates, in percentage points. Players need ${formatWhole(list.minimum)} or more ${unit} of each kind, and a match in the last ${data.active_days} days. With few matches a difference can easily be luck.`,
    ],
    pick: (gender) => byDifference(withoutOwn(list[gender], hideOwn), list.minimum, side, drops || gains),
    playersOf: ({ player }) => player,
    className: listClass(key),
    empty: "Nobody.",
    line: (row, gender, index, added) =>
      playerLine(choice, row.player, gender, index, added, {
        value: formatSigned(differenceOf(row)),
        valueNote: "%\u00a0points", // In one line, also on a phone.
        line: `${percent(row.rate)} of ${formatWhole(row.played)} ${versus(when)}`,
        notes: [`${percent(row.other_rate)} of ${formatWhole(row.other_played)} ${versus(other)}`],
      }),
  });
}

export function bestPage(app: HTMLElement, data: BestData): void {
  let key = listInAddress();
  let hideOwn = hidesOwn(key);
  const popup = matchesPopup(data, (player) =>
    // By ID, and those have only digits.
    /^\d+$/.test(player) ? app.querySelector<HTMLElement>(`[data-player="${player}"] .photo`) : null,
  );

  const title = el("h1");
  const describe = (): void => {
    title.textContent = listTitle(key);
    document.title = `${title.textContent} · PingPongStats`;
  };
  /** For all tabs, so it is one switch that goes along. */
  let hideSwitch: HTMLElement | null = null;
  const makeSwitch = (): void => {
    const own = isUnitKind(key) ? undefined : listText(key).own;
    hideSwitch = own
      ? switchControl(`Hide ${own}`, hideOwn, (on) => {
          hideOwn = on;
          saveOwn(key, on);
          lists.redraw(pageLists());
        })
      : null;
  };
  const pageLists = (): PageList[] => {
    if (isUnitKind(key)) return [strongestByUnit({ data, open: popup.open }, key)];
    const choice: Choice = { data, key, hideOwn, tools: hideSwitch, open: popup.open };
    return [
      highestRates(choice),
      strongest(choice),
      differences(choice, "better"),
      differences(choice, "worse"),
    ].filter((list) => list !== null);
  };

  const buttons: ChoiceGroup<ListKey>[] = [];
  const pick = (picked: ListKey): void => {
    forgetOwn(); // That was about the list you leave.
    key = picked;
    hideOwn = hidesOwn(key);
    saveList(key);
    for (const group of buttons) group.choose(key); // Only one of the groups has a chosen button.
    menu.value = key;
    describe();
    makeSwitch();
    lists.redraw(pageLists());
  };
  /** One row of buttons with its name above it. */
  const choices = ({ label, lists: options }: ListGroup): HTMLElement => {
    const group = choiceGroup(
      label,
      options.map(({ key: value }) => ({ value, label: BUTTON_NAMES[value] })),
      key,
      pick,
    );
    buttons.push(group);
    return el("div", { className: "best-choice" }, [
      el("span", { text: label, attrs: { "aria-hidden": "true" } }),
      group.element,
    ]);
  };
  // Eleven buttons fill a whole phone. There the same choice is a menu, so the list starts higher up.
  const menu = choiceMenu(
    "List",
    LIST_GROUPS.map(({ label, lists: options }) => ({
      label,
      options: options.map(({ key: value, when }) => ({ value, text: when })),
    })),
    key,
    (value) => pick(value as ListKey),
  );

  describe();
  makeSwitch();
  const head = el("section", { className: "page-head" }, [
    title,
    el("p", { className: "lead", text: `Rated singles matches since ${formatMonth(data.from)}.` }),
    el("div", { className: "controls" }, [...LIST_GROUPS.map(choices), menu]),
  ]);
  // "list" in the address is the choice in the header here.
  const lists = listTabs(genderSwitch(), pageLists(), { key: "by", head });
  app.replaceChildren(head, lists.element);
  popup.restore();
}
