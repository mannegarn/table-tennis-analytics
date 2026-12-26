// Home page: men's and women's Glicko-2 ratings, side by side or, with room for
// one list, as two pages that slide.
//
// The view (what is sorted, filtered and shown) is one object. The controls change it,
// then the lists are drawn again from it. board-view.ts says what is in it.

import "@/styles/index.css";
import { startPage } from "@/components/page";
import { loadLeaderboard } from "@/data/load";
import type { LeaderboardData } from "@/data/types";
import { el } from "@/lib/dom";
import { capitalise, countOf, formatLongDate } from "@/lib/format";
import { savedPlace } from "@/lib/place";
import { INACTIVE_DAYS } from "@/stats/players";
import { createBoard, drawBoard } from "./board";
import { dropUnknown, type ViewState } from "./board-view";
import { countryChip, detailsControl, filterButton, inactiveControl, limitControl, sortControl } from "./controls";
import { createCountrySummary } from "./country-summary";
import { createFilterSheet, filterOptions, type OrgChoice } from "./filter-sheet";
import { hasRoomForBoth, listToggle } from "./list-toggle";
import { createPlayerPopup } from "./player-popup";
import type { RowContext } from "./player-row";
import { viewSaver } from "./save-view";
import { viewFromQuery } from "./view-url";
import "./ratings.css";
import "./filters.css";
import "./popup.css";

/** Scrolled down into a list: go back to the top of the boards. */
function backToBoardsTop(boards: HTMLElement, behavior: ScrollBehavior): void {
  const barHeight = Number.parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--bar-h")) || 0;
  const boardsTop = boards.getBoundingClientRect().top + window.scrollY - barHeight - 12;
  if (window.scrollY > boardsTop) window.scrollTo({ top: boardsTop, behavior });
}

/** The name of the country when exactly one is chosen. A country link opens the page that way. */
function onlyCountry({ filters }: ViewState, orgs: OrgChoice[]): string | null {
  if (filters.orgs.length !== 1) return null;
  return orgs.find((org) => org.value === filters.orgs[0])?.label ?? null;
}

/** What is on the lists. "Active" is explained here, so the switch can say just "Show inactive". */
function snapshotText(data: LeaderboardData, { filters, hideInactive }: ViewState): string {
  const latest = [data.men.latest_match_date, data.women.latest_match_date]
    .filter((d) => d !== null)
    .sort()
    .at(-1);
  const who = filters.minMatches <= 1 ? "All rated players" : `Players with ${filters.minMatches} or more matches`;
  const active = hideInactive ? `, the last one within ${INACTIVE_DAYS} days` : "";
  const upTo = latest ? ` up to ${formatLongDate(latest)}` : "";
  return `Glicko-2 ratings from singles matches${upTo}. ${who}${active}.`;
}

function show(app: HTMLElement, data: LeaderboardData, bar: HTMLElement): void {
  // The view starts from the address bar, so shared links open as they were.
  const view = viewFromQuery(location.search, !hasRoomForBoth());
  const saveView = viewSaver(view);
  const men = createBoard("men", data.men);
  const women = createBoard("women", data.women);
  const boardsBox = el("div", { className: "boards" }, [men.section, women.section]);
  const deckBox = el("div", { className: "deck" }, [boardsBox]);
  const title = el("h1");
  const lead = el("p", { className: "lead" });
  const summary = createCountrySummary();

  // Dragging a slider fires many changes: draw the boards once per frame.
  let redrawQueued = false;
  const filtersChanged = (): void => {
    if (redrawQueued) return;
    redrawQueued = true;
    requestAnimationFrame(() => {
      redrawQueued = false;
      redraw();
      // The panel stays open while you scroll, so show the new list from its start.
      backToBoardsTop(boardsBox, "instant");
    });
  };
  const options = filterOptions([...data.men.players, ...data.women.players]);
  dropUnknown(view.filters, options);
  const sheet = createFilterSheet(options, view.filters, filtersChanged);
  const filters = filterButton(view, (button) => sheet.toggle(button));
  const country = countryChip(view, options.orgs, () => {
    view.filters.orgs = [];
    sheet.sync(); // It can be open beside the page.
    filtersChanged();
    filters.button.focus({ preventScroll: true }); // The chip is gone, so the focus needs a place.
  });

  const popup = createPlayerPopup(data);
  const context: RowContext = {
    trendDays: data.trend_days,
    openPlayer: (entry, origin) => {
      saveView.waiting(); // The pop-up adds its own step to the history.
      popup.open(entry, origin);
    },
  };
  // Capture: before place.ts saves the scroll under this address.
  window.addEventListener("pagehide", saveView.waiting, { capture: true });

  // Back on this page: as many rows as before, so the old place is there again.
  let rowsBefore = savedPlace()?.rows ?? [];

  function redraw(): void {
    // Rows show the number they are sorted by in bold, and keep it even with
    // Details off (ratings.css).
    boardsBox.dataset.sort = view.sort;
    const only = onlyCountry(view, options.orgs);
    title.textContent = only ? `Players from ${only}` : "Table tennis player ratings";
    lead.textContent = snapshotText(data, view);
    const menShown = drawBoard(men, view, context, rowsBefore[0]);
    const womenShown = drawBoard(women, view, context, rowsBefore[1]);
    rowsBefore = [];
    summary.update(only, { men: menShown, women: womenShown });
    filters.update();
    country.update();
    const people = (n: number, one: string, many: string): string => (n === 0 ? `no ${many}` : countOf(n, one, many));
    sheet.setSummary(
      capitalise(`${people(menShown.length, "man", "men")} and ${people(womenShown.length, "woman", "women")} match.`),
    );
    saveView.now();
  }

  // Both / Men / Women goes in the top bar, just before the theme switch.
  const toggle = listToggle(view, { deckBox, boardsBox, men, women }, saveView.afterSlide);
  bar.insertBefore(toggle, bar.lastElementChild);

  app.replaceChildren(
    // The table-hero wrapper draws the header as a table (tt-theme.css part 3).
    el("section", { className: "table-hero" }, [
      title,
      lead,
      el("div", { className: "controls" }, [
        limitControl(view, redraw),
        sortControl(view, redraw),
        el("div", { className: "control-foot" }, [
          el("div", { className: "switches" }, [detailsControl(boardsBox), inactiveControl(view, redraw)]),
          el("div", { className: "filter-tools" }, [filters.button, country.element]),
        ]),
      ]),
    ]),
    summary.element,
    deckBox,
  );
  redraw();
}

startPage({ id: "ratings", loading: "Loading ratings…", load: loadLeaderboard, show });
