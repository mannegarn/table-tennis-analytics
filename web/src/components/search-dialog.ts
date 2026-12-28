// The search in the top bar: the window that the button on every page opens. It finds players,
// countries, leagues and events, and each result opens its own page. The / key opens it too.
//
// The box is there at once, so you can type while the data is still on its way. The players are
// the largest file of the site, so a page that does not need them only gets them for a search.

import { loadAbout, loadLeaderboard } from "@/data/load";
import { el } from "@/lib/dom";
import { countryUrl, eventsUrl, eventUrl, playerUrl } from "@/lib/links";
import { savingData } from "@/lib/saving-data";
import { allPlayers } from "@/stats/players";
import {
  countryDetail,
  countryName,
  indexCountries,
  indexEvents,
  indexLeagues,
  indexPlayers,
  type SiteGroup,
  type SiteIndex,
  searchSite,
} from "@/stats/site-search";
import { morphDialog } from "./morph";
import { errorNotice, loadingMessage } from "./notice";
import { flag, leagueFlag } from "./player-ui";
import { createSearchBox, playerParts, type ResultGroup } from "./search";
import "./search-dialog.css";

// Moving the mouse to the light switch crosses the button. Only a short rest counts.
const REST_MS = 70;

const FLAG_WIDTH = 28;

// ---------- Data ----------

/** Run once per page, and again after an error. */
function once<T>(load: () => Promise<T>): () => Promise<T> {
  let request: Promise<T> | null = null;
  return () => {
    if (!request) {
      request = load();
      request.catch(() => {
        request = null;
      });
    }
    return request;
  };
}

interface Part {
  name: string;
  load: () => Promise<SiteIndex>;
}

/** What the search needs, in two files. Each can be searched as soon as it is there. */
const PARTS: readonly Part[] = [
  {
    name: "players and countries",
    load: once(async () => {
      const players = allPlayers(await loadLeaderboard());
      return { players: indexPlayers(players), countries: indexCountries(players) };
    }),
  },
  {
    name: "leagues and events",
    load: once(async () => {
      const { events } = await loadAbout();
      return { leagues: indexLeagues(events), events: indexEvents(events) };
    }),
  },
];

const namesOf = (parts: Iterable<Part>): string => [...parts].map(({ name }) => name).join(", ");

// ---------- Results ----------

/** A real link: Ctrl+click works, and its page is prepared on hover. The arrow keys go through them, not Tab. */
function option(href: string, parts: HTMLElement[]): HTMLElement {
  return el("a", { attrs: { href, tabindex: "-1" } }, parts);
}

/** A result that is not a player: flag, name and one short detail. */
function plainOption(href: string, picture: HTMLElement | null, name: string, detail: string): HTMLElement {
  return option(href, [
    el("span", { className: "s-flag" }, [picture]),
    el("span", { className: "s-name", text: name }),
    el("span", { className: "s-meta", text: detail }),
  ]);
}

function resultGroup(group: SiteGroup): ResultGroup {
  switch (group.kind) {
    case "players":
      return {
        label: "Players",
        options: group.items.map((player) => option(playerUrl(player.player_sk), playerParts(player))),
      };
    case "countries":
      return {
        label: "Countries",
        options: group.items.map((country) => {
          // With nobody on the usual lists, the link shows everyone.
          const everyone = country.active === 0;
          const href = countryUrl(country.org, { inactive: everyone, fewMatches: everyone });
          return plainOption(href, flag(country), countryName(country), countryDetail(country));
        }),
      };
    case "leagues":
      return {
        label: "Leagues",
        options: group.items.map(({ league, competition, flag: code, name, detail }) =>
          plainOption(eventsUrl(league, competition), leagueFlag(code, FLAG_WIDTH), name, detail),
        ),
      };
    case "events":
      return {
        label: "Events",
        options: group.items.map(({ event_sk, flag: code, name, detail }) =>
          plainOption(eventUrl(event_sk), leagueFlag(code, FLAG_WIDTH), name, detail),
        ),
      };
  }
}

// ---------- Window ----------

