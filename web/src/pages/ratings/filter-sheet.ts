// The filter menu. It grows out of the Filters button (src/components/morph.ts), and
// every tap applies at once, so the boards update while you choose.
//
// Computer and tablet: a panel that floats over the right side of the page.
// It does not block the page, so it can stay open while you scroll and open
// players. Nothing behind it moves, even where the panel covers it.
// Phone: a sheet at the bottom that covers the page, as there is no room
// for both.
//
// It edits the Filters object it is given and then calls onChange().

import { morphDialog } from "@/components/morph";
import { styleIcon } from "@/components/player-ui";
import type { Player } from "@/data/types";
import { el } from "@/lib/dom";
import { plainText, titleCase } from "@/lib/format";
import { type Filters, noFilters } from "./board-view";

interface Choice {
  value: string;
  label: string;
  count: number;
}

export interface OrgChoice extends Choice {
  flagUrl: string | null;
}

/** What can be picked, worked out from the players in the data. */
export interface FilterOptions {
  styles: Choice[];
  hands: Choice[];
  grips: Choice[];
  continents: Choice[];
  orgs: OrgChoice[];
  ageLow: number;
  ageHigh: number;
  matchesHigh: number;
}

// The same width as the phone breakpoint in filters.css.
const phone = matchMedia("(max-width: 600px)");

const HAND_LABELS: Record<string, string> = { Right: "Right-handed", Left: "Left-handed" };

/** Count each value of a field, most common first. "Unknown" is left out. */
function choicesFor(players: Player[], field: "style" | "hand" | "grip" | "continent"): Choice[] {
  const counts = new Map<string, number>();
  for (const p of players) {
    const value = p[field];
    if (value && value !== "Unknown") counts.set(value, (counts.get(value) ?? 0) + 1);
  }
  return [...counts]
    .sort((a, b) => b[1] - a[1])
    .map(([value, count]) => ({ value, label: field === "hand" ? (HAND_LABELS[value] ?? value) : value, count }));
}

export function filterOptions(players: Player[]): FilterOptions {
  const orgs = new Map<string, OrgChoice>();
  for (const p of players) {
    if (!p.org) continue;
    const known = orgs.get(p.org);
    if (known) known.count += 1;
    else orgs.set(p.org, { value: p.org, label: titleCase(p.country), count: 1, flagUrl: p.flag_url });
  }
  const ages = players.map((p) => p.age).filter((a): a is number => a !== null);
  return {
    styles: choicesFor(players, "style"),
    hands: choicesFor(players, "hand"),
    grips: choicesFor(players, "grip"),
    continents: choicesFor(players, "continent"),
    orgs: [...orgs.values()].sort((a, b) => b.count - a.count || a.label.localeCompare(b.label)),
    ageLow: Math.min(...ages),
    ageHigh: Math.max(...ages),
    // A slider up to the busiest player would make the useful low end tiny.
    matchesHigh: 150,
  };
}

export interface FilterSheet {
  /** Open the menu, growing out of origin (the Filters button), or close it if open. */
  toggle: (origin: HTMLElement) => void;
  /** Show the filters as they are now, after a change outside the menu. */
  sync: () => void;
  /** Update the "Showing ..." line at the bottom. */
  setSummary: (text: string) => void;
}

/** One group of on/off chips, e.g. Right-handed / Left-handed. */
function chipGroup(
  choices: Choice[],
  selected: () => string[],
  toggle: (value: string) => void,
  withIcons = false,
): { element: HTMLElement; sync: () => void } {
  const chips = choices.map((choice) => {
    const icon = withIcons ? styleIcon(choice.value) : null;
    // The chip's text already names the style, so screen readers skip the icon.
    icon?.removeAttribute("role");
    icon?.removeAttribute("aria-label");
    icon?.setAttribute("aria-hidden", "true");
    const chip = el("button", { className: "chip", attrs: { type: "button" } }, [
      icon,
      el("span", { text: choice.label }),
    ]);
    chip.addEventListener("click", () => toggle(choice.value));
    return { chip, value: choice.value };
  });
  const sync = (): void => {
    for (const { chip, value } of chips) chip.setAttribute("aria-pressed", String(selected().includes(value)));
  };
  return {
    element: el(
      "div",
      { className: "chips" },
      chips.map((c) => c.chip),
    ),
    sync,
  };
}

