// Keep the home page view (Top N, sort, filters) in the address bar, so a
// view can be shared or bookmarked. Only settings that differ from the
// defaults are written, so the plain page keeps a plain address.
//
// Example: ?show=women&top=10&sort=age&hand=Left&org=JPN,CHN&age=18-25&min=20

import {
  type BoardShow,
  DEFAULT_DIR,
  DEFAULT_MIN_MATCHES,
  type Limit,
  noFilters,
  type SortDir,
  type SortKey,
  type ViewState,
} from "./board-view";

export const DEFAULT_VIEW: ViewState = {
  show: "both",
  limit: 20,
  hideInactive: true,
  sort: "rating",
  dir: "desc",
  filters: noFilters(),
};

const SHOWS: readonly BoardShow[] = ["both", "men", "women"];
const LIMITS: readonly Limit[] = [10, 20, 50, 100, "all"];
const SORTS: readonly SortKey[] = ["rating", "peak_rating", "win_pct", "matches", "age", "trend"];

/** Address bar query (without "?") for a view. Empty for the default view. */
export function viewToQuery(view: ViewState): string {
  const q = new URLSearchParams();
  const f = view.filters;
  if (view.show !== DEFAULT_VIEW.show) q.set("show", view.show);
  if (view.limit !== DEFAULT_VIEW.limit) q.set("top", String(view.limit));
  if (!view.hideInactive) q.set("inactive", "show");
  if (view.sort !== DEFAULT_VIEW.sort) q.set("sort", view.sort);
  if (view.dir !== DEFAULT_DIR[view.sort]) q.set("dir", view.dir);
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
  // Keep commas readable in the address bar.
  return q.toString().replaceAll("%2C", ",");
}

/** Read a view from the address bar. Anything unknown or broken is ignored. */
export function viewFromQuery(search: string): ViewState {
  const q = new URLSearchParams(search);
  const view: ViewState = { ...DEFAULT_VIEW, filters: noFilters() };

  const show = SHOWS.find((s) => s === q.get("show"));
  if (show) view.show = show;
  const top = q.get("top");
  const limit = LIMITS.find((l) => String(l) === top);
  if (limit !== undefined) view.limit = limit;
  if (q.get("inactive") === "show") view.hideInactive = false;

  const sort = SORTS.find((s) => s === q.get("sort"));
  if (sort) view.sort = sort;
  const dir = q.get("dir");
  view.dir = dir === "asc" || dir === "desc" ? (dir as SortDir) : DEFAULT_DIR[view.sort];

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
    f.ageMin = age[1] ? Number(age[1]) : null;
    f.ageMax = age[2] ? Number(age[2]) : null;
  }
  const min = Number(q.get("min"));
  if (Number.isInteger(min) && min >= 1) f.minMatches = min;
  return view;
}
