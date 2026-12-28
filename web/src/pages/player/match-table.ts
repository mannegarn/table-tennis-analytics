// The Matches tab: every rated match of a player, in a table that scrolls on its own. It can show
// only those of one competition, round, year or kind (match-filter.ts), with their sums above it.

import { choiceGroup } from "@/components/choice-group";
import { fadeWhileMore } from "@/components/scroll-row";
import { orderButton, scrollBox } from "@/components/scroll-table";
import type { HistoryPoint, PlayerEntry, Players } from "@/data/types";
import { el } from "@/lib/dom";
import { formatChance, formatDate, formatPercent, formatScore, formatSigned } from "@/lib/format";
import { forgetImagesIn, renderInChunks } from "@/lib/lazy";
import { h2hUrl } from "@/lib/links";
import { savedPlace } from "@/lib/place";
import { recordText } from "@/stats/players";
import {
  filterFromQuery,
  filterMatches,
  filterToQuery,
  isFiltered,
  type MatchFilter,
  matchFacts,
  yearsOf,
} from "./match-filter";
import { matchRow, matchTable } from "./match-row";

/** Rows are added while you scroll: 400 at once stop a slow phone for a second. */
const CHUNK_SIZE = 40;
/** No row is lower than this, in px. */
const MIN_ROW_HEIGHT = 40;

/** One fact about the chosen matches: small label, number, small note. */
function fact(label: string, value: (Node | string)[], note: string, className = ""): HTMLElement {
  return el("div", { className: "m-fact" }, [
    el("span", { className: "m-fact-label", text: label }),
    el(
      "strong",
      { className: `num ${className}`.trim() },
      value.map((part) => (typeof part === "string" ? document.createTextNode(part) : part)),
    ),
    el("small", { text: note }),
  ]);
}

function facts(player: PlayerEntry, points: HistoryPoint[]): HTMLElement[] {
  const { wins, losses, change, surprise } = matchFacts(points);
  const decided = wins + losses;
  return [
    fact(
      "Won",
      [decided > 0 ? formatPercent((100 * wins) / decided) : "–"],
      recordText({ matches: points.length, wins, losses }),
    ),
    fact("Rating change", [formatSigned(change)], "In these matches together", change >= 0 ? "up" : "down"),
    ...(surprise
      ? [
          fact(
            "Most surprising win",
            [
              el("a", {
                text: surprise.opponent,
                attrs: { href: h2hUrl(player.player_sk, surprise.opponent_sk) },
              }),
              ` ${formatScore(surprise.score)}`,
            ],
            `${formatChance(surprise.expected_win ?? 0)} chance to win, ${formatDate(surprise.date)}`,
          ),
        ]
      : []),
  ];
}

export interface MatchList {
  element: HTMLElement;
  /** Draw the rows for the first time. */
  draw: () => HTMLElement;
  /** The address has other matches now. */
  readAddress: () => void;
  /** Put the choices into an address. */
  toQuery: (params: URLSearchParams) => void;
  /** For after a tap on a link to the list: the heading says what it shows. */
  focus: () => void;
}

