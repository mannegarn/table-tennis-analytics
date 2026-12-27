// Every rated match of a player, in a table that scrolls on its own. It can show only the
// matches of one competition, round or year (match-filter.ts), with their sums above it.

import { choiceGroup } from "@/components/choice-group";
import { nameWithFlag } from "@/components/player-ui";
import { fadeWhileMore } from "@/components/scroll-row";
import { columnHeading, orderButton, scrollBox } from "@/components/scroll-table";
import { thinLink } from "@/components/thin-link";
import type { HistoryPoint, PlayerEntry, Players } from "@/data/types";
import { el } from "@/lib/dom";
import { formatChance, formatDate, formatPercent, formatScore, formatSigned } from "@/lib/format";
import { eventUrl, h2hUrl, playerUrl } from "@/lib/links";
import { lessMotion } from "@/lib/motion";
import { recordText } from "@/stats/players";
import { roundName } from "@/stats/rounds";
import {
  ANY_MATCH,
  filterFromQuery,
  filterMatches,
  filterToQuery,
  isFiltered,
  type MatchFilter,
  matchFacts,
  yearsOf,
} from "./match-filter";

function matchRow(players: Players, player: PlayerEntry, point: HistoryPoint): HTMLElement {
  const own = el("b", { text: player.name });
  const other = el("a", { attrs: { href: playerUrl(point.opponent_sk) } }, [
    nameWithFlag(point.opponent, players.get(point.opponent_sk)),
  ]);
  const [winner, loser] = point.result === "L" ? [other, own] : [own, other];
  const outcome = { W: "Won", L: "Lost", D: "No winner recorded" }[point.result];
  // Without a winner the two name columns say nothing about who won, so say it here.
  const note = [roundName(point.round), point.result === "D" ? outcome : null].filter(Boolean).join(" · ");
  return el("tr", {}, [
    el("td", { className: "m-result" }, [
      el("span", {
        className: `m-badge result-${point.result}`,
        text: point.result === "D" ? "–" : point.result,
        attrs: { role: "img", "aria-label": outcome, title: outcome },
      }),
    ]),
    el("td", { className: "m-date", text: formatDate(point.date) }),
    el("td", { className: "m-winner" }, [winner]),
    el("td", { className: "m-loser" }, [loser]),
    // The winner's sets come first. The history has the player's own first.
    el("td", { className: "m-sets num", text: formatScore(point.score, point.result === "L") }),
    el("td", { className: "m-event" }, [
      thinLink(point.event, eventUrl(point.event_sk)),
      note ? el("small", { text: note }) : null,
    ]),
  ]);
}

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
  /** Show only these matches and go there. Back returns to where the page was. */
  open: (filter: Partial<MatchFilter>) => void;
}

export function allMatches(players: Players, player: PlayerEntry, points: HistoryPoint[]): MatchList {
  const count = points.length;
  let filter = filterFromQuery(location.search, points);
  // The history is oldest first. The newest match goes on top, unless the
  // address asks for first to last.
  let firstToLast = new URLSearchParams(location.search).get("order") === "first";

  /** The address of the list as it is now. */
  function address(): URL {
    const url = new URL(location.href);
    filterToQuery(url.searchParams, filter);
    if (firstToLast) url.searchParams.set("order", "first");
    else url.searchParams.delete("order");
    return url;
  }
  const save = (): void => history.replaceState(history.state, "", address());

  // Each row is made once and then only moved in and out, so nothing loads again.
  const rows = new Map(points.map((point) => [point, matchRow(players, player, point)]));
  const body = el("tbody");
  const table = el("table", {}, [
    el("thead", {}, [
      el(
        "tr",
        {},
        ["Result", "Date", "Winner", "Loser", "Sets", "Event"].map((text) => columnHeading(text)),
      ),
    ]),
    body,
  ]);
  const box = scrollBox(table, "All rated matches");
  const heading = el("h2", { attrs: { tabindex: "-1", "aria-live": "polite" } });
  const chipBox = el("div", { className: "m-chips" });
  const yearBox = el("div", { className: "m-years" });
  const factBox = el("div", { className: "m-facts" });

  function draw(): void {
    const shown = filterMatches(points, filter);
    const all = count === 1 ? "1 rated match" : `All ${count} rated matches`;
    heading.textContent = isFiltered(filter) ? `${shown.length} of ${count} rated matches` : all;
    factBox.replaceChildren(...(isFiltered(filter) ? facts(player, shown) : []));
    body.replaceChildren(...(firstToLast ? shown : [...shown].reverse()).flatMap((point) => rows.get(point) ?? []));
    box.scrollTop = 0;
  }

  /** The chosen competition or round as "Bundesliga ×", and the years to choose from. */
  function drawChoices(): void {
    const chips = (["league", "round"] as const).flatMap((key) => {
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
    // Only years with a match in the chosen competition and round, so the list is never empty.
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

  function show(next: MatchFilter): void {
    filter = next;
    drawChoices();
    draw();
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
  show(filter);

  // Back or Forward to another choice. The order button has no step of its own.
  window.addEventListener("popstate", () => {
    show(filterFromQuery(location.search, points));
    save();
  });

  return {
    element,
    open: (next) => {
      show({ ...ANY_MATCH, ...next });
      // A step in the history: Back goes to the win rates again, at the same spot.
      if (address().href !== location.href) history.pushState(null, "", address());
      element.scrollIntoView({ behavior: lessMotion().matches ? "instant" : "smooth", block: "start" });
      heading.focus({ preventScroll: true });
    },
  };
}
