// Home page: men's and women's Glicko-2 ratings, side by side or, with room for
// one list, as two pages that slide.
//
// The view (what is sorted, filtered and shown) is one object. The controls change it,
// then the lists are drawn again from it. view/board-view.ts says what is in it. The players on
// the lists come from a snapshot: today, or the end of a past month (stats/snapshot.ts).

import "@/styles/index.css";
import { genderSwitch, hasRoomForBoth } from "@/components/gender-columns";
import { infoHint } from "@/components/info-panel";
import { startPage } from "@/components/page";
import { loadLeaderboard, loadMonth } from "@/data/load";
import type { LeaderboardData } from "@/data/types";
import { el } from "@/lib/dom";
import { capitalise, countOf } from "@/lib/format";
import { savedPlace } from "@/lib/place";
import { savingData } from "@/lib/saving-data";
import { DEFAULT_MIN_MATCHES, INACTIVE_DAYS } from "@/stats/players";
import { neighbours, pastSnapshot, type Snapshot } from "@/stats/snapshot";
import { createBoard, drawBoard, showMonth } from "./board";
import { countryChip, detailsControl, filterButton, inactiveControl, limitControl, sortControl } from "./controls";
import { createCountrySummary } from "./country-summary";
import { createFilterSheet, filterOptions, type OrgChoice, phone } from "./filter-sheet";
import { createHeading } from "./heading";
import { createMonthControls } from "./months/month-bar";
import { monthSwitch } from "./months/month-switch";
import { createPlayerPopup } from "./player-popup";
import type { RowContext } from "./player-row";
import { rowMotion } from "./row-motion";
import { createScoreboard } from "./scoreboard";
import { boardView, dropUnknown, moreThan, shownView, type ViewState } from "./view/board-view";
import { viewSaver } from "./view/save-view";
import { viewFromQuery } from "./view/view-url";
import "@/components/long-lists.css";
import "./ratings.css";
import "./filters.css";
import "./popup.css";
import "./months.css";

interface Start {
  today: LeaderboardData;
  /** What the lists show first. */
  now: Snapshot;
  /** The month in the address did not come, so the lists show today. */
  failed?: { month: string; error: unknown };
}

/** The ratings, and the month in the address if there is one: the page then starts in that month. */
async function loadStart(): Promise<Start> {
  const today = await loadLeaderboard();
  const now: Snapshot = { data: today, past: null };
  const { month } = viewFromQuery(location.search);
  // A month without a file is ignored, like every other wrong value in the address.
  if (month === null || !today.months.includes(month)) return { today, now };
  try {
    return { today, now: pastSnapshot(today, await loadMonth(month)) };
  } catch (error) {
    return { today, now, failed: { month, error } };
  }
}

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

