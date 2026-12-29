// Who wins most often against left-handers, in finals and so on. One choice in the header, and for
// it the highest win rates and, behind a second tab, who does better than against other opponents.
// A line opens the matches behind it.
//
// All of it comes from best.json (app/lib/best_against.py).

import { type ChoiceGroup, choiceGroup } from "@/components/choice-group";
import { choiceMenu } from "@/components/choice-menu";
import { type Fact, factParts, factRow, nameLink, PHOTO_SIZE } from "@/components/fact-rows";
import { genderSwitch } from "@/components/gender-columns";
import { lineList, listTabs, type PageList, ripple } from "@/components/list-tabs";
import { openOnTap, photoButton } from "@/components/player-pop";
import { preloadOnHover } from "@/components/preload-player";
import { podiumClass } from "@/components/rank-mark";
import { switchControl } from "@/components/switch-control";
import type { BestData, BestRow, Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { formatMonth, formatSigned, formatWhole } from "@/lib/format";
import { playerStatsUrl, playerUrl } from "@/lib/links";
import { isServeKind, KIND_NAMES, type MatchKind, SERVE_NAMES } from "@/stats/match-kinds";
import {
  byDifference,
  differenceOf,
  forgetOwn,
  hidesOwn,
  LIST_GROUPS,
  type ListGroup,
  type ListKey,
  listInAddress,
  listText,
  saveList,
  saveOwn,
  withoutOwn,
} from "./lists";
import { matchesPopup, percent, recordLine } from "./matches-popup";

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

/** The chosen opponents, and what both of their lists need. */
interface Choice {
  data: BestData;
  key: ListKey;
  hideOwn: boolean;
  /** "Hide left-handers". */
  tools: HTMLElement | null;
  /** The matches behind a line. The window grows out of the photo. */
  open: (list: MatchKind, player: string, photo: HTMLElement) => void;
}

/** One player: the name opens their page, the rest of the line their matches. On the lists of points
    there are no matches to show, so the whole line opens the Stats tab of the player. */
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
  const place = index + 1;
  if (isServeKind(key)) {
    const line = factRow({ player, gender, place, ...words }, playerStatsUrl(sk));
    if (bar) line.append(bar);
    preloadOnHover(line, sk, { chart: false });
    return el("li", { className: podiumClass(place), attrs: ripple(added) }, [line]);
  }
  const photo = photoButton(player, gender, PHOTO_SIZE);
  const name = nameLink(player, playerUrl(sk));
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

/** The lines of the lists of points are links as a whole. */
const listClass = (key: ListKey): string => (isServeKind(key) ? "best-list link-list" : "best-list");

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
      `The line in each bar is ${mark}. Players need ${formatWhole(list.minimum)} or more ${counted}, and a match in the last ${data.active_days} days. ${isServeKind(key) ? "Open a line to see more of the player." : "Open a line to see the matches."}`,
      note || null,
    ],
    pick: (gender) => withoutOwn(list[gender], hideOwn),
    className: listClass(key),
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
  const { difference, drops, other, when, unit = "matches" } = listText(key);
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
      `The number is the win rate ${lowerFirst(when)} minus the one ${other}, in percentage points. "80% of 35" means 35 ${unit}, 80% of them won. Players need ${formatWhole(list.minimum)} or more ${unit} ${unit === "points" ? "of" : "against"} each, and a match in the last ${data.active_days} days. Part of a difference can be luck, the more so with few matches.`,
    ],
    pick: (gender) => byDifference(withoutOwn(list[gender], hideOwn), list.minimum, drops),
    className: listClass(key),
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
      options.map(({ key: value }) => ({ value, label: isServeKind(value) ? SERVE_NAMES[value] : KIND_NAMES[value] })),
      key,
      pick,
    );
    buttons.push(group);
    return el("div", { className: "best-choice" }, [
      el("span", { text: label, attrs: { "aria-hidden": "true" } }),
      group.element,
    ]);
  };
  // Nine buttons fill a whole phone. There the same choice is a menu, so the list starts higher up.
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
  // "list" in the address is the choice in the header here.
  const lists = listTabs(genderSwitch(bar), pageLists(), { key: "by" });
  app.replaceChildren(
    el("section", { className: "table-hero" }, [
      title,
      el("p", { className: "lead", text: `Rated singles matches since ${formatMonth(data.from)}.` }),
      el("div", { className: "controls" }, [...LIST_GROUPS.map(choices), menu]),
    ]),
    lists.element,
  );
  popup.restore();
}
