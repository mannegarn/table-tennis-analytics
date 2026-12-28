// A search box with its results under it (an ARIA combobox). createSearchBox() is the box, for
// any kind of result. createPlayerSearch() is the one that only finds players. What is found,
// and in what order: stats/site-search.ts.

import type { Gender, PlayerEntry } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDecimal } from "@/lib/format";
import { GENDER_OWN } from "@/stats/players";
import { findPlayers, indexPlayers } from "@/stats/site-search";
import { avatar, flagInList } from "./player-ui";
import "./search.css";

const MAX_SUGGESTIONS = 8;

const SEARCH_HINT = "Search by name or country";

/** Results with a heading, or without one if there is only one kind. */
export interface ResultGroup {
  label?: string;
  options: HTMLElement[];
}

interface SearchBoxOptions {
  /** The name of the box for screen readers. */
  label: string;
  listLabel: string;
  /** The grey text in the empty box. */
  hint: string;
  find: (text: string) => ResultGroup[];
  /** Shown when nothing is found. Empty while it is too early to say. */
  nothing: () => string;
  /** The place of the picked result, from 0. If it is a link, the browser opens it. */
  onPick: (place: number) => void;
  /**
   * The list also stays when the box loses the focus, as in the search window: there it covers
   * nothing, and a phone takes the focus away with its keyboard.
   */
  stay?: boolean;
}

interface SearchBox {
  element: HTMLElement;
  setHint: (text: string) => void;
  /** Look for the same text again, when there is more to search in. */
  refresh: () => void;
  /** Empty the box and close the list. */
  clear: () => void;
  /** Move keyboard focus to the search box. */
  focus: () => void;
}

/** Search boxes made so far. A page can have more than one, and each list needs an ID of its own. */
let boxes = 0;

export function createSearchBox(from: SearchBoxOptions): SearchBox {
  const { label, listLabel, hint, find, nothing, onPick, stay = false } = from;
  boxes += 1;
  const listId = `search-list-${boxes}`;
  const input = el("input", {
    className: "search-input",
    attrs: {
      type: "search",
      role: "combobox",
      "aria-label": label,
      "aria-autocomplete": "list",
      "aria-expanded": "false",
      "aria-controls": listId,
      autocomplete: "off",
      spellcheck: "false",
      placeholder: hint,
    },
  });
  const list = el("div", {
    className: "suggestions panel",
    attrs: { id: listId, role: "listbox", "aria-label": listLabel },
  });
  list.hidden = true;
  // A list without options is silent, so this says it to a screen reader.
  const status = el("div", { className: "sr-only", attrs: { role: "status" } });

  let options: HTMLElement[] = [];
  let active = -1;
  /** Chosen with the arrow keys, so results that come later do not take it away. */
  let moved = false;

  function close(): void {
    list.hidden = true;
    status.textContent = "";
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
    active = -1;
    moved = false;
  }

  function setActive(next: number): void {
    active = options.length === 0 ? -1 : (next + options.length) % options.length;
    options.forEach((option, i) => {
      option.setAttribute("aria-selected", String(i === active));
    });
    const current = options[active];
    if (!current) {
      input.removeAttribute("aria-activedescendant");
      return;
    }
    input.setAttribute("aria-activedescendant", current.id);
    if (active === 0) {
      list.scrollTop = 0; // Its heading is then in view too.
    } else {
      current.scrollIntoView({ block: "nearest" });
    }
  }

  function groupElement({ label: heading, options: own }: ResultGroup): HTMLElement[] {
    if (!heading) return own;
    const title = el("div", { className: "s-heading", text: heading, attrs: { "aria-hidden": "true" } });
    return [el("div", { attrs: { role: "group", "aria-label": heading } }, [title, ...own])];
  }

  function update(): void {
    const text = input.value.trim();
    const groups = text ? find(text) : [];
    options = groups.flatMap((group) => group.options);
    const empty = text && options.length === 0 ? nothing() : "";
    if (options.length === 0 && !empty) {
      close();
      return;
    }
    options.forEach((option, i) => {
      option.id = `${listId}-${i}`;
      option.classList.add("suggestion");
      option.setAttribute("role", "option");
    });
    status.textContent = empty;
    list.replaceChildren(
      ...(empty ? [el("div", { className: "no-match", text: empty })] : groups.flatMap(groupElement)),
    );
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
    setActive(0);
  }

  function refresh(): void {
    const kept = moved ? options[active]?.getAttribute("href") : null;
    update();
    if (!kept) return;
    const place = options.findIndex((option) => option.getAttribute("href") === kept);
    if (place < 0) return;
    setActive(place);
    moved = true;
  }

  function clear(): void {
    input.value = "";
    options = [];
    list.replaceChildren();
    close();
  }

  input.addEventListener("input", () => {
    moved = false;
    update();
  });
  input.addEventListener("focus", () => {
    if (list.hidden) update();
  });
  if (!stay) input.addEventListener("blur", close);
  input.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (list.hidden) {
        update();
        return;
      }
      setActive(active + (event.key === "ArrowDown" ? 1 : -1));
      moved = true;
    } else if (event.key === "Enter" && !event.isComposing) {
      event.preventDefault();
      if (!list.hidden) options[active]?.click();
    } else if (event.key === "Escape" && !stay) {
      close();
    }
  });
  // The focus stays in the box, or the list would close before the click.
  list.addEventListener("mousedown", (event) => event.preventDefault());
  list.addEventListener("click", (event) => {
    const option = (event.target as Element).closest<HTMLElement>("[role=option]");
    if (!option) return;
    // Ctrl, Shift and the like open a link beside this page, so the list stays.
    const beside = event.ctrlKey || event.metaKey || event.shiftKey || event.altKey;
    if (beside && option.hasAttribute("href")) return;
    onPick(options.indexOf(option));
  });

  return {
    element: el("div", { className: "search" }, [input, list, status]),
    setHint(text) {
      input.placeholder = text;
    },
    refresh,
    clear,
    focus() {
      input.focus();
    },
  };
}