function show(app: HTMLElement, { today, now: start, failed }: Start, bar: HTMLElement): void {
  let now = start;
  // The view starts from the address bar, so shared links open as they were.
  const view = viewFromQuery(location.search, !hasRoomForBoth());
  view.month = now.past?.month ?? null;
  /** The month in the address that did not come. It stays there, so Reload tries it again. */
  let missing = failed?.month ?? null;
  const saveView = viewSaver(view);
  const men = createBoard("men", now.data.men);
  const women = createBoard("women", now.data.women);
  const lists = [men.list, women.list];
  /** How many players pass the filters. */
  const pools = { men: 0, women: 0 };
  const columns = genderSwitch(bar, {
    start: view.show,
    save: (show) => {
      view.show = show;
      saveView.afterSlide();
    },
  });
  const { element: deckBox, boards: boardsBox } = columns.add({ men, women });
  const heading = createHeading(today, phone);
  const summary = createCountrySummary();

  // Dragging a slider fires many changes: draw the boards once per frame.
  let redrawQueued = false;
  const filtersChanged = (): void => {
    if (redrawQueued) return;
    redrawQueued = true;
    requestAnimationFrame(() => {
      redrawQueued = false;
      change();
      // The panel stays open while you scroll, so show the new list from its start.
      backToBoardsTop(boardsBox, "instant");
    });
  };
  const options = filterOptions(today);
  dropUnknown(view.filters, options);
  const sheet = createFilterSheet(options, view.filters, filtersChanged);
  const filters = filterButton(view, (button) => sheet.toggle(button));
  const country = countryChip(view, options.orgs, () => {
    view.filters.orgs = [];
    sheet.sync(); // It can be open beside the page.
    filtersChanged();
    filters.button.focus({ preventScroll: true }); // The chip is gone, so the focus needs a place.
  });
  const sort = sortControl(view, () => change());
  const limit = limitControl(view, () => change());

  const more = el("button", { className: "more-btn", text: "Show more", attrs: { type: "button" } });
  /** No button when the list you see has everybody. */
  const checkMore = (): void => {
    const { limit: most } = view;
    more.hidden = most === "all" || columns.shown().every((gender) => pools[gender] <= most);
  };
  columns.onChange(checkMore);
  more.addEventListener("click", () => {
    const from = lists.map((list) => list.children.length);
    view.limit = moreThan(view.limit);
    limit.choose(view.limit);
    change(from); // "All" adds rows while you scroll, and starts with fewer than there are now.
    if (!more.hidden) return;
    // The button had the focus, so it goes on to the first new line.
    for (const gender of columns.shown()) {
      const i = gender === "men" ? 0 : 1;
      const link = lists[i]?.children[from[i] ?? 0]?.querySelector("a");
      if (link) return link.focus({ preventScroll: true });
    }
  });

  const popup = createPlayerPopup();
  const context: RowContext = {
    trendDays: today.trend_days,
    clearFilters: () => {
      sheet.clear();
      filters.button.focus({ preventScroll: true }); // The button that was pressed is gone.
    },
    openPlayer: (entry, photo) => {
      saveView.waiting(); // The pop-up adds its own step to the history.
      popup.open(entry, photo, now);
    },
  };
  // Capture: before place.ts saves the scroll under this address.
  window.addEventListener("pagehide", saveView.waiting, { capture: true });

  /** Draw the lists again after a choice: who stays slides to the new place, and who is new fades in. */
  function change(rows?: number[]): void {
    const move = rowMotion(lists);
    redraw(rows);
    move();
  }

  /** rows: how many to draw at once, for a list that adds them while you scroll. */
  function redraw(rows: number[] = [], save = true): void {
    const shown = shownView(view);
    // Rows show the number they are sorted by in bold, and keep it even with
    // Details off (ratings.css). The same goes for the ± they are filtered by.
    boardsBox.dataset.sort = shown.sort;
    boardsBox.toggleAttribute("data-rd", shown.filters.maxRd !== null);
    const only = onlyCountry(shown, options.orgs);
    heading.update(only, now);
    const menShown = drawBoard(men, shown, context, rows[0]);
    const womenShown = drawBoard(women, shown, context, rows[1]);
    pools.men = menShown.length;
    pools.women = womenShown.length;
    checkMore();
    // Per country, so as if none was chosen: the number is how many players a tick would show.
    const anyCountry = { ...shown, filters: { ...shown.filters, orgs: [] } };
    sheet.setCounts(
      shown.filters.orgs.length === 0
        ? [...menShown, ...womenShown]
        : [men, women].flatMap(({ data }) => boardView(data, anyCountry).pool),
    );
    summary.update(only, { men: menShown, women: womenShown }, now.past);
    filters.update();
    country.update();
    const people = (n: number, one: string, many: string): string => (n === 0 ? `no ${many}` : countOf(n, one, many));
    sheet.setSummary(
      capitalise(`${people(menShown.length, "man", "men")} and ${people(womenShown.length, "woman", "women")} match.`),
    );
    if (save) saveView.now();
  }

  // ---------- Months ----------

  /** Put the page in the month of now, or back in today. The lists are not drawn yet. */
  function enterMonth(): void {
    view.month = now.past?.month ?? null;
    document.documentElement.classList.toggle("is-past", now.past !== null); // The green table (months.css).
    showMonth(men, now.data.men, view.month);
    showMonth(women, now.data.women, view.month);
    sort.update();
    sheet.setSnapshot(now);
    if (view.month === null || savingData()) return;
    // The months next to this one, for the arrows. An error shows when you go there.
    const { before, after } = neighbours(today.months, view.month);
    for (const month of [before, after]) if (month) loadMonth(month).catch(() => undefined);
  }
  const waiting = (on: boolean): void => {
    deckBox.classList.toggle("is-waiting", on);
    deckBox.setAttribute("aria-busy", String(on));
  };
  const goTo = monthSwitch(view.month, loadMonth, {
    onAsk: (month) => {
      months.choose(month);
      waiting(true);
    },
    onShow: (file) => {
      waiting(false);
      missing = null;
      now = file ? pastSnapshot(today, file) : { data: today, past: null };
      const move = rowMotion(lists);
      enterMonth();
      // As many rows as before, so the place on the page stays.
      redraw(lists.map((list) => list.children.length));
      move();
      months.announce(view.month);
    },
    onFail: (error, month, shown) => {
      waiting(false);
      months.choose(shown);
      months.fail(error, () => void goTo(month));
    },
  });
  const months = createMonthControls(today.months, (month) => void goTo(month));
  months.choose(view.month);
  if (failed) months.fail(failed.error, () => void goTo(failed.month));
  // A month can arrive while the pop-up is open, which has a step of its own in the history.
  // After the step back the address is the one from before that month.
  window.addEventListener("popstate", () => {
    const { month } = viewFromQuery(location.search);
    if (month !== view.month && month !== missing) saveView.now();
  });

  app.replaceChildren(
    // The table-hero wrapper draws the header as a table (tt-theme.css part 3).
    el("section", { className: "table-hero" }, [
      heading.title,
      heading.lead,
      createScoreboard(
        {
          limit: limit.element,
          sort: sort.element,
          switches: [detailsControl(boardsBox), inactiveControl(view, () => change())],
          tools: [filters.button, months.button, country.element],
        },
        sheet.top,
      ),
    ]),
    months.dock,
    summary.element,
    deckBox,
    more,
    infoHint(
      `Active players have a match in the last ${INACTIVE_DAYS} days. With no filter on, the lists have players with ${DEFAULT_MIN_MATCHES} or more matches.`,
    ),
  );
  enterMonth();
  // Back on this page: as many rows as before, so the old place is there again.
  redraw(savedPlace()?.rows, missing === null);
}

startPage({ loading: "Loading ratings…", load: loadStart, show });
