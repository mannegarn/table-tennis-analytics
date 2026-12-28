// Every event and league season, in a list you can search and filter. The choices are kept in
// the address bar (stats/events-view.ts reads and writes them).

import { choiceGroup } from "@/components/choice-group";
import { aboutListing, eventName, genderLinks, matchCells, nameCell } from "@/components/event-table";
import { genderSwitch } from "@/components/gender-columns";
import { columnHeading, orderButton, scrollBox } from "@/components/scroll-table";
import type { AboutData } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDates, formatWhole } from "@/lib/format";
import { renderInChunks } from "@/lib/lazy";
import { savedPlace } from "@/lib/place";
import {
  currentFirst,
  filterList,
  inProgress,
  type LeagueCoverage,
  type Listing,
  type ListingType,
  viewFromQuery,
  viewToQuery,
} from "@/stats/events-view";

const EVENT_CHUNK_SIZE = 40;
const EVENT_ROOT_MARGIN = "600px 0px";

function listRow(item: Listing, latestMatch: string | null): HTMLElement {
  return el("tr", {}, [
    nameCell(item.flag, eventName(item), genderLinks(item) || aboutListing(item)),
    el("td", { className: "covers" }, [
      el("span", { text: formatDates(item.start, item.end) }),
      inProgress(item, latestMatch) ? el("small", { text: "In progress" }) : null,
    ]),
    el("td", { className: "count" }, [
      el("span", { className: `tag ${item.type}`, text: item.type === "season" ? "League season" : "Event" }),
    ]),
    ...matchCells(item.men, item.women),
  ]);
}

/** bar is the row in the top bar, for Both / Men / Women. */
export function eventList(data: AboutData, rows: LeagueCoverage[], list: Listing[], bar: HTMLElement): HTMLElement {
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
        option(`All ${league.name}`, league.name, null),
        ...competitions.map((c) => option(c.name, league.name, c.name)),
      ]);
    }),
  ]);
  // A league with one competition has one line in the menu, for both.
  const inLeague = (competition: string | null): number =>
    choices.findIndex((c) => c.league === view.league && c.competition === competition);
  const picked = inLeague(view.competition);
  menu.value = String(Math.max(picked >= 0 ? picked : inLeague(null), 0));

  const summary = el("p", { className: "event-summary", attrs: { "aria-live": "polite" } });
  const body = el("tbody");
  let stopChunks = (): void => {};
  let restoreBox = Boolean(savedPlace()?.box);

  function draw(): void {
    stopChunks();
    const matching = filterList(list, view);
    // From first to last it is the plain order of the dates.
    const found = view.firstToLast ? matching : currentFirst(matching, data.latest_match_date);
    const men = found.reduce((total, l) => total + l.men, 0);
    const women = found.reduce((total, l) => total + l.women, 0);
    summary.textContent =
      found.length === 0
        ? "Nothing found. Try a city, country or year."
        : `${formatWhole(found.length)} found, with ${formatWhole(men)} men's and ${formatWhole(women)} women's matches.`;
    body.replaceChildren();
    panel.hidden = found.length === 0;
    if (found.length > 0) {
      // Returning to a saved scroll position in this box needs every row there so lib/place.ts can scroll to it.
      const firstChunk = restoreBox ? found.length : 0;
      restoreBox = false;
      stopChunks = renderInChunks({
        list: body,
        items: found,
        chunkSize: EVENT_CHUNK_SIZE,
        firstChunk,
        root: box,
        after: table,
        rootMargin: EVENT_ROOT_MARGIN,
        renderItem: (l) => listRow(l, data.latest_match_date),
      });
    } else {
      stopChunks = () => {};
    }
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
  const panel = el("div", { className: "panel covered-table event-table" }, [box]);
  const order = orderButton(view.firstToLast, (firstToLast) => {
    view.firstToLast = firstToLast;
    changed();
  });
  // Here it is a filter. An address with a choice in it, like a link to one league, shows all it
  // says: a choice made on another page must not leave out events without a word.
  const genders = genderSwitch(bar, {
    start: view.show,
    save: (show) => {
      view.show = show;
    },
    visit: location.search === "",
  });
  genders.onChange(changed);
  changed();

  return el("section", { className: "event-list" }, [
    el("div", { className: "event-tools" }, [search, menu, types.element, order.element]),
    summary,
    panel,
  ]);
}
