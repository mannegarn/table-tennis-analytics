// Keep the home page view (sort, filters) in the address bar, so a
// view can be shared or bookmarked. Only settings that differ from the
// defaults are written, so the plain page keeps a plain address.
//
// Example: ?show=women&sort=age&hand=Left&org=JPN,CHN&age=18-25&min=20&rd=80&month=2024-05

import { filtersFromQuery, filtersToQuery, noFilters } from "@/stats/player-filters";
import { SHOWS } from "@/stats/players";
import { SORT_KEYS, SORTS, type ViewState } from "./board-view";

export const DEFAULT_VIEW: ViewState = {
  show: "both",
  hideInactive: true,
  sort: "rating",
  dir: "desc",
  filters: noFilters(),
  month: null,
};

/** Address bar query (without "?") for a view. Empty for the default view. */
export function viewToQuery(view: ViewState): string {
  const q = new URLSearchParams();
  if (view.show !== DEFAULT_VIEW.show) q.set("show", view.show);
  if (!view.hideInactive) q.set("inactive", "show");
  if (view.sort !== DEFAULT_VIEW.sort) q.set("sort", view.sort);
  if (view.dir !== SORTS[view.sort].first) q.set("dir", view.dir);
  filtersToQuery(q, view.filters);
  if (view.month !== null) q.set("month", view.month);
  // Keep commas readable in the address bar.
  return q.toString().replaceAll("%2C", ",");
}

/**
 * Read a view from the address bar. Anything unknown or broken is ignored. oneList: there
 * is no room for both lists. Then "first" says which one to start with (countryUrl in links.ts).
 */
export function viewFromQuery(search: string, oneList = false): ViewState {
  const q = new URLSearchParams(search);
  const view: ViewState = { ...DEFAULT_VIEW, filters: filtersFromQuery(q) };

  const show = SHOWS.find((s) => s === q.get("show"));
  if (show) view.show = show;
  else if (oneList && q.get("first") === "women") view.show = "women";
  if (q.get("inactive") === "show") view.hideInactive = false;

  const sort = SORT_KEYS.find((s) => s === q.get("sort"));
  if (sort) view.sort = sort;
  const dir = q.get("dir");
  view.dir = dir === "asc" || dir === "desc" ? dir : SORTS[view.sort].first;

  // Whether there is a list for this month, main.ts checks: that depends on the data.
  const month = q.get("month");
  if (month && /^\d{4}-(0[1-9]|1[0-2])$/.test(month)) view.month = month;
  return view;
}
