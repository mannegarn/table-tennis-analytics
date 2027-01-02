// Links to the pages of this site. They leave out ".html": GitHub Pages and Vite
// both find the file without it.

/** Link to a player's own page. */
export function playerUrl(playerSk: string): string {
  return `${import.meta.env.BASE_URL}player?${new URLSearchParams({ player: playerSk }).toString()}`;
}

/** Link to the matches of a player in one year (read by pages/player/match-filter.ts). */
export function yearMatchesUrl(playerSk: string, year: string): string {
  const params = new URLSearchParams({ player: playerSk, tab: "matches", year });
  return `${import.meta.env.BASE_URL}player?${params.toString()}`;
}

/** Link to the matches of a player in one tournament series, such as "WTT Champions". */
export function seriesMatchesUrl(playerSk: string, series: string): string {
  const params = new URLSearchParams({ player: playerSk, tab: "matches", series });
  return `${import.meta.env.BASE_URL}player?${params.toString()}`;
}

/** Link to the Stats tab of a player. */
export function playerStatsUrl(playerSk: string): string {
  return `${import.meta.env.BASE_URL}player?${new URLSearchParams({ player: playerSk, tab: "stats" }).toString()}`;
}

/** Link to a list of the page "Best against", by its name in the address (pages/best/lists.ts). tab: "strongest" for
    its ratings. Without it, the win rates. own: "show" for a list that hides the players of the group itself. */
export function bestUrl(list: string, tab?: "strongest", own?: "show"): string {
  const query = new URLSearchParams({ list, ...(tab && { by: tab }), ...(own && { own }) });
  return `${import.meta.env.BASE_URL}best?${query.toString()}`;
}

/** Link to the head to head page for one or two players. */
export function h2hUrl(playerSk: string, compareSk?: string): string {
  const params = new URLSearchParams({ player: playerSk });
  if (compareSk) params.set("compare", compareSk);
  return `${import.meta.env.BASE_URL}h2h?${params.toString()}`;
}

/** Link to the finals of a player, or of everyone. */
export function finalsUrl(playerSk?: string): string {
  const query = playerSk ? `?${new URLSearchParams({ player: playerSk }).toString()}` : "";
  return `${import.meta.env.BASE_URL}finals${query}`;
}

/** Link to the page of one event or league season. */
export function eventUrl(eventSk: string): string {
  return `${import.meta.env.BASE_URL}event?${new URLSearchParams({ id: eventSk }).toString()}`;
}

/** Link to the list of all events and league seasons, of men and women, or to those of one competition. */
export function eventsUrl(league?: string, competition?: string): string {
  // "All events" is what these links say, also after a choice for the men or the women.
  if (!league) return `${import.meta.env.BASE_URL}events?show=both`;
  const params = new URLSearchParams({ league });
  if (competition) params.set("in", competition);
  return `${import.meta.env.BASE_URL}events?${params.toString()}`;
}

/** Link to the player consistency list. */
export function consistencyUrl(): string {
  return `${import.meta.env.BASE_URL}consistency`;
}

/** Link to the rating distributions page. */
export function distributionsUrl(): string {
  return `${import.meta.env.BASE_URL}distributions`;
}

/** Link to the page that says how the ratings work, or to one part of it: a key of RATING_PARTS (stats/rating-parts.ts). */
export function howItWorksUrl(part?: string): string {
  return `${import.meta.env.BASE_URL}how-it-works${part ? `#${part}` : ""}`;
}

interface CountryList {
  /**
   * Whose list to start with, where one shows at a time. It also keeps an older choice of Men or
   * Women from hiding the player you came from.
   */
  first?: "men" | "women";
  /** Also players without a recent match. */
  inactive: boolean;
  /** Also players with only a few matches. */
  fewMatches: boolean;
  /** The list as it stood at the end of this month, e.g. "2024-05". Without it: today. */
  month?: string | undefined;
}

/** Link to everyone from a country on the ratings page (read by pages/ratings/view/view-url.ts). */
export function countryUrl(org: string, { first, inactive, fewMatches, month }: CountryList): string {
  const params = new URLSearchParams({ org });
  if (first) params.set("first", first);
  if (inactive) params.set("inactive", "show");
  if (fewMatches) params.set("min", "1");
  if (month) params.set("month", month);
  return `${import.meta.env.BASE_URL}?${params.toString()}`;
}
