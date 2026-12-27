// Keep the home page view (Top N, sort, filters) in the address bar, so a
// view can be shared or bookmarked. Only settings that differ from the
// defaults are written, so the plain page keeps a plain address.
//
// Example: ?show=women&top=10&sort=age&hand=Left&org=JPN,CHN&age=18-25&min=20&rd=80&month=2024-05

import { DEFAULT_MIN_MATCHES } from "@/stats/players";
import { LIMITS, noFilters, SHOWS, SORT_KEYS, SORTS, type ViewState } from "./board-view";

export const DEFAULT_VIEW: ViewState = {
  show: "both",
  limit: 20,
  hideInactive: true,
  sort: "rating",
  dir: "desc",
  filters: noFilters(),
  month: null,
};

/** Address bar query (without "?") for a view. Empty for the default view. */
export function viewToQuery(view: ViewState): string {
  const q = new URLSearchParams();
  const f = view.filters;
  if (view.show !== DEFAULT_VIEW.show) q.set("show", view.show);
  if (view.limit !== DEFAULT_VIEW.limit) q.set("top", String(view.limit));
  if (!view.hideInactive) q.set("inactive", "show");
  if (view.sort !== DEFAULT_VIEW.sort) q.set("sort", view.sort);
  if (view.dir !== SORTS[view.sort].first) q.set("dir", view.dir);
  const lists: [string, string[]][] = [
    ["style", f.styles],
    ["hand", f.hands],
    ["grip", f.grips],
    ["cont", f.continents],
    ["org", f.orgs],
  ];
  for (const [key, values] of lists) if (values.length > 0) q.set(key, values.join(","));
  if (f.ageMin !== null || f.ageMax !== null) q.set("age", `${f.ageMin ?? ""}-${f.ageMax ?? ""}`);
  if (f.minMatches !== DEFAULT_MIN_MATCHES) q.set("min", String(f.minMatches));
  if (f.maxRd !== null) q.set("rd", String(f.maxRd));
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
  const view: ViewState = { ...DEFAULT_VIEW, filters: noFilters() };

  const show = SHOWS.find((s) => s === q.get("show"));
  if (show) view.show = show;
  else if (oneList && q.get("first") === "women") view.show = "women";
  const top = q.get("top");
  const limit = LIMITS.find((l) => String(l) === top);
  if (limit !== undefined) view.limit = limit;
  if (q.get("inactive") === "show") view.hideInactive = false;

  const sort = SORT_KEYS.find((s) => s === q.get("sort"));
  if (sort) view.sort = sort;
  const dir = q.get("dir");
  view.dir = dir === "asc" || dir === "desc" ? dir : SORTS[view.sort].first;

  const list = (key: string): string[] =>
    (q.get(key) ?? "")
      .split(",")
      .map((v) => v.trim())
      .filter((v) => v.length > 0);
  const f = view.filters;
  f.styles = list("style");
  f.hands = list("hand");
  f.grips = list("grip");
  f.continents = list("cont");
  f.orgs = list("org");

  const age = q.get("age")?.match(/^(\d*)-(\d*)$/);
  if (age) {
    const [low, high] = [age[1] ? Number(age[1]) : null, age[2] ? Number(age[2]) : null];
    if (low === null || high === null || low <= high) [f.ageMin, f.ageMax] = [low, high];
  }
  const min = Number(q.get("min"));
  if (Number.isInteger(min) && min >= 1) f.minMatches = min;
  const rd = Number(q.get("rd"));
  if (Number.isInteger(rd) && rd >= 1) f.maxRd = rd;
  // Whether there is a list for this month, main.ts checks: that depends on the data.
  const month = q.get("month");
  if (month && /^\d{4}-(0[1-9]|1[0-2])$/.test(month)) view.month = month;
  return view;
}
