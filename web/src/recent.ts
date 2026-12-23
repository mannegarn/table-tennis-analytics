// Entry of the "Last 30 days" page (recent.html). Its parts: recent-view.ts.

import "./styles/base.css";
import "./styles/player.css";
import "./styles/recent.css";
import "./styles/tt-theme.css";

import { loadRecent } from "./data";
import { keepPlaceholdersInTheme } from "./player-ui";
import { recentPage } from "./recent-view";
import { errorNotice, loadingMessage, mountShell } from "./shell";

function start(): void {
  mountShell("recent");
  const app = document.querySelector<HTMLElement>("#app");
  if (!app) return;
  app.classList.add("recent-page");

  async function load(): Promise<void> {
    if (!app) return;
    app.replaceChildren(loadingMessage("Loading…"));
    try {
      app.replaceChildren(...recentPage(await loadRecent()));
      keepPlaceholdersInTheme(app);
      // The parts did not exist when the browser looked for the # part of a link.
      if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      app.replaceChildren(errorNotice(message, () => void load()));
    }
  }

  void load();
}

start();
