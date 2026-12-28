// The tabs of the player page and their place in the address: ?player=...&tab=matches&year=2025
// Pure functions, tested in player-tabs.test.ts.

import { ANY_MATCH, filterToQuery } from "./match-filter";

export const TABS = { overview: "Overview", matches: "Matches", opponents: "Opponents", stats: "Stats" } as const;
export type PlayerTab = keyof typeof TABS;

/** Under this many matches everything fits on one page. */
export const MIN_FOR_TABS = 10;

const USUAL: PlayerTab = "overview";
const isTab = (value: string | null): value is PlayerTab => value !== null && Object.hasOwn(TABS, value);

/** Without a tab, a choice of matches opens the matches: links from before the tabs have only that. */
export function tabFromQuery(search: string): PlayerTab {
  const params = new URLSearchParams(search);
  const tab = params.get("tab");
  if (isTab(tab)) return tab;
  return Object.keys({ ...ANY_MATCH, order: null }).some((key) => params.has(key)) ? "matches" : USUAL;
}

/** Overview is left out. The choice of matches is in the address only while the matches show. */
export function tabToQuery(params: URLSearchParams, tab: PlayerTab): void {
  if (tab === USUAL) params.delete("tab");
  else params.set("tab", tab);
  if (tab === "matches") return;
  filterToQuery(params, ANY_MATCH);
  params.delete("order");
}
