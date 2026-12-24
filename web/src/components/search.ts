// Player search box with a suggestion list (an ARIA combobox).

import type { Gender, PlayerEntry } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDecimal, plainText } from "@/lib/format";
import { GENDER_OWN } from "@/stats/players";
import { avatar, flag } from "./player-ui";
import "./search.css";

const MAX_SUGGESTIONS = 8;

interface IndexedPlayer {
  player: PlayerEntry;
  name: string;
  haystack: string;
}

/** Lower is better: full name starts with it, then a name word, then anywhere. */
function matchScore(entry: IndexedPlayer, query: string): number {
  if (entry.name.startsWith(query)) return 0;
  if (entry.name.split(" ").some((word) => word.startsWith(query))) return 1;
  return 2;
}

export const SEARCH_HINT = "Search a player, e.g. Calderano, Sun Yingsha, JPN";

export interface PlayerSearch {
  element: HTMLElement;
  /** The grey text in the empty box. */
  setHint: (text: string) => void;
  /** Offer only players of this gender; null offers everyone. */
  setGender: (gender: Gender | null) => void;
  /** Move keyboard focus to the search box. */
  focus: () => void;
}

export function createPlayerSearch(players: PlayerEntry[], onPick: (player: PlayerEntry) => void): PlayerSearch {
  const index: IndexedPlayer[] = players.map((player) => ({
    player,
    name: plainText(player.name),
    haystack: plainText(`${player.name} ${player.org ?? ""} ${player.country}`),
  }));

  const listId = "player-search-list";
  const input = el("input", {
    className: "search-input",
    attrs: {
      type: "search",
      role: "combobox",
      "aria-label": "Search for a player",
      "aria-autocomplete": "list",
      "aria-expanded": "false",
      "aria-controls": listId,
      autocomplete: "off",
      spellcheck: "false",
      placeholder: SEARCH_HINT,
    },
  });
  const list = el("ul", {
    className: "suggestions panel",
    attrs: { id: listId, role: "listbox", "aria-label": "Matching players" },
  });
  list.hidden = true;
  // Says "nothing found" to a screen reader: a list with no options is silent.
  const status = el("div", { className: "sr-only", attrs: { role: "status" } });

  let results: PlayerEntry[] = [];
  let active = -1;
  let onlyGender: Gender | null = null;

  function close(): void {
    list.hidden = true;
    status.textContent = "";
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
    active = -1;
  }

  function setActive(next: number): void {
    const options = list.querySelectorAll<HTMLLIElement>("[role=option]");
    active = results.length === 0 ? -1 : (next + results.length) % results.length;
    options.forEach((option, i) => {
      option.setAttribute("aria-selected", String(i === active));
    });
    const current = options[active];
    if (current) {
      input.setAttribute("aria-activedescendant", current.id);
      current.scrollIntoView({ block: "nearest" });
    }
  }

  function pick(player: PlayerEntry | undefined): void {
    if (!player) return;
    input.value = "";
    close();
    onPick(player);
  }

  function update(): void {
    const words = plainText(input.value.trim()).split(/\s+/).filter(Boolean);
    if (words.length === 0) {
      close();
      return;
    }
    const query = words.join(" ");
    results = index
      .filter((entry) => onlyGender === null || entry.player.gender === onlyGender)
      .filter((entry) => words.every((word) => entry.haystack.includes(word)))
      .sort((a, b) => matchScore(a, query) - matchScore(b, query) || b.player.rating - a.player.rating)
      .slice(0, MAX_SUGGESTIONS)
      .map((entry) => entry.player);

    const nothing =
      onlyGender === null
        ? "No listed player matches that."
        : `No player on the ${GENDER_OWN[onlyGender]} list matches that.`;
    status.textContent = results.length === 0 ? nothing : "";
    list.replaceChildren(
      ...(results.length === 0
        ? [el("li", { className: "no-match", text: nothing })]
        : results.map((player, i) =>
            el(
              "li",
              {
                className: "suggestion",
                attrs: { id: `${listId}-${i}`, role: "option", "aria-selected": "false" },
              },
              [
                avatar(player, player.gender, 32),
                el("span", { className: "s-name", text: player.name }),
                el("span", { className: "s-meta" }, [
                  flag(player),
                  el("span", {
                    text: `${player.org ?? ""} · ${player.gender === "men" ? "M" : "W"}${player.defaultRank != null ? ` #${player.defaultRank}` : ""}`,
                  }),
                ]),
                el("span", { className: "s-rating num", text: formatDecimal(player.rating) }),
              ],
            ),
          )),
    );
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
    setActive(0);
  }

  input.addEventListener("input", update);
  input.addEventListener("focus", () => {
    if (input.value.trim()) update();
  });
  input.addEventListener("blur", close);
  input.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (list.hidden) update();
      else setActive(active + (event.key === "ArrowDown" ? 1 : -1));
    } else if (event.key === "Enter") {
      event.preventDefault();
      pick(results[Math.max(active, 0)]);
    } else if (event.key === "Escape") {
      close();
    }
  });
  // mousedown, not click: it runs before the input's blur closes the list.
  list.addEventListener("mousedown", (event) => {
    event.preventDefault();
    const option = (event.target as Element).closest<HTMLElement>("[role=option]");
    if (!option) return;
    pick(results[Number(option.id.slice(listId.length + 1))]);
  });

  const element = el("div", { className: "search" }, [input, list, status]);
  return {
    element,
    setHint(text) {
      input.placeholder = text;
    },
    setGender(gender) {
      onlyGender = gender;
    },
    focus() {
      input.focus();
    },
  };
}