export function allMatches(players: Players, player: PlayerEntry, points: HistoryPoint[]): MatchList {
  const count = points.length;
  let isDrawn = false;
  let filter = filterFromQuery(location.search, points);
  // The history is oldest first. The newest match goes on top, unless the
  // address asks for first to last.
  const orderInAddress = (): boolean => new URLSearchParams(location.search).get("order") === "first";
  let firstToLast = orderInAddress();

  function toQuery(params: URLSearchParams): void {
    filterToQuery(params, filter);
    if (firstToLast) params.set("order", "first");
    else params.delete("order");
  }
  function save(): void {
    const url = new URL(location.href);
    toQuery(url.searchParams);
    history.replaceState(history.state, "", url);
  }

  const { table, body } = matchTable();
  const box = scrollBox(table, "All rated matches");
  const heading = el("h2", { attrs: { tabindex: "-1", "aria-live": "polite" } });
  const chipBox = el("div", { className: "m-chips" });
  const yearBox = el("div", { className: "m-years" });
  const factBox = el("div", { className: "m-facts" });

  let stopChunks = (): void => {};
  /** Draw at least this many rows. */
  function drawRows(atLeast = 0): void {
    stopChunks();
    forgetImagesIn(body);
    body.replaceChildren();
    const shown = filterMatches(points, filter);
    stopChunks = renderInChunks({
      list: body,
      items: firstToLast ? shown : shown.reverse(),
      chunkSize: CHUNK_SIZE,
      firstChunk: atLeast,
      root: box,
      after: table,
      rootMargin: "600px 0px",
      renderItem: (point) => matchRow(players, player, point),
    });
  }

  function draw(atLeast = 0): void {
    const shown = filterMatches(points, filter);
    const all = count === 1 ? "1 rated match" : `All ${count} rated matches`;
    heading.textContent = isFiltered(filter) ? `${shown.length} of ${count} rated matches` : all;
    factBox.replaceChildren(...(isFiltered(filter) ? facts(player, shown) : []));
    drawRows(atLeast);
    box.scrollTop = 0;
  }

  /** The chosen competition, round or kind as "Bundesliga ×", and the years to choose from. */
  function drawChoices(): void {
    const chips = (["league", "round", "kind"] as const).flatMap((key) => {
      const name = filter[key];
      if (name === null) return [];
      const chip = el("button", { className: "order-btn", attrs: { type: "button", "aria-label": `Remove ${name}` } }, [
        el("span", { text: name }),
        el("span", { className: "m-chip-x", text: "×", attrs: { "aria-hidden": "true" } }),
      ]);
      chip.addEventListener("click", () => {
        show({ ...filter, [key]: null });
        save();
        heading.focus({ preventScroll: true }); // The chip is gone, so the focus needs a place.
      });
      return [chip];
    });
    // Only years with a match for the other choices, so the list is never empty.
    const years = yearsOf(filterMatches(points, { ...filter, year: null }));
    const choice = choiceGroup<string | null>(
      "Year",
      [{ value: null, label: "All years" }, ...years.map((year) => ({ value: year, label: year }))],
      filter.year,
      (year) => {
        filter = { ...filter, year };
        draw();
        save();
      },
    );
    fadeWhileMore(choice.element);
    chipBox.replaceChildren(...chips);
    yearBox.replaceChildren(...(years.length > 1 ? [choice.element] : []));
  }

  function show(next: MatchFilter, atLeast = 0): void {
    filter = next;
    drawChoices();
    draw(atLeast);
  }

  const order = orderButton(firstToLast, (first) => {
    firstToLast = first;
    draw();
    save();
  });
  const element = el("section", { className: "info-panel panel pl-matches" }, [
    el("div", { className: "pl-matches-head" }, [heading, chipBox, count > 1 ? order : null]),
    yearBox,
    factBox,
    box,
  ]);

  // Ctrl+F finds only what is drawn, so then every row is.
  window.addEventListener("keydown", (event) => {
    if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "f" || !element.offsetParent) return;
    const { scrollTop } = box;
    drawRows(count);
    box.scrollTop = scrollTop;
  });

  return {
    element,
    draw() {
      isDrawn = true;
      // Back to a place far down: enough rows for lib/place.ts to scroll there.
      const scrolled = savedPlace()?.box ?? 0;
      show(filter, scrolled > 0 ? Math.ceil(scrolled / MIN_ROW_HEIGHT) + CHUNK_SIZE : 0);
      return element;
    },
    readAddress() {
      filter = filterFromQuery(location.search, points);
      firstToLast = orderInAddress();
      order.setAttribute("aria-pressed", String(firstToLast));
      if (isDrawn) show(filter);
    },
    toQuery,
    focus: () => heading.focus({ preventScroll: true }),
  };
}
