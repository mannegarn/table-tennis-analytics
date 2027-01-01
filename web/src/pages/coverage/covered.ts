// What is covered: the globe and the table of leagues.

import { eventName, matchCells, nameCell } from "@/components/event-table";
import { columnHeading } from "@/components/scroll-table";
import type { AboutData } from "@/data/types";
import { el, svgIcon } from "@/lib/dom";
import { formatDate, formatDates } from "@/lib/format";
import { eventsUrl } from "@/lib/links";
import { type Coverage, firstAndLatest, type LeagueCoverage, type Listing } from "@/stats/events-view";
import { COMING_LEAGUES, leagueOf } from "@/stats/leagues";
import type { EventsPopup } from "./events-popup";
import { createGlobe } from "./globe";

const ARROW_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg>';

/** The cells after the name: years, the button with the number of events, then matches. */
function cells(c: Coverage, count: HTMLElement): HTMLElement[] {
  return [
    el("td", { className: "covers", attrs: { role: "cell" } }, [
      el("span", { text: c.covers }),
      c.laterStart ? el("small", { text: c.laterStart }) : null,
    ]),
    el("td", { className: "count", attrs: { role: "cell" } }, [count]),
    ...matchCells(c.men, c.women),
  ];
}

/** A league's row, with a button that opens a row for each of its competitions. */
function leagueGroup(row: LeagueCoverage, popup: EventsPopup): HTMLElement {
  const { league, competitions } = row;
  const name = nameCell(league.flag, league.name, league.about);
  // One competition only: opening the row would just repeat it.
  if (competitions.length < 2) {
    return el("tbody", { className: "league-group", attrs: { role: "rowgroup" } }, [
      el("tr", { className: "league-row", attrs: { role: "row" } }, [
        name,
        ...cells(row, popup.countButton(row, null)),
        el("td", { className: "open-cell", attrs: { role: "cell" } }),
      ]),
    ]);
  }

  const label = el("span");
  const button = el("button", { className: "open-btn", attrs: { type: "button" } }, [
    label,
    svgIcon("arrow", ARROW_SVG),
  ]);
  const main = el("tr", { className: "league-row can-open", attrs: { role: "row" } }, [
    name,
    ...cells(row, popup.countButton(row, null)),
    el("td", { className: "open-cell", attrs: { role: "cell" } }, [button]),
  ]);
  const inner = competitions.map((c) =>
    el("tr", { className: "competition-row", attrs: { role: "row" } }, [
      el("th", { text: c.name, attrs: { scope: "row", role: "rowheader" } }),
      ...cells(c, popup.countButton(row, c)),
      el("td", { className: "open-cell", attrs: { role: "cell" } }),
    ]),
  );
  const group = el("tbody", { className: "league-group", attrs: { role: "rowgroup" } }, [main, ...inner]);

  const setOpen = (open: boolean): void => {
    group.classList.toggle("is-open", open);
    for (const line of inner) line.hidden = !open;
    label.textContent = open ? "Hide" : "Details";
    button.setAttribute("aria-expanded", String(open));
    button.setAttribute("aria-label", `${open ? "Hide" : "Show"} the competitions in ${league.name}`);
  };
  setOpen(false);
  // The whole row is the target. The button is there for keyboards and screen readers.
  main.addEventListener("click", () => setOpen(!group.classList.contains("is-open")));
  return group;
}

/** A league without data yet. One cell for all columns, so a screen reader finds no empty ones. */
function comingRow({ name, about, flag }: (typeof COMING_LEAGUES)[number]): HTMLElement {
  return el("tr", { className: "coming-row", attrs: { role: "row" } }, [
    nameCell(flag, name, about),
    el("td", { text: "Coming soon", attrs: { colspan: "6", role: "cell" } }),
  ]);
}

/** Small box with the first and the latest event. */
function eventRange(list: Listing[], latestMatch: string | null): HTMLElement | null {
  const range = firstAndLatest(list, latestMatch);
  if (!range) return null;
  const part = (label: string, event: Listing): HTMLElement => {
    const name = el("b");
    name.append(eventName(event));
    return el("div", {}, [
      el("dt", { text: label }),
      el("dd", {}, [name, el("small", { text: formatDates(event.start, event.end) })]),
    ]);
  };
  return el("dl", { className: "panel event-range" }, [part("First event", range[0]), part("Latest event", range[1])]);
}

/** The title, and which matches count. */
export function coveredTitle(data: AboutData): HTMLElement {
  const upTo = data.latest_match_date ? `, up to ${formatDate(data.latest_match_date)}` : "";
  return el("section", { className: "page-head" }, [
    el("h1", { text: "What is covered" }),
    el("p", {
      className: "lead",
      text: `Rated singles matches${upTo}. Walkovers, unfinished matches and matches of one set are not rated. Tap a count to see its events, or Details to see each competition.`,
    }),
  ]);
}

export function coveredSection(
  data: AboutData,
  rows: LeagueCoverage[],
  list: Listing[],
  popup: EventsPopup,
): HTMLElement {
  // Orange dots: host countries of tour events. Blue dots: national leagues.
  const hosts = new Map<string, number>();
  for (const e of data.events) {
    if (e.iso && !leagueOf(e.league).place) hosts.set(e.iso, (hosts.get(e.iso) ?? 0) + 1);
  }
  const leagues = rows.flatMap((r) => (r.league.place ? [r.league.place] : []));

  return el("section", { attrs: { id: "covered" } }, [
    el("div", { className: "covered-head" }, [
      el("p", { className: "globe-key" }, [
        el("span", { className: "key-event", text: "Events" }),
        el("span", { className: "key-league", text: "National leagues" }),
      ]),
      eventRange(list, data.latest_match_date),
      createGlobe(hosts, leagues, "Globe showing where events and national leagues are played"),
    ]),
    el("div", { className: "panel covered-table" }, [
      // Below 860px rows become a CSS grid (event-table.css), so explicit roles keep table semantics.
      el("table", { attrs: { role: "table" } }, [
        el("thead", { attrs: { role: "rowgroup" } }, [
          el("tr", { attrs: { role: "row" } }, [
            ...["Competition", "Years", "Events"].map((text) => {
              const heading = columnHeading(text);
              heading.setAttribute("role", "columnheader");
              return heading;
            }),
            ...["Men's matches", "Women's matches", "Total"].map((text) => {
              const heading = columnHeading(text, "num");
              heading.setAttribute("role", "columnheader");
              return heading;
            }),
            el("td", { className: "open-cell", attrs: { role: "cell" } }),
          ]),
        ]),
        ...rows.map((row) => leagueGroup(row, popup)),
        el("tbody", { attrs: { role: "rowgroup" } }, COMING_LEAGUES.map(comingRow)),
      ]),
    ]),
    el("p", { className: "all-events" }, [
      el("a", { text: "All events and league seasons", attrs: { href: eventsUrl() } }),
    ]),
  ]);
}
