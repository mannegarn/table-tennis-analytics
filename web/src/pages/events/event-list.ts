// Every event and league season that the men or the women played, in lists you can search and
// filter. The choices are kept in the address bar (stats/events-view.ts reads and writes them).
//
// With one tournament series chosen, such as WTT Champions, its best players are tabs beside the list
// of its events (series-lists.ts). They come from a file of their own, one per series.

import { choiceGroup } from "@/components/choice-group";
import { choiceMenu } from "@/components/choice-menu";
import { aboutListing } from "@/components/event-table";
import { genderSwitch, hasRoomForBoth } from "@/components/gender-columns";
import { listTabs, type PageList } from "@/components/list-tabs";
import { errorNotice } from "@/components/notice";
import { leagueFlag } from "@/components/player-ui";
import { type RankedItem, rankedList } from "@/components/ranked-lists";
import { loadAbout, loadSeries } from "@/data/load";
import type { AboutData, Gender, SeriesData } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDates, formatWhole } from "@/lib/format";
import { eventUrl } from "@/lib/links";
import {
  countText,
  currentFirst,
  filterList,
  inProgress,
  type Listing,
  type ListingType,
  type ListView,
  leagueCoverage,
  listEvents,
  seriesOf,
  viewFromQuery,
  viewToQuery,
} from "@/stats/events-view";
import { GENDER_LABEL, GENDER_OWN, GENDERS } from "@/stats/players";
import { seriesLists } from "./series-lists";

/** The event behind a line. Some have two: one for the men and one for the women. */
const eventOf = ({ events }: Listing, gender: Gender): string =>
  (events.find(({ label }) => events.length > 1 && label === GENDER_LABEL[gender]) ?? events[0])?.event_sk ?? "";

function listItem(item: Listing, gender: Gender, latestMatch: string | null): RankedItem {
  const matches = item[gender];
  return {
    picture: () => leagueFlag(item.flag, 32),
    name: item.name,
    href: eventUrl(eventOf(item, gender)),
    line: [aboutListing(item), item.type === "season" ? "League season" : ""].filter(Boolean).join(" · "),
    note: [formatDates(item.start, item.end), inProgress(item, latestMatch) ? "In progress" : ""]
      .filter(Boolean)
      .join(" · "),
    value: formatWhole(matches),
    valueNote: matches === 1 ? "match" : "matches",
  };
}

/** The file with the best players of the chosen series, or null without one. */
const fileOf = (data: AboutData, view: ListView, listings: Listing[]): string | null =>
  data.series[seriesOf(view, listings) ?? ""] ?? null;

export interface EventsData {
  about: AboutData;
  listings: Listing[];
  /** Null without a chosen series, or if it could not be loaded: then the page says so. */
  series: SeriesData | null;
}

/** The series in the address comes along, so a link to one of its tabs opens that tab. */
export async function loadEvents(): Promise<EventsData> {
  const about = await loadAbout();
  const listings = listEvents(about.events);
  const file = fileOf(about, viewFromQuery(location.search, listings), listings);
  return { about, listings, series: file ? await loadSeries(file).catch(() => null) : null };
}

