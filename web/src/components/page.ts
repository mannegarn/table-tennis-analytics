// How every page starts: "Loading…", then the page, or an error with "Try again". A page only says what to load and how to show it.

import { errorNotice, loadingMessage } from "./notice";
import { keepPlaceholdersInTheme } from "./player-ui";
import { startShell } from "./shell";
import { chooseEarly } from "./show-choice";

interface PageStart<T> {
  /** Class on <main>, for CSS that is only for this page. */
  className?: string;
  /** Shown while the data is on its way. */
  loading: string;
  load: () => Promise<T>;
  /** Fill <main>. */
  show: (app: HTMLElement, data: T) => void;
}

export function startPage<T>({ className, loading, load, show }: PageStart<T>): void {
  startShell();
  chooseEarly();
  const found = document.querySelector<HTMLElement>("#app");
  if (!found) return;
  const app = found;
  if (className) app.classList.add(className);
  keepPlaceholdersInTheme(app);

  async function run(): Promise<void> {
    app.replaceChildren(loadingMessage(loading));
    const fail = (error: unknown): void => app.replaceChildren(errorNotice(error, () => void run()));
    let data: T;
    try {
      data = await load();
    } catch (error) {
      fail(error);
      return;
    }
    try {
      show(app, data);
      // The parts did not exist yet when the browser looked for the # part of a link.
      if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
    } catch (error) {
      // The data is there, so this is a mistake in our code. The notice hides where it is, so say it here.
      console.error(error);
      fail(error);
    }
  }
  void run();
}
