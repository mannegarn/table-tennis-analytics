// Who wins most often against left-handers, in finals and so on: one choice in the header, and the
// men and women with the highest win rates for it. A line opens the matches behind it.
//
// All of it comes from best.json (app/lib/best_against.py).

import { type ChoiceGroup, choiceGroup } from "@/components/choice-group";
import { controlRow } from "@/components/control-row";
import { type Fact, factParts, PHOTO_SIZE } from "@/components/fact-rows";
import { type GenderSwitch, genderSwitch, innerPanel } from "@/components/gender-columns";
import { infoHint, infoPanel } from "@/components/info-panel";
import { openOnTap, photoButton } from "@/components/player-pop";
import { flagInList } from "@/components/player-ui";
import { preloadOnHover } from "@/components/preload-player";
import { switchControl } from "@/components/switch-control";
import type { BestData, BestRow, Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { formatMonth, formatSigned } from "@/lib/format";
import { forgetImagesIn, renderInChunks } from "@/lib/lazy";
import { playerUrl } from "@/lib/links";
import { savedPlace } from "@/lib/place";
import { KIND_NAMES } from "@/stats/match-kinds";
import { GENDER_LABEL, GENDERS } from "@/stats/players";
import {
  AGAINST,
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

/** Rows drawn at a time when the list shows "All". */
const CHUNK_SIZE = 50;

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
  words: Pick<Fact, "value" | "line" | "notes">,
  bar: HTMLElement | null = null,
): HTMLElement {
  const player = data.players[sk];
  if (!player) return el("li"); // The export has everyone who is on a list.
  const photo = photoButton(player, gender, PHOTO_SIZE);
  const name = el("span", { className: "flag-name" }, [
    flagInList(player),
    el("a", { className: "fact-name", text: player.name, attrs: { href: playerUrl(sk) } }),
  ]);
  const row = el("div", { className: "fact-row" }, [...factParts({ player, gender, photo, name, ...words }), bar]);
  row.dataset.player = sk;
  preloadOnHover(row, sk, { chart: false });
  openOnTap(row, photo, () => open(list, sk, photo));
  return el("li", {}, [row]);
}

function highestRates(page: Page, key: ListKey): HTMLElement {
  const { data, columns } = page;
  const text = listText(key);
  const list = data.lists[key];
  let top = topInAddress();
  let hideOwn = hidesOwn(key);

  const sides = GENDERS.map((gender) => {
    const lines = el("ol", { className: "link-list best-list rows" });
    return { gender, lines, panel: innerPanel(gender, lines), stop: (): void => {} };
  });
  function draw(firstChunk = 0): void {
    for (const side of sides) {
      const { gender, lines, panel } = side;
      const { rows, of } = shownRows(list[gender], top, hideOwn);
      side.stop();
      forgetImagesIn(lines);
      lines.replaceChildren();
      panel.heading.textContent = `${GENDER_LABEL[gender]}, ${rows.length < of ? `top ${rows.length} of ${of}` : `all ${of}`}`;
      side.stop = renderInChunks({
        list: lines,
        items: rows,
        chunkSize: CHUNK_SIZE,
        firstChunk,
        renderItem: (row) =>
          playerLine(
            page,
            key,
            gender,
            row,
            {
              value: percent(row.rate),
              line: recordLine(row, key),
              notes: [`${percent(row.other_rate)} ${text.other}`],
            },
            rateBar(row),
          ),
      });
    }
  }
  // Back on the page: as many lines as there were, so the place is there again (lib/place.ts).
  draw(Math.max(0, ...(savedPlace()?.rows ?? [])));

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
  const [men, women] = sides.map(({ panel }) => panel) as [(typeof sides)[0]["panel"], (typeof sides)[0]["panel"]];
  return infoPanel("Highest win rate", [
    el("div", { className: "best-tools" }, [
      controlRow("Top", tops.element),
      text.own
        ? switchControl(`Hide ${text.own}`, hideOwn, (on) => {
            hideOwn = on;
            saveOwn(key, on);
            draw();
          })
        : null,
    ]),
    columns.add({ men, women }).element,
    infoHint(
      `The line in each bar is ${text.mark}. Players need ${list.minimum} or more ${text.counted}, and a match in the last ${data.active_days} days. Open a line to see the matches.`,
    ),
    text.note ? infoHint(text.note) : null,
  ]);
}

/** Only for left-handers. Why not for the others: GAP_KIND in app/lib/best_against.py. */
function leftHanderGaps(page: Page): HTMLElement {
  const { data, columns } = page;
  const panel = (gender: Gender) => {
    const lines = data.left_hander_gaps[gender].map((row) =>
      playerLine(page, "left_handers", gender, row, {
        value: formatSigned(row.rate - row.other_rate),
        line: `${percent(row.rate)} against left-handers`,
        notes: [`${percent(row.other_rate)} against right-handers`],
      }),
    );
    return innerPanel(gender, el("ol", { className: "link-list best-list" }, lines));
  };
  return infoPanel("Much better against left-handers than right-handers", [
    columns.add({ men: panel("men"), women: panel("women") }).element,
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
  const popup = matchesPopup(data, (player) =>
    // By ID, and those have only digits.
    /^\d+$/.test(player) ? panels.querySelector<HTMLElement>(`[data-player="${player}"] .photo`) : null,
  );
  const page: Page = { data, columns, open: popup.open };

  const showList = (): void => {
    title.textContent = listText(list).title;
    document.title = `${title.textContent} · PingPongStats`;
    panels.replaceChildren(highestRates(page, list), ...(list === "left_handers" ? [leftHanderGaps(page)] : []));
  };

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
      el("div", { className: "controls" }, [choices("Against", AGAINST), choices("Under pressure", UNDER_PRESSURE)]),
    ]),
    panels,
  );
  popup.restore();
}
