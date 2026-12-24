// Writes the view to the address bar, so it can be shared.

import type { ViewState } from "./board-view";
import { viewToQuery } from "./view-url";

// A new address makes Chrome go through every link on the page again: 120ms with
// 900 rows. So a slide saves it once the lists are at rest.
const AFTER_SLIDE_MS = 800;

export interface ViewSaver {
  now: () => void;
  afterSlide: () => void;
  /** Save a view that is still waiting. */
  waiting: () => void;
}

export function viewSaver(view: ViewState): ViewSaver {
  let timer = 0;
  const now = (): void => {
    const query = viewToQuery(view);
    // history.state is kept: the player pop-up marks its history entry there.
    history.replaceState(history.state, "", query ? `?${query}` : location.pathname);
  };
  const waiting = (): void => {
    if (timer === 0) return;
    window.clearTimeout(timer);
    timer = 0;
    now();
  };
  return {
    now,
    waiting,
    afterSlide: () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(waiting, AFTER_SLIDE_MS);
    },
  };
}
