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
