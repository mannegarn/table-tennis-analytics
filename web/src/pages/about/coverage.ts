// "What is covered" on the About page: the globe and the table of leagues.

import { columnHeading } from "@/components/scroll-table";
import type { AboutData } from "@/data/types";
import { el, svgIcon } from "@/lib/dom";
import { formatDate, formatDates } from "@/lib/format";
import { leagueOf } from "@/stats/leagues";
import { type Coverage, countText, firstAndLatest, type LeagueCoverage, type Listing } from "./events-view";
import { createGlobe } from "./globe";
import { eventName, matchCells, nameCell } from "./parts";

const ARROW_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg>';

/** The cells after the name: years, events, then matches. */
function cells(c: Coverage): HTMLElement[] {
  return [
    el("td", { className: "covers" }, [
      el("span", { text: c.covers }),
      c.laterStart ? el("small", { text: c.laterStart }) : null,
    ]),
    el("td", { className: "count", text: countText(c) }),
    ...matchCells(c.men, c.women),
  ];
}

/** A league's row, with a button that opens a row for each of its competitions. */
function leagueGroup(row: LeagueCoverage): HTMLElement {
  const { league, competitions } = row;
  const name = nameCell(league.flag, league.name, league.about);
  // One competition only: opening the row would just repeat it.
  if (competitions.length < 2) {
    return el("tbody", { className: "league-group" }, [
      el("tr", { className: "league-row" }, [name, ...cells(row), el("td", { className: "open-cell" })]),
    ]);
  }

  const label = el("span");
  const button = el("button", { className: "open-btn", attrs: { type: "button" } }, [
    label,
    svgIcon("arrow", ARROW_SVG),
  ]);
  const main = el("tr", { className: "league-row can-open" }, [
    name,
    ...cells(row),
    el("td", { className: "open-cell" }, [button]),
  ]);
  const inner = competitions.map((c) =>
    el("tr", { className: "competition-row" }, [
      el("th", { text: c.name, attrs: { scope: "row" } }),
      ...cells(c),
      el("td", { className: "open-cell" }),
    ]),
  );
  const group = el("tbody", { className: "league-group" }, [main, ...inner]);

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

export function coveredSection(data: AboutData, rows: LeagueCoverage[], list: Listing[]): HTMLElement {
  // Orange dots: host countries of tour events. Blue dots: national leagues.
  const hosts = new Map<string, number>();
  for (const e of data.events) {
    if (e.iso && !leagueOf(e.league).place) hosts.set(e.iso, (hosts.get(e.iso) ?? 0) + 1);
  }
  const leagues = rows.flatMap((r) => (r.league.place ? [r.league.place] : []));
  const upTo = data.latest_match_date ? `, up to ${formatDate(data.latest_match_date)}` : "";

  return el("section", { className: "about-section", attrs: { id: "covered" } }, [
    el("div", { className: "covered-head" }, [
      el("div", {}, [
        el("h2", { text: "What is covered" }),
        el("p", {
          className: "fine",
          text: `Rated singles matches${upTo}. Walkovers, unfinished matches and one-game matches are not rated. Open Details to see each competition.`,
        }),
        el("p", { className: "globe-key" }, [
          el("span", { className: "key-event", text: "Events" }),
          el("span", { className: "key-league", text: "National leagues" }),
        ]),
      ]),
      eventRange(list, data.latest_match_date),
      createGlobe(hosts, leagues, "Globe showing where events and national leagues are played"),
    ]),
    el("div", { className: "panel covered-table" }, [
      el("table", {}, [
        el("thead", {}, [
          el("tr", {}, [
            columnHeading("Competition"),
            columnHeading("Years"),
            columnHeading("Events"),
            columnHeading("Men's matches", "num"),
            columnHeading("Women's matches", "num"),
            columnHeading("Total", "num"),
            el("td", { className: "open-cell" }),
          ]),
        ]),
        ...rows.map(leagueGroup),
      ]),
    ]),
  ]);
}
