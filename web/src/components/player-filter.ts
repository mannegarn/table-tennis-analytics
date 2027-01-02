// The Filters of the Ratings page for the lists of the other pages: hand, style, country, age,
// minimum rating and so on. list-tabs.ts places one button in the page header (.page-head) so
// Filters lives in the header on every page of the site, never inside a column heading.
//
// The filters are in the address, like those of Ratings (?hand=Left&org=JPN&rating=2000), and
// stay for all tabs of a page. What is known about a player (hand, age, rating, ...) is in
// leaderboard.json. That is large, so it is only loaded for a visitor who opens the menu, or
// whose address has filters.

import { loadLeaderboard } from "@/data/load";
import type { Player } from "@/data/types";
import { el } from "@/lib/dom";
import {
  activeFilterCount,
  dropUnknown,
  type Filters,
  filtersFromQuery,
  filtersToQuery,
  matchesFilters,
} from "@/stats/player-filters";
import { allPlayers } from "@/stats/players";
import { createFilterSheet, type FilterSheet, filterButton, filterOptions } from "./filter-sheet";
import "./player-filter.css";

/** A list here has a limit of its own, so the filter starts with everyone. On Ratings it is 5. */
const USUAL_MIN = 1;

/** player_sk of everyone a line is about. A match has two: it stays if one of them fits. */
export type LinePlayers = readonly string[];
export type LineTest = (players: LinePlayers) => boolean;

export interface PlayerFilter {
  /** One Filters button for the page header. */
  readonly button: HTMLButtonElement;
  /** Which lines stay. Null: all of them. */
  test: () => LineTest | null;
  /** The address has filters, but the players are still on their way. */
  waiting: () => boolean;
  /** For the numbers in the menu. lines: all lines there are. summary: what shows now. */
  update: (lines: () => readonly LinePlayers[], summary: string) => void;
  clear: () => void;
  /** Close the open filter panel when switching to a tab or view without player filters. */
  close: () => void;
}

interface Ready {
  players: ReadonlyMap<string, Player>;
  sheet: FilterSheet;
}

/** Place the shared Filters button in a page header (.page-head), using the shared header layout. */
export function placeHeadFilters(head: HTMLElement, button: HTMLButtonElement): void {
  button.classList.add("head-filters");
  head.append(button);
}

/** onChange: draw the list again. onError: the players did not come. */
export function playerFilter(onChange: () => void, onError: (error: unknown, retry: () => void) => void): PlayerFilter {
  const filters: Filters = filtersFromQuery(new URLSearchParams(location.search), USUAL_MIN);
  let ready: Ready | null = null;
  let isWaiting = false;
  /** Fills in the numbers of the menu, for the list on the page now. */
  let showNumbers = (): void => {};
  const count = (): number => activeFilterCount(filters, USUAL_MIN);

  const made = filterButton((button) => void open(button));
  made.setCount(count());
  // On its way before the tap is over.
  made.button.addEventListener("pointerdown", () => void loadLeaderboard().catch(() => undefined), { once: true });

  const showCount = (): void => {
    made.setCount(count());
  };

  function save(): void {
    const url = new URL(location.href);
    filtersToQuery(url.searchParams, filters, USUAL_MIN);
    history.replaceState(history.state, "", url.href.replaceAll("%2C", ","));
  }

  // Dragging a slider fires many changes: draw the list once per frame.
  let isQueued = false;
  function changed(): void {
    if (isQueued) return;
    isQueued = true;
    requestAnimationFrame(() => {
      isQueued = false;
      save();
      showCount();
      onChange();
    });
  }

  async function load(): Promise<Ready> {
    if (ready) return ready;
    const data = await loadLeaderboard();
    if (ready) return ready; // Two taps, and the other one was first.
    const options = filterOptions(data);
    dropUnknown(filters, options);
    showCount();
    ready = {
      players: new Map(allPlayers(data).map((player) => [player.player_sk, player])),
      sheet: createFilterSheet(options, filters, changed, USUAL_MIN),
    };
    return ready;
  }

  async function open(button: HTMLButtonElement): Promise<void> {
    button.setAttribute("aria-busy", "true");
    try {
      const isFirst = ready === null;
      const { sheet } = await load();
      // Only the numbers: a list that is drawn again would lose your place in it. With filters in the
      // address and a first try that failed, the list still has to be drawn.
      if (isFirst && count() > 0) onChange();
      else showNumbers();
      sheet.toggle(button);
    } catch (error) {
      onError(error, () => void open(button));
    } finally {
      button.removeAttribute("aria-busy");
    }
  }

  async function start(): Promise<void> {
    isWaiting = true;
    try {
      await load();
      isWaiting = false;
      onChange();
    } catch (error) {
      isWaiting = false;
      onError(error, () => void start());
    }
  }
  if (count() > 0) void start();

  const testWith =
    (chosen: Filters, { players }: Ready): LineTest =>
    (line) =>
      line.some((sk) => {
        const player = players.get(sk);
        return player !== undefined && matchesFilters(player, chosen);
      });

  return {
    button: made.button,
    test: () => (ready && count() > 0 ? testWith(filters, ready) : null),
    waiting: () => isWaiting,
    update(lines, summary) {
      showNumbers = () => {
        if (!ready) return;
        const { players, sheet } = ready;
        sheet.setSummary(summary);
        // Per country, so as if none was chosen: the number is how many players a tick would show.
        const anyCountry = testWith({ ...filters, orgs: [] }, ready);
        const shown = new Set(
          lines()
            .flat()
            .filter((sk) => anyCountry([sk])),
        );
        sheet.setCounts([...shown].flatMap((sk) => players.get(sk) ?? []));
      };
      showNumbers();
    },
    clear: () => {
      ready?.sheet.clear();
      if (made.button.checkVisibility()) made.button.focus({ preventScroll: true });
    },
    close: () => {
      ready?.sheet.close();
    },
  };
}

/** In place of the lines when nobody fits. */
export function nobodyFits(clear: () => void): HTMLElement {
  const button = el("button", { className: "btn", text: "Clear filters", attrs: { type: "button" } });
  button.addEventListener("click", clear);
  return el("li", { className: "no-rows" }, [el("p", { text: "Nobody on this list matches the filters." }), button]);
}