/** The window, made at the first opening. Gives back what opens it. */
function createDialog(button: HTMLElement): () => void {
  let index: SiteIndex = {};
  const waiting = new Set(PARTS);
  const loading = new Set<Part>();
  const failed = new Set<Part>();

  const search = createSearchBox({
    label: "Search for a player, country, league or event",
    listLabel: "Results",
    hint: "Player, country, league or event",
    stay: true,
    find: (text) => searchSite(index, text).map(resultGroup),
    // Not while a part is on its way or missing. The note says so.
    nothing: () => (waiting.size > 0 ? "" : "Nothing found."),
    onPick: () => dialog.close(), // At once: Back then shows this page without the window.
  });
  const closeButton = el("button", { className: "find-close", text: "Close", attrs: { type: "button" } });
  const note = el("div", { className: "find-note" });
  const inner = el("div", { className: "find-inner" }, [search.element, closeButton, note]);
  const dialog = el("dialog", { className: "find-player", attrs: { "aria-label": "Search" } }, [inner]);
  document.body.append(dialog);
  const morph = morphDialog(dialog, inner);

  function showNote(): void {
    const lines: HTMLElement[] = [];
    if (failed.size > 0) {
      const again = (): void => {
        search.focus(); // The button goes away.
        fill();
      };
      lines.push(errorNotice(new Error(`Could not load the ${namesOf(failed)}.`), again));
    }
    if (loading.size > 0) lines.push(loadingMessage(`Loading ${namesOf(loading)}…`));
    note.replaceChildren(...lines);
  }

  async function fillPart(part: Part): Promise<void> {
    try {
      const loaded = await part.load();
      index = { ...index, ...loaded }; // Only now: the other part may have come in between.
      waiting.delete(part);
    } catch {
      failed.add(part);
    }
    loading.delete(part);
    showNote();
    search.refresh();
  }

  /** Get every part that is not there yet. */
  function fill(): void {
    for (const part of waiting) {
      if (loading.has(part)) continue;
      failed.delete(part);
      loading.add(part);
      void fillPart(part);
    }
    showNote();
  }

  // The keyboard of a phone covers the lower part of the page. The list ends above it.
  const seen = window.visualViewport;
  const fitRoom = (): void => dialog.style.setProperty("--seen", `${seen?.height ?? window.innerHeight}px`);
  seen?.addEventListener("resize", fitRoom);

  closeButton.addEventListener("click", () => morph.close());
  // Chrome only empties a search box on the first Esc, and the window stayed open.
  dialog.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.isComposing) return;
    event.preventDefault();
    morph.close();
  });
  // Pressed and let go outside. Not when text in the box was selected with the mouse and let go there.
  let pressedOutside = false;
  dialog.addEventListener("pointerdown", (event) => {
    pressedOutside = event.target === dialog;
  });
  dialog.addEventListener("click", (event) => {
    if (pressedOutside && event.target === dialog) morph.close();
  });
  dialog.addEventListener("close", () => {
    search.clear();
    button.focus({ preventScroll: true });
  });

  return () => {
    fitRoom();
    morph.open(button);
    search.focus(); // In the tap itself, or an iPhone does not show its keyboard.
    fill();
  };
}

/** A key pressed here is text, or picks from a menu. */
const TYPING = "input:not([type=checkbox], [type=range]), textarea, select, [contenteditable]";

/** Make a button that is already on the page open the search. The / key then opens it too. */
export function wireSearchButton(button: HTMLButtonElement): void {
  let openDialog: (() => void) | undefined;
  const open = (): void => {
    openDialog ??= createDialog(button);
    openDialog();
  };
  button.addEventListener("click", open);

  let timer: number | undefined;
  const prepare = (): void => {
    // An error is not said here: opening tries again.
    if (!savingData()) PARTS.forEach(({ load }) => void load().catch(() => undefined));
  };
  button.addEventListener("pointerenter", (event) => {
    if (event.pointerType !== "touch") timer = window.setTimeout(prepare, REST_MS);
  });
  button.addEventListener("pointerleave", () => window.clearTimeout(timer));
  button.addEventListener("focus", () => {
    // With the keyboard. After the window closes the focus comes back here too, and all is loaded.
    if (button.matches(":focus-visible")) prepare();
  });

  document.addEventListener("keydown", (event) => {
    // Shift is fine: on a German keyboard / is Shift+7.
    if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey || event.defaultPrevented) return;
    if (event.target instanceof Element && event.target.closest(TYPING)) return;
    if (document.querySelector("dialog:modal")) return; // This window, or another one over the page.
    event.preventDefault(); // Else the / lands in the box.
    open();
  });
}