/** What a result says about a player. */
export function playerParts(player: PlayerEntry): HTMLElement[] {
  const rank = player.defaultRank != null ? ` #${player.defaultRank}` : "";
  return [
    avatar(player, player.gender, 32),
    el("span", { className: "s-name", text: player.name }),
    el("span", { className: "s-meta" }, [
      flagInList(player),
      el("span", { text: `${player.org ? `${player.org} · ` : ""}${player.gender === "men" ? "M" : "W"}${rank}` }),
    ]),
    el("span", { className: "s-rating num", text: formatDecimal(player.rating) }),
  ];
}

export interface PlayerSearch {
  element: HTMLElement;
  /** The grey text in the empty box. */
  setHint: (text: string) => void;
  /** Offer only players of this gender; null offers everyone. */
  setGender: (gender: Gender | null) => void;
  /** Move keyboard focus to the search box. */
  focus: () => void;
}

/** label is the name of the box for screen readers. */
export function createPlayerSearch(
  players: PlayerEntry[],
  onPick: (player: PlayerEntry) => void,
  label = "Search for a player",
): PlayerSearch {
  const index = indexPlayers(players);
  let results: PlayerEntry[] = [];
  let onlyGender: Gender | null = null;
  const { element, setHint, clear, focus } = createSearchBox({
    label,
    listLabel: "Matching players",
    hint: SEARCH_HINT,
    find(text) {
      results = findPlayers(index, text, MAX_SUGGESTIONS, onlyGender);
      return [{ options: results.map((player) => el("div", {}, playerParts(player))) }];
    },
    nothing: () =>
      onlyGender === null
        ? "No listed player matches that."
        : `No player on the ${GENDER_OWN[onlyGender]} list matches that.`,
    onPick(place) {
      const player = results[place];
      if (!player) return;
      clear();
      onPick(player);
    },
  });
  return {
    element,
    setHint,
    setGender(gender) {
      onlyGender = gender;
    },
    focus,
  };
}
