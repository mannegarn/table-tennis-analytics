// Every event and league season that the men or the women played, in lists you can search and
// filter. The choices are kept in the address bar (stats/events-view.ts reads and writes them).

import { choiceGroup } from "@/components/choice-group";
import { aboutListing } from "@/components/event-table";
import { genderSwitch, hasRoomForBoth } from "@/components/gender-columns";
import { listTabs, type PageList } from "@/components/list-tabs";
import { leagueFlag } from "@/components/player-ui";
import { type RankedItem, rankedList } from "@/components/ranked-lists";
import { orderButton } from "@/components/scroll-table";
import type { AboutData, Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDates, formatWhole } from "@/lib/format";
import { eventUrl } from "@/lib/links";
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
import { GENDER_LABEL, GENDER_OWN, GENDERS } from "@/stats/players";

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

/** bar is the row in the top bar, for Both / Men / Women. */
export function eventList(data: AboutData, rows: LeagueCoverage[], listings: Listing[], bar: HTMLElement): HTMLElement {
  const view = viewFromQuery(location.search, listings);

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

  const order = orderButton(view.firstToLast, (firstToLast) => {
    view.firstToLast = firstToLast;
    changed();
  });
  const saveView = (): void => {
    const params = new URLSearchParams(viewToQuery(view));
    // How many lines show is not part of the view (top-choice.ts).
    const top = new URLSearchParams(location.search).get("top");
    if (top) params.set("top", top);
    const query = params.toString();
    history.replaceState(history.state, "", `${location.pathname}${query ? `?${query}` : ""}${location.hash}`);
  };
  const count = (gender: Gender): number => filterList(listings, { ...view, show: gender }).length;
  // A link to a women's league on a phone starts with the women, whatever was chosen before.
  const [only, ...more] = GENDERS.filter((gender) => count(gender) > 0);
  const isOne = view.show === "both" && only !== undefined && more.length === 0;
  if (isOne && !hasRoomForBoth()) view.show = only;
  const columns = genderSwitch(bar, {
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
  const list = (): PageList =>
    rankedList({
      id: "events",
      tab: "Events",
      of: view.type ? words[view.type] : ["event or season", "events and seasons"],
      order: view.firstToLast ? "oldest first" : "newest first",
      places: false,
      pick(gender) {
        const matching = filterList(listings, { ...view, show: gender });
        // From first to last it is the plain order of the dates.
        const found = view.firstToLast ? matching : currentFirst(matching, data.latest_match_date);
        return found.map((item) => listItem(item, gender, data.latest_match_date));
      },
      empty: noneText,
    });
  const lists = listTabs(columns, [list()], { usualTop: "20" });

  function changed(): void {
    lists.redraw([list()]);
    saveView();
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

  return el("div", { className: "event-list" }, [
    el("div", { className: "event-tools" }, [search, menu, types.element, order.element]),
    lists.element,
  ]);
}
