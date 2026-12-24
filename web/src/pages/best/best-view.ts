// Who wins most often against left-handers, in finals and so on: one choice in the header,
// and the best ten men and women for it.
//
// All of it comes from best.json (app/lib/best_against.py).

import { type ChoiceGroup, choiceGroup } from "@/components/choice-group";
import { factParts } from "@/components/fact-rows";
import { infoHint, infoPair, infoPanel } from "@/components/info-panel";
import type { BestData, BestRow, Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDecimal, formatMonth, formatSigned } from "@/lib/format";
import { playerUrl } from "@/lib/links";
import { GENDER_LABEL, GENDERS } from "@/stats/players";
import { AGAINST, type ListKey, listText, UNDER_PRESSURE, type View, viewFromQuery, viewToQuery } from "./lists";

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
  data: BestData,
  rows: (gender: Gender) => BestRow[],
  title: (gender: Gender) => string,
  row: (row: BestRow, player: BestData["players"][string], gender: Gender) => (HTMLElement | null)[],
): HTMLElement {
  return infoPair(
    GENDERS.map((gender) =>
      el("div", { className: `best-${gender}` }, [
        el("h3", { text: title(gender) }),
        el(
          "ol",
          { className: "link-list best-list" },
          rows(gender).flatMap((r) => {
            const player = data.players[r.player];
            if (!player) return [];
            const link = el(
              "a",
              { className: "fact-row", attrs: { href: playerUrl(player.player_sk) } },
              row(r, player, gender),
            );
            return [el("li", {}, [link])];
          }),
        ),
      ]),
    ),
  );
}

/** genders is the Men / Women switch of small screens. */
function highestRates(data: BestData, key: ListKey, genders: HTMLElement): HTMLElement {
  const text = listText(key);
  const list = data.lists[key];
  return infoPanel(
    "Highest win rate",
    [
      genders,
      playerLists(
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
        `Players with ${list.minimum} or more ${text.counted}, and a match in the last ${data.active_days} days. The line in each bar is ${text.mark}. ${text.note}`.trim(),
      ),
    ],
    { className: "best-top" },
  );
}

/** Only for left-handers. Why not for the others: GAP_KIND in app/lib/best_against.py. */
function leftHanderGaps(data: BestData): HTMLElement {
  return infoPanel("Much better against left-handers than right-handers", [
    playerLists(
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
      "The number is the difference between the two win rates. The same players count as above. Part of a difference can be luck.",
    ),
  ]);
}

export function bestPage(app: HTMLElement, data: BestData): void {
  const view: View = viewFromQuery(location.search);
  const title = el("h1");
  const panels = el("div");

  const showList = (): void => {
    title.textContent = listText(view.list).title;
    document.title = `PingPongStats · ${title.textContent}`;
    panels.replaceChildren(
      highestRates(data, view.list, genders.element),
      ...(view.list === "left_handers" ? [leftHanderGaps(data)] : []),
    );
  };
  const saveView = (): void => {
    const query = viewToQuery(view);
    history.replaceState(history.state, "", query ? `?${query}` : location.pathname);
  };

  const groups: ChoiceGroup<ListKey>[] = [];
  const choices = (label: string, lists: typeof AGAINST): HTMLElement => {
    const group = choiceGroup(
      label,
      lists.map(({ key, label: text }) => ({ value: key, label: text })),
      view.list,
      (key) => {
        view.list = key;
        for (const each of groups) each.choose(key); // Only one of the two groups has a chosen button.
        showList();
        saveView();
      },
    );
    groups.push(group);
    return el("div", { className: "best-choice" }, [
      el("span", { text: label, attrs: { "aria-hidden": "true" } }),
      group.element,
    ]);
  };

  // Small screens show one of the two lists.
  const genders = choiceGroup(
    "Which list",
    GENDERS.map((gender) => ({ value: gender, label: GENDER_LABEL[gender] })),
    view.show,
    (gender) => {
      view.show = gender;
      app.dataset.show = gender;
      saveView();
    },
  );
  genders.element.classList.add("best-genders");
  app.dataset.show = view.show;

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