export function eventsPage({ about: data, listings, series: firstSeries }: EventsData): HTMLElement[] {
  const rows = leagueCoverage(data.events);
  const view = viewFromQuery(location.search, listings);
  let series = firstSeries;

  const search = el("input", {
    className: "field event-search",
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

  const tools = el("div", { className: "event-tools" }, [search, types.element]);

  // One menu for the leagues and what is inside them.
  const choices: { league: string | null; competition: string | null }[] = [{ league: null, competition: null }];
  const option = (text: string, league: string, competition: string | null): { text: string; value: string } => ({
    text,
    value: String(choices.push({ league, competition }) - 1),
  });
  const items = [
    { text: "All competitions", value: "0" },
    ...rows.map(({ league, competitions }) => {
      if (competitions.length < 2) return option(league.name, league.name, null);
      return {
        label: league.name,
        options: [
          option(`All ${league.name}`, league.name, null),
          ...competitions.map((c) => option(c.name, league.name, c.name)),
        ],
      };
    }),
  ];
  // A league with one competition has one line in the menu, for both.
  const inLeague = (competition: string | null): number =>
    choices.findIndex((c) => c.league === view.league && c.competition === competition);
  const picked = inLeague(view.competition);
  const menu = choiceMenu("Competition", items, String(Math.max(picked >= 0 ? picked : inLeague(null), 0)), (value) => {
    const choice = choices[Number(value)];
    view.league = choice?.league ?? null;
    view.competition = choice?.competition ?? null;
    void seriesChanged();
  });

  const turn = (firstToLast: boolean): void => {
    view.firstToLast = firstToLast;
    changed();
  };
  const saveView = (): void => {
    const params = new URLSearchParams(viewToQuery(view));
    // The chosen tab and its order belong to the lists (list-tabs.ts).
    const now = new URLSearchParams(location.search);
    for (const key of ["list", "dir"]) if (now.has(key)) params.set(key, now.get(key) ?? "");
    const query = params.toString();
    history.replaceState(history.state, "", `${location.pathname}${query ? `?${query}` : ""}${location.hash}`);
  };
  const count = (gender: Gender): number => filterList(listings, { ...view, show: gender }).length;
  // A link to a women's league on a phone starts with the women, whatever was chosen before.
  const [only, ...more] = GENDERS.filter((gender) => count(gender) > 0);
  const isOne = view.show === "both" && only !== undefined && more.length === 0;
  if (isOne && !hasRoomForBoth()) view.show = only;
  const columns = genderSwitch({
    start: view.show,
    visit: !isOne,
    save: (show) => {
      view.show = show;
      saveView();
    },
  });
  const words = { event: ["event", "events"], season: ["league season", "league seasons"] } as const;
  /** Said in an empty list. The other one can have what you look for. */
  const noneText = (gender: Gender): string => {
    const other = gender === "men" ? "women" : "men";
    return count(other) > 0
      ? `None for the ${gender}. The ${GENDER_OWN[other]} list has ${formatWhole(count(other))}.`
      : "Nothing found. Try a city, country or year.";
  };
  /** A series is made of events or of seasons, never of both. */
  const typeNow = (): ListingType | null =>
    seriesOf(view, listings) === null
      ? view.type
      : (filterList(listings, { ...view, show: "both", query: "", type: null })[0]?.type ?? null);
  const list = (): PageList => {
    const type = typeNow();
    return rankedList({
      id: "events",
      tab: type === "season" ? "Seasons" : "Events",
      tools,
      of: type ? words[type] : ["event or season", "events and seasons"],
      order: view.firstToLast ? "oldest first" : "newest first",
      ownOrder: { words: ["newest first", "oldest first"], turned: view.firstToLast, turn },
      places: false,
      pick(gender) {
        const matching = filterList(listings, { ...view, show: gender });
        // From first to last it is the plain order of the dates.
        const found = view.firstToLast ? matching : currentFirst(matching, data.latest_match_date);
        return found.map((item) => listItem(item, gender, data.latest_match_date));
      },
      empty: noneText,
    });
  };
  const title = el("h1");
  const lead = el("p", { attrs: { "aria-live": "polite" } });
  const head = el("section", { className: "page-head" }, [title, lead, el("div", { className: "controls" }, [menu])]);
  const allLists = (): PageList[] => [
    list(),
    ...(series ? seriesLists(series, typeNow() === "season" ? ["season", "seasons"] : words.event) : []),
  ];
  const lists = listTabs(columns, allLists(), { head });

  function changed(): void {
    lists.redraw(allLists());
    saveView();
  }

  /** The title says which league or series was chosen. */
  function describe(): void {
    const league = rows.find((row) => row.league.name === view.league);
    const chosen = league?.competitions.find(({ name }) => name === view.competition) ?? league;
    const name = view.competition ?? view.league ?? "Events";
    title.textContent = name;
    document.title = `${name} · PingPongStats`;
    // Phones leave out what the title and the lists already say.
    lead.className = chosen ? "lead" : "lead not-on-phones";
    lead.textContent = chosen
      ? `${countText(chosen)}, ${chosen.covers}. ${formatWhole(chosen.total)} matches.`
      : "Every event and league season with rated singles matches. Open one for its winners, upsets and matches.";
    // Every line of a series is of the same type.
    types.element.hidden = seriesOf(view, listings) !== null;
  }

  const problem = el("div");
  async function loadBest(file: string): Promise<void> {
    problem.replaceChildren();
    lists.element.setAttribute("aria-busy", "true");
    let found: SeriesData | null = null;
    let error: unknown = null;
    try {
      found = await loadSeries(file);
    } catch (reason) {
      error = reason;
    }
    if (fileOf(data, view, listings) !== file) return; // Another one was chosen in the meantime.
    lists.element.removeAttribute("aria-busy");
    series = found;
    if (!found) problem.replaceChildren(errorNotice(error, () => void loadBest(file)));
    changed();
  }

  /** The events of another series are there at once. Its best players follow, and until then the open tab stays. */
  async function seriesChanged(): Promise<void> {
    if (seriesOf(view, listings) !== null) view.type = null;
    const file = fileOf(data, view, listings);
    if (!file) series = null;
    problem.replaceChildren();
    lists.element.removeAttribute("aria-busy");
    describe();
    changed();
    if (file) await loadBest(file);
  }
  search.addEventListener("input", () => {
    view.query = search.value;
    changed();
  });

  describe();
  const missing = fileOf(data, view, listings);
  if (missing && !series) void loadBest(missing);
  return [head, problem, lists.element];
}
