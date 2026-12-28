// The window behind a count such as "349 events": every event and season of one league, newest
// first. It can show one competition only, and a long list has a search. Each line opens the
// page of that event.

import { choiceGroup } from "@/components/choice-group";
import { aboutListing, genderLinks } from "@/components/event-table";
import { leagueFlag } from "@/components/player-ui";
import { popWindow } from "@/components/pop-window";
import type { AboutData } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatDates } from "@/lib/format";
import { renderInChunks } from "@/lib/lazy";
import { eventsUrl, eventUrl } from "@/lib/links";
import {
  countText,
  currentFirst,
  filterList,
  inProgress,
  type LeagueCoverage,
  type Listing,
} from "@/stats/events-view";

/** What the window shows. It is kept in the history, so only plain values. */
interface EventsView {
  league: string;
  competition: string | null;
  query: string;
  /** How far the list was scrolled. */
  y: number;
}

/** Up to this many competitions fit in a row of buttons. More go in a menu. */
const MAX_BUTTONS = 4;
/** A list as long as this is slow to look through, so it gets a search. */
const MIN_SEARCH = 30;
const CHUNK_SIZE = 40;

function eventLine(item: Listing, latestMatch: string | null): HTMLElement {
  const [event, ...more] = item.events;
  const about = aboutListing(item);
  const isOne = event !== undefined && more.length === 0;
  const parts = [
    el("span", { className: "pop-event-flag" }, [leagueFlag(item.flag, 28)]),
    el("span", { className: "pop-event-main" }, [
      el("b", { text: item.name }),
      isOne ? (about ? el("small", { text: about }) : null) : el("small", {}, [genderLinks(item) as HTMLElement]),
    ]),
    el("span", { className: "pop-event-facts" }, [
      el("span", { text: formatDates(item.start, item.end) }),
      el("small", {
        text: [countOf(item.men + item.women, "match", "matches"), inProgress(item, latestMatch) ? "In progress" : null]
          .filter(Boolean)
          .join(" · "),
      }),
    ]),
  ];
  return el("li", {}, [
    isOne
      ? el("a", { className: "pop-event", attrs: { href: eventUrl(event.event_sk) } }, parts)
      : el("div", { className: "pop-event" }, parts),
  ]);
}

export interface EventsPopup {
  /** The count of a league, or of one competition in it, as a button that opens the window. */
  countButton: (row: LeagueCoverage, competition: LeagueCoverage["competitions"][number] | null) => HTMLElement;
  /** Open the window again after a return to the page. */
  restore: () => void;
}

export function eventsPopup(data: AboutData, rows: LeagueCoverage[], list: Listing[]): EventsPopup {
  const buttons = new Map<string, HTMLElement>();
  const keyOf = (league: string, competition: string | null): string => JSON.stringify([league, competition]);

  const title = el("h2", { attrs: { id: "pop-events-name" } });
  const summary = el("p", { className: "pop-events-count", attrs: { "aria-live": "polite" } });
  const tools = el("div", { className: "pop-events-tools" });
  const lines = el("ol", { className: "pop-events-lines" });
  const box = el("div", { className: "pop-events-box" }, [lines]);
  const content = el("div", { className: "pop-events" }, [
    el("header", {}, [title, summary]),
    tools,
    box,
    el("footer", {}, [el("a", { text: "All events and league seasons", attrs: { href: eventsUrl() } })]),
  ]);

  let view: EventsView = { league: "", competition: null, query: "", y: 0 };
  let stopChunks = (): void => {};

  function draw(): void {
    stopChunks();
    const matching = filterList(list, { ...view, show: "both", type: null, firstToLast: false });
    const found = currentFirst(matching, data.latest_match_date);
    const seasons = found.filter((l) => l.type === "season").length;
    summary.textContent = countText({ seasons, events: found.length - seasons }) || "Nothing found";
    lines.replaceChildren();
    stopChunks = renderInChunks({
      list: lines,
      items: found,
      chunkSize: CHUNK_SIZE,
      // Back to a place far down needs every line there.
      firstChunk: view.y > 0 ? found.length : 0,
      root: box,
      rootMargin: "600px 0px",
      renderItem: (item) => eventLine(item, data.latest_match_date),
    });
    box.scrollTop = 0;
  }

  function changed(part: Partial<EventsView>): void {
    view = { ...view, ...part, y: 0 };
    draw();
    popup.keep(view);
  }

  /** All, or one competition. Nothing for a league with only one. */
  function competitionChoice({ league, competitions }: LeagueCoverage): HTMLElement | null {
    if (competitions.length < 2) return null;
    if (competitions.length <= MAX_BUTTONS) {
      const choices = [
        { value: null, label: "All" },
        ...competitions.map(({ name }) => ({ value: name, label: name })),
      ] as const;
      return choiceGroup<string | null>("Competition", choices, view.competition, (competition) =>
        changed({ competition }),
      ).element;
    }
    const menu = el("select", { className: "event-menu", attrs: { "aria-label": "Competition" } }, [
      el("option", { text: `All of ${league.name}`, attrs: { value: "" } }),
      ...competitions.map(({ name }) => el("option", { text: name, attrs: { value: name } })),
    ]);
    menu.value = view.competition ?? "";
    menu.addEventListener("change", () => changed({ competition: menu.value || null }));
    return menu;
  }

  function searchBox(): HTMLElement {
    const search = el("input", {
      className: "event-search",
      attrs: {
        type: "search",
        placeholder: "Name, city, country or year",
        "aria-label": "Search in this list",
        autocomplete: "off",
      },
    });
    search.value = view.query;
    search.addEventListener("input", () => changed({ query: search.value }));
    return search;
  }

  const popup = popWindow<EventsView>({
    name: "pps-events",
    labelledBy: "pop-events-name",
    content,
    fill: (next) => {
      view = next;
      const row = rows.find(({ league }) => league.name === next.league);
      const count = row ? row.seasons + row.events : 0;
      title.textContent = next.league;
      tools.replaceChildren(
        ...[row ? competitionChoice(row) : null, count >= MIN_SEARCH ? searchBox() : null].filter(
          (part) => part !== null,
        ),
      );
      tools.hidden = tools.childElementCount === 0;
      // The room of the whole list, so the window keeps its size with every choice.
      box.style.setProperty("--lines", String(count));
      draw();
    },
    shown: ({ y }) => {
      box.scrollTop = y;
    },
    buttonFor: ({ league, competition }) =>
      buttons.get(keyOf(league, competition)) ?? buttons.get(keyOf(league, null)) ?? null,
  });
  // Leaving through a line: Back then finds the list where it was.
  box.addEventListener("click", (event) => {
    if (event.target instanceof Element && event.target.closest("a")) popup.keep({ ...view, y: box.scrollTop });
  });

  return {
    countButton: ({ league }, competition) => {
      const text = countText(competition ?? (rows.find((row) => row.league === league) as LeagueCoverage));
      const of = competition && competition.name !== league.name ? `${league.name}, ${competition.name}` : league.name;
      const button = el("button", {
        className: "thin-link count-button",
        text,
        attrs: { type: "button", "aria-haspopup": "dialog", "aria-label": `${text}: ${of}` },
      });
      button.addEventListener("click", (event) => {
        event.stopPropagation(); // The row around it opens the competitions.
        popup.open({ league: league.name, competition: competition?.name ?? null, query: "", y: 0 }, button);
      });
      buttons.set(keyOf(league.name, competition?.name ?? null), button);
      return button;
    },
    restore: popup.restore,
  };
}
