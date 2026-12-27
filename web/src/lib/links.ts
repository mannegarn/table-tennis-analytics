// Links to the pages of this site. They leave out ".html": GitHub Pages and Vite
// both find the file without it.

/** Link to a player's details page, or to its search box without a player. */
export function playerUrl(playerSk?: string): string {
  const query = playerSk ? `?${new URLSearchParams({ player: playerSk }).toString()}` : "";
  return `${import.meta.env.BASE_URL}player${query}`;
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

/** Link to the list of all events and league seasons on the About page, or to those of one competition. */
export function eventsUrl(league?: string, competition?: string): string {
  const params = new URLSearchParams();
  if (league) params.set("league", league);
  if (league && competition) params.set("in", competition);
  const query = params.toString();
  return `${import.meta.env.BASE_URL}about${query ? `?${query}` : ""}#events`;
}

interface CountryList {
  /** With room for one list, start with the women. */
  womenFirst: boolean;
  /** Also players without a recent match. */
  inactive: boolean;
  /** Also players with only a few matches. */
  fewMatches: boolean;
  /** The list as it stood at the end of this month, e.g. "2024-05". Without it: today. */
  month?: string | undefined;
}

/** Link to everyone from a country on the ratings page (read by pages/ratings/view/view-url.ts). */
export function countryUrl(org: string, { womenFirst, inactive, fewMatches, month }: CountryList): string {
  const params = new URLSearchParams({ top: "all", org });
  if (womenFirst) params.set("first", "women");
  if (inactive) params.set("inactive", "show");
  if (fewMatches) params.set("min", "1");
  if (month) params.set("month", month);
  return `${import.meta.env.BASE_URL}?${params.toString()}`;
}
