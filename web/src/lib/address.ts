// One choice of a page in the address bar, so a link opens the page as it was.

/** The choice in the address, or the usual one if there is none or it is not one of these. */
export function readChoice<T extends string>(key: string, choices: readonly T[], usual: T): T {
  const value = new URLSearchParams(location.search).get(key);
  return choices.find((choice) => choice === value) ?? usual;
}

/** Keep a choice in the address. The usual one is left out, so the plain page has a plain address. */
export function saveChoice(key: string, value: string, usual: string): void {
  const params = new URLSearchParams(location.search);
  if (value === usual) params.delete(key);
  else params.set(key, value);
  const query = params.toString();
  history.replaceState(history.state, "", `${location.pathname}${query ? `?${query}` : ""}${location.hash}`);
}