function group(title: string, ...children: (HTMLElement | null)[]): HTMLElement {
  return el("section", { className: "f-group" }, [el("h3", { text: title }), ...children]);
}

export function createFilterSheet(options: FilterOptions, filters: Filters, onChange: () => void): FilterSheet {
  const syncs: (() => void)[] = [];
  const syncAll = (): void => {
    for (const sync of syncs) sync();
  };
  const changed = (): void => {
    syncAll();
    onChange();
  };
  const toggleIn = (list: string[], value: string): void => {
    const i = list.indexOf(value);
    if (i >= 0) list.splice(i, 1);
    else list.push(value);
    changed();
  };

  // ---------- Chip groups ----------
  const chipSection = (
    title: string,
    choices: Choice[],
    key: "styles" | "hands" | "grips" | "continents",
    withIcons = false,
  ): HTMLElement | null => {
    if (choices.length === 0) return null;
    const chips = chipGroup(
      choices,
      () => filters[key],
      (v) => toggleIn(filters[key], v),
      withIcons,
    );
    syncs.push(chips.sync);
    return group(title, chips.element);
  };

  // ---------- Age: two-handled slider ----------
  const ageLowInput = el("input", {
    attrs: { type: "range", min: String(options.ageLow), max: String(options.ageHigh), "aria-label": "Youngest age" },
  });
  const ageHighInput = el("input", {
    attrs: { type: "range", min: String(options.ageLow), max: String(options.ageHigh), "aria-label": "Oldest age" },
  });
  const ageFill = el("div", { className: "range-fill" });
  const ageValue = el("span", { className: "f-value" });
  const syncAge = (): void => {
    const low = filters.ageMin ?? options.ageLow;
    const high = filters.ageMax ?? options.ageHigh;
    ageLowInput.value = String(low);
    ageHighInput.value = String(high);
    const span = options.ageHigh - options.ageLow || 1;
    ageFill.style.left = `${((low - options.ageLow) / span) * 100}%`;
    ageFill.style.right = `${((options.ageHigh - high) / span) * 100}%`;
    if (filters.ageMin === null && filters.ageMax === null) ageValue.textContent = "Any age";
    else if (filters.ageMin === null) ageValue.textContent = `Up to ${high}`;
    else if (filters.ageMax === null) ageValue.textContent = `${low} and over`;
    else ageValue.textContent = `${low} to ${high} years`;
  };
  const onAge = (moved: "low" | "high"): void => {
    let low = Number(ageLowInput.value);
    let high = Number(ageHighInput.value);
    // The handles never cross: the one being moved stops at the other.
    if (low > high) {
      if (moved === "low") low = high;
      else high = low;
    }
    // A handle at the end of the slider means "no limit on that side".
    filters.ageMin = low === options.ageLow ? null : low;
    filters.ageMax = high === options.ageHigh ? null : high;
    changed();
  };
  ageLowInput.addEventListener("input", () => onAge("low"));
  ageHighInput.addEventListener("input", () => onAge("high"));
  syncs.push(syncAge);
  const ageSection = group(
    "Age",
    ageValue,
    el("div", { className: "dual-range" }, [
      el("div", { className: "range-track" }, [ageFill]),
      ageLowInput,
      ageHighInput,
    ]),
  );

  // ---------- Matches played: one slider ----------
  const matchesInput = el("input", {
    attrs: {
      type: "range",
      min: "1",
      max: String(options.matchesHigh),
      step: "1",
      "aria-label": "Fewest matches played",
    },
  });
  const matchesFill = el("div", { className: "range-fill" });
  const matchesValue = el("span", { className: "f-value" });
  matchesInput.addEventListener("input", () => {
    filters.minMatches = Number(matchesInput.value);
    changed();
  });
  syncs.push(() => {
    const clamped = Math.min(Math.max(filters.minMatches, 1), options.matchesHigh);
    matchesInput.value = String(clamped);
    const pct = ((clamped - 1) / (options.matchesHigh - 1 || 1)) * 100;
    matchesFill.style.left = "0%";
    matchesFill.style.right = `${100 - pct}%`;
    matchesValue.textContent = filters.minMatches <= 1 ? "Any (1+)" : `At least ${filters.minMatches}`;
  });
  const matchesSection = group(
    "Matches played",
    matchesValue,
    el("div", { className: "single-range" }, [el("div", { className: "range-track" }, [matchesFill]), matchesInput]),
  );

  // ---------- Country: search and tick ----------
  const orgSearch = el("input", {
    className: "f-search",
    attrs: { type: "search", placeholder: "Search countries", "aria-label": "Search countries", autocomplete: "off" },
  });
  const orgRows = options.orgs.map((org) => {
    const box = el("input", { attrs: { type: "checkbox" } });
    box.addEventListener("change", () => toggleIn(filters.orgs, org.value));
    const flagImg = org.flagUrl
      ? el("img", {
          className: "flag",
          // crossorigin matches the other flag images, so they share one cached copy.
          attrs: { src: org.flagUrl, alt: "", width: "20", height: "15", loading: "lazy", crossorigin: "anonymous" },
        })
      : null;
    const row = el("label", { className: "org-row" }, [
      box,
      flagImg,
      el("span", { className: "org-name", text: org.label }),
      el("span", { className: "org-count", text: String(org.count) }),
    ]);
    const haystack = plainText(`${org.label} ${org.value}`);
    return { row, box, org, haystack };
  });
  const orgList = el(
    "div",
    { className: "org-list" },
    orgRows.map((r) => r.row),
  );
  orgSearch.addEventListener("input", () => {
    const query = plainText(orgSearch.value.trim());
    for (const r of orgRows) r.row.hidden = query !== "" && !r.haystack.includes(query);
  });
  const orgPicked = el("span", { className: "f-value" });
  syncs.push(() => {
    for (const r of orgRows) r.box.checked = filters.orgs.includes(r.org.value);
    orgPicked.textContent = filters.orgs.length > 0 ? `${filters.orgs.length} picked` : "Any country";
  });
  const orgSection = group("Country", orgPicked, orgSearch, orgList);

  // ---------- Sheet ----------
  const closeButton = el("button", {
    className: "sheet-close",
    text: "×",
    attrs: { type: "button", "aria-label": "Close filters" },
  });
  const clearButton = el("button", { className: "sheet-clear", text: "Clear all", attrs: { type: "button" } });
  const doneButton = el("button", { className: "sheet-done", text: "Show results", attrs: { type: "button" } });
  const summary = el("p", { className: "sheet-summary", attrs: { "aria-live": "polite" } });

  const inner = el("div", { className: "sheet-inner" }, [
    el("header", { className: "sheet-head" }, [
      el("h2", { text: "Filters", attrs: { id: "filter-title" } }),
      closeButton,
    ]),
    el("div", { className: "sheet-body" }, [
      chipSection("Playing style", options.styles, "styles", true),
      chipSection("Hand", options.hands, "hands"),
      chipSection("Grip", options.grips, "grips"),
      ageSection,
      matchesSection,
      chipSection("Continent", options.continents, "continents"),
      orgSection,
    ]),
    el("footer", { className: "sheet-foot" }, [
      summary,
      el("div", { className: "sheet-actions" }, [clearButton, doneButton]),
    ]),
  ]);
  const dialog = el("dialog", { className: "filter-sheet", attrs: { "aria-labelledby": "filter-title" } }, [inner]);
  document.body.append(dialog);
  const morph = morphDialog(dialog, inner, () => phone.matches);

  const close = (): void => morph.close();
  closeButton.addEventListener("click", close);
  doneButton.addEventListener("click", close);
  // A click on the dimmed page around the sheet lands on the dialog itself.
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) close();
  });
  let button: HTMLElement | null = null;
  dialog.addEventListener("close", () => {
    button?.setAttribute("aria-expanded", "false");
  });
  clearButton.addEventListener("click", () => {
    Object.assign(filters, noFilters());
    orgSearch.value = "";
    orgSearch.dispatchEvent(new Event("input"));
    changed();
  });

  return {
    toggle: (origin) => {
      if (dialog.open) {
        close();
        return;
      }
      syncAll();
      button = origin;
      button.setAttribute("aria-expanded", "true");
      doneButton.textContent = phone.matches ? "Show results" : "Close";
      morph.open(origin);
    },
    sync: syncAll,
    setSummary: (text) => {
      summary.textContent = text;
    },
  };
}
