// Who wins most often against left-handers, in finals and so on: one choice in the header,
// and the best ten men and women for it.
//
// All of it comes from best.json (app/lib/best_against.py).

import { type ChoiceGroup, choiceGroup } from "@/components/choice-group";
import { factParts } from "@/components/fact-rows";
import { type GenderSwitch, genderSwitch, innerPanel } from "@/components/gender-columns";
import { infoHint, infoPanel } from "@/components/info-panel";
import type { BestData, BestRow, Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDecimal, formatMonth, formatSigned } from "@/lib/format";
import { playerUrl } from "@/lib/links";
import { GENDER_LABEL } from "@/stats/players";
import { AGAINST, type ListKey, listInAddress, listText, saveList, UNDER_PRESSURE } from "./lists";

/** Always one decimal, so the numbers in a list line up. */
const percent = (rate: number): string => `${formatDecimal(rate)}%`;

/** "41 wins, 6 losses". At deuce it is sets that are won and lost. */
export function recordLine({ played, won }: Pick<BestRow, "played" | "won">, list: ListKey): string {
  const lost = played - won;
  if (list === "deuce") return `${won} sets won, ${lost} lost`;
  return `${won} ${won === 1 ? "win" : "wins"}, ${lost} ${lost === 1 ? "loss" : "losses"}`;
}

/** The win rate as a bar, with a line at the one to compare it with. The row says both in words. */
function rateBar({ rate, other_rate }: BestRow): HTMLElement {
  const fill = el("i");
  fill.style.width = `${rate}%`;
  const mark = el("b");
  mark.style.left = `${other_rate}%`;
  return el("span", { className: "rate-bar", attrs: { "aria-hidden": "true" } }, [fill, mark]);
}

function playerLists(
  columns: GenderSwitch,
  data: BestData,
  rows: (gender: Gender) => BestRow[],
  title: (gender: Gender) => string,
  row: (row: BestRow, player: BestData["players"][string], gender: Gender) => (HTMLElement | null)[],
): HTMLElement {
  const panel = (gender: Gender) => {
    const lines = rows(gender).flatMap((r) => {
      const player = data.players[r.player];
      if (!player) return [];
      const link = el(
        "a",
        { className: "fact-row", attrs: { href: playerUrl(player.player_sk) } },
        row(r, player, gender),
      );
      return [el("li", {}, [link])];
    });
    return innerPanel(gender, el("ol", { className: "link-list best-list" }, lines), title(gender));
  };
  return columns.add({ men: panel("men"), women: panel("women") }).element;
}

function highestRates(data: BestData, key: ListKey, columns: GenderSwitch): HTMLElement {
  const text = listText(key);
  const list = data.lists[key];
  return infoPanel("Highest win rate", [
    playerLists(
      columns,
      data,
      (gender) => list[gender].rows,
      (gender) => {
        const { qualified, rows } = list[gender];
        return qualified > rows.length
          ? `${GENDER_LABEL[gender]}, top ${rows.length} of ${qualified}`
          : GENDER_LABEL[gender];
      },
      (row, player, gender) => [
        ...factParts({
          player,
          gender,
          value: percent(row.rate),
          line: recordLine(row, key),
          notes: [text.other(percent(row.other_rate))],
        }),
        rateBar(row),
      ],
    ),
    infoHint(
      `The line in each bar is ${text.mark}. Players need ${list.minimum} or more ${text.counted}, and a match in the last ${data.active_days} days.`,
    ),
    text.note ? infoHint(text.note) : null,
  ]);
}

/** Only for left-handers. Why not for the others: GAP_KIND in app/lib/best_against.py. */
function leftHanderGaps(data: BestData, columns: GenderSwitch): HTMLElement {
  return infoPanel("Much better against left-handers than right-handers", [
    playerLists(
      columns,
      data,
      (gender) => data.left_hander_gaps[gender],
      (gender) => GENDER_LABEL[gender],
      (row, player, gender) =>
        factParts({
          player,
          gender,
          value: formatSigned(row.rate - row.other_rate),
          line: `${percent(row.rate)} against left-handers`,
          notes: [`${percent(row.other_rate)} against right-handers`],
        }),
    ),
    infoHint(
      `The number is the difference between the two win rates. Players need ${data.lists.left_handers.minimum} or more matches against each, and a match in the last ${data.active_days} days. Part of a difference can be luck.`,
    ),
  ]);
}

export function bestPage(app: HTMLElement, data: BestData, bar: HTMLElement): void {
  let list = listInAddress();
  const columns = genderSwitch(bar);
  const title = el("h1");
  const panels = el("div");

  const showList = (): void => {
    title.textContent = listText(list).title;
    document.title = `${title.textContent} · PingPongStats`;
    panels.replaceChildren(
      highestRates(data, list, columns),
      ...(list === "left_handers" ? [leftHanderGaps(data, columns)] : []),
    );
  };

  const groups: ChoiceGroup<ListKey>[] = [];
  const choices = (label: string, lists: typeof AGAINST): HTMLElement => {
    const group = choiceGroup(
      label,
      lists.map(({ key, label: text }) => ({ value: key, label: text })),
      list,
      (key) => {
        list = key;
        for (const each of groups) each.choose(key); // Only one of the two groups has a chosen button.
        showList();
        saveList(key);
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
      el("div", { className: "controls" }, [choices("Against", AGAINST), choices("Under pressure", UNDER_PRESSURE)]),
    ]),
    panels,
  );
}
