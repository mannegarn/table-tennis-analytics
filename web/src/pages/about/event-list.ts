// "Events and league seasons" on the About page: a list you can search and filter.
// The choices are kept in the address bar (events-view.ts reads and writes them).

import { choiceGroup } from "@/components/choice-group";
import { columnHeading, orderButton, scrollBox } from "@/components/scroll-table";
import type { AboutData } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDates, formatWhole } from "@/lib/format";
import { savedPlace } from "@/lib/place";
import {
  filterList,
  type LeagueCoverage,
  type Listing,
  type ListingType,
  viewFromQuery,
  viewToQuery,
} from "./events-view";
import { matchCells, nameCell, section } from "./parts";

function listRow(item: Listing, latestMatch: string | null): HTMLElement {
  // Most names already say the competition, such as "WTT Feeder Gdansk 2026".
  const competition = item.name.includes(item.competition) ? "" : item.competition;
  const about = [competition, item.place].filter(Boolean).join(" · ");
  return el("tr", {}, [
    nameCell(item.flag, item.name, about),
    el("td", { className: "covers" }, [
      el("span", { text: formatDates(item.start, item.end) }),
      latestMatch !== null && item.end > latestMatch ? el("small", { text: "In progress" }) : null,
    ]),
    el("td", { className: "count" }, [
      el("span", { className: `tag ${item.type}`, text: item.type === "season" ? "League season" : "Event" }),
    ]),
    ...matchCells(item.men, item.women),
  ]);
}

export function eventListSection(data: AboutData, rows: LeagueCoverage[], list: Listing[]): HTMLElement {
  const view = viewFromQuery(location.search, list);

  const search = el("input", {
    className: "event-search",
    attrs: {
      type: "search",
      placeholder: "Search by name, city, country or year",
      "aria-label": "Search events and league seasons",
      autocomplete: "off",
    },
  });
  search.value = view.query;

  const types = choiceGroup<ListingType | null>(
    "Events or seasons",
    [
      { value: null, label: "All" },
      { value: "event", label: "Events" },
      { value: "season", label: "League seasons" },
    ],
    view.type,
    (type) => {
      view.type = type;
      changed();
    },
  );

  // One menu for the leagues and what is inside them.
  const choices: { league: string | null; competition: string | null }[] = [{ league: null, competition: null }];
  const option = (text: string, league: string, competition: string | null): HTMLElement =>
    el("option", { text, attrs: { value: String(choices.push({ league, competition }) - 1) } });
  const menu = el("select", { className: "event-menu", attrs: { "aria-label": "Competition" } }, [
    el("option", { text: "All competitions", attrs: { value: "0" } }),
    ...rows.map(({ league, competitions }) => {
      if (competitions.length < 2) return option(league.name, league.name, null);
      return el("optgroup", { attrs: { label: league.name } }, [
        option(`All of ${league.name}`, league.name, null),
        ...competitions.map((c) => option(c.name, league.name, c.name)),
      ]);
    }),
  ]);
  const picked = choices.findIndex((c) => c.league === view.league && c.competition === view.competition);
  menu.value = String(Math.max(picked, 0));

  const summary = el("p", { className: "fine event-summary", attrs: { "aria-live": "polite" } });
  const body = el("tbody");

  function draw(): void {
    const found = filterList(list, view);
    const men = found.reduce((total, l) => total + l.men, 0);
    const women = found.reduce((total, l) => total + l.women, 0);
    summary.textContent =
      found.length === 0
        ? "Nothing found. Try a city, country or year."
        : `${formatWhole(found.length)} found, with ${formatWhole(men)} men's and ${formatWhole(women)} women's matches.`;
    body.replaceChildren(...found.map((l) => listRow(l, data.latest_match_date)));
    panel.hidden = found.length === 0;
    box.scrollTop = 0;
  }

  function changed(): void {
    draw();
    const query = viewToQuery(view);
    history.replaceState(history.state, "", `${location.pathname}${query ? `?${query}` : ""}${location.hash}`);
  }

  search.addEventListener("input", () => {
    view.query = search.value;
    changed();
  });
  menu.addEventListener("change", () => {
    const choice = choices[Number(menu.value)];
    view.league = choice?.league ?? null;
    view.competition = choice?.competition ?? null;
    changed();
  });
  const table = el("table", {}, [
    el("thead", {}, [
      el("tr", {}, [
        columnHeading("Name"),
        columnHeading("Dates"),
        columnHeading("Type"),
        columnHeading("Men's matches", "num"),
        columnHeading("Women's matches", "num"),
        columnHeading("Total", "num"),
      ]),
    ]),
    body,
  ]);
  const box = scrollBox(table, "Events and league seasons");
  // 288 rows far down the page: laid out when they come near. Not on the way back to a place
  // in this list, because lib/place.ts can only scroll rows that are there.
  if (!savedPlace()?.box) box.classList.add("later");
  const panel = el("div", { className: "panel covered-table event-table" }, [box]);
  const order = orderButton(view.firstToLast, (firstToLast) => {
    view.firstToLast = firstToLast;
    changed();
  });
  changed();

  return section("events", "Events and league seasons", [
    el("div", { className: "event-tools" }, [search, menu, types.element, order]),
    summary,
    panel,
  ]);
}
