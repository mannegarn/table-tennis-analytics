// How every page starts: "Loading…", then the page, or an error with "Try again". A page only says what to load and how to show it.

import { errorNotice, loadingMessage } from "./notice";
import { keepPlaceholdersInTheme } from "./player-ui";
import { startShell } from "./shell";

interface PageStart<T> {
  /** Class on <main>, for CSS that is only for this page. */
  className?: string;
  /**
   * Both / Men / Women comes into the top bar with the data, so keep its room. Pages that always
   * have it say so in site-map.ts.
   */
  lists?: boolean;
  /** Shown while the data is on its way. */
  loading: string;
  load: () => Promise<T>;
  /** Fill <main>. bar is the row in the top bar, for a page with a control there. */
  show: (app: HTMLElement, data: T, bar: HTMLElement) => void;
}

export function startPage<T>({ className, lists, loading, load, show }: PageStart<T>): void {
  const bar = startShell();
  if (lists) bar.classList.add("with-lists");
  const found = document.querySelector<HTMLElement>("#app");
  if (!found) return;
  const app = found;
  if (className) app.classList.add(className);
  keepPlaceholdersInTheme(app);

  async function run(): Promise<void> {
    app.replaceChildren(loadingMessage(loading));
    try {
      show(app, await load(), bar);
      // The parts did not exist yet when the browser looked for the # part of a link.
      if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
    } catch (error) {
      app.replaceChildren(errorNotice(error, () => void run()));
    }
  }
  void run();
}
