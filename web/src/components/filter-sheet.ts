// The filter menu. It grows out of the Filters button (src/components/morph.ts), and
// every tap applies at once, so the boards update while you choose.
//
// Computer and tablet: a panel that floats over the right side of the page.
// It does not block the page, so it can stay open while you scroll and open
// players. Nothing behind it moves, even where the panel covers it.
// Phone: a sheet at the bottom that covers the page, as there is no room
// for both.
//
// It edits the Filters object it is given and then calls onChange(). On a phone it also has
// some of the controls of the page at its top (scoreboard.ts). filterButton() makes the button.
//
// Used by Ratings, and by every list with players (player-filter.ts).

import type { LeaderboardData, Player } from "@/data/types";
import { el, svgIcon } from "@/lib/dom";
import { formatWhole, plainText, titleCase } from "@/lib/format";
import { type Filters, noFilters } from "@/stats/player-filters";
import { DEFAULT_MIN_MATCHES, isActive } from "@/stats/players";
import type { Snapshot } from "@/stats/snapshot";
import { morphDialog } from "./morph";
import { styleIcon } from "./player-ui";
import { asSheet, closeButton } from "./sheet";
import { topEnd } from "./top-end";
import "./filter-sheet.css";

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
  /** The ends of the minimum rating slider. The low one means "any". */
  ratingLow: number;
  ratingHigh: number;
  matchesHigh: number;
  /** The ends of the ± slider. The high one means "any". */
  rdLow: number;
  rdHigh: number;
}

// The same width as the phone breakpoint in filter-sheet.css.
export const phone = (): MediaQueryList => matchMedia("(max-width: 600px)");

/** Steps of the rating and ± sliders. */
const RATING_STEP = 50;
const RD_STEP = 5;
const roundUp = (rd: number): number => Math.ceil(rd / RD_STEP) * RD_STEP;
const roundRatingDown = (rating: number): number => Math.floor(rating / RATING_STEP) * RATING_STEP;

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

function countPerOrg(players: readonly Player[]): Map<string, number> {
  const counts = new Map<string, number>();
  for (const { org } of players) if (org) counts.set(org, (counts.get(org) ?? 0) + 1);
  return counts;
}

export function filterOptions({ men, women }: LeaderboardData): FilterOptions {
  const players = [...men.players, ...women.players];
  /** Who is on the lists when no filter is on. */
  const usual = [men, women].flatMap((board) =>
    board.players.filter((p) => p.matches >= DEFAULT_MIN_MATCHES && isActive(p, board.latest_match_date)),
  );
  // Only of them: someone with a few matches long ago has ±350, and the slider would be mostly empty.
  const rds = usual.map((p) => p.rd);
  const ratings = usual.map((p) => p.rating);
  const usualCounts = countPerOrg(usual);
  const orgs = new Map<string, OrgChoice>();
  for (const p of players) {
    if (!p.org || orgs.has(p.org)) continue;
    const count = usualCounts.get(p.org) ?? 0;
    orgs.set(p.org, { value: p.org, label: titleCase(p.country), count, flagUrl: p.flag_url });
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
    ratingLow: roundRatingDown(Math.min(...ratings)),
    ratingHigh: roundRatingDown(Math.max(...ratings)),
    // A slider up to the busiest player would make the useful low end tiny.
    matchesHigh: 150,
    rdLow: roundUp(Math.min(...rds)),
    rdHigh: roundUp(Math.max(...rds)),
  };
}

export interface FilterSheet {
  /** A place above the filters, for controls that are on the page on a computer. */
  top: HTMLElement;
  /** Open the menu, growing out of origin (the Filters button), or close it if open. */
  toggle: (origin: HTMLElement) => void;
  /** Close the menu if it is open. */
  close: () => void;
  /** Show the filters as they are now, after a change outside the menu. */
  sync: () => void;
  /** Turn every filter off. */
  clear: () => void;
  /** Another month, or today: only today has ages. */
  setSnapshot: (now: Snapshot) => void;
  /** The players to count per country: everyone the other choices would show. */
  setCounts: (players: readonly Player[]) => void;
  /** Update the "Showing ..." line at the bottom. */
  setSummary: (text: string) => void;
}

const FILTER_SVG =
  '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h10M18 7h2M4 17h4M12 17h8"/>' +
  '<circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/></svg>';

export interface FilterButton {
  button: HTMLButtonElement;
  /** How many filters are on, for the badge. */
  setCount: (on: number) => void;
}

/** "Filters" with a badge that shows how many are on. */
export function filterButton(onOpen: (button: HTMLButtonElement) => void): FilterButton {
  const badge = el("span", { className: "filter-badge" });
  const button = el(
    "button",
    { className: "filter-btn", attrs: { type: "button", "aria-haspopup": "dialog", "aria-expanded": "false" } },
    [svgIcon("filter-icon", FILTER_SVG), el("span", { text: "Filters" }), badge],
  );
  button.addEventListener("click", () => onOpen(button));
  return {
    button,
    setCount(on) {
      badge.textContent = on > 0 ? String(on) : "";
      badge.hidden = on === 0;
      button.setAttribute("aria-label", on > 0 ? `Filters, ${on} on` : "Filters");
    },
  };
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

/** usualMin: the fewest matches that the page starts with, for "Clear all". */
export function createFilterSheet(
  options: FilterOptions,
  filters: Filters,
  onChange: () => void,
  usualMin = DEFAULT_MIN_MATCHES,
): FilterSheet {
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
    ageLowInput.setAttribute("aria-valuetext", filters.ageMin === null ? `Any (${low})` : `${low} years`);
    ageHighInput.setAttribute("aria-valuetext", filters.ageMax === null ? `Any (${high})` : `${high} years`);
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

  // ---------- Sliders with one handle ----------
  const sliderSection = (
    title: string,
    label: string,
    { min, max, step }: { min: number; max: number; step: number },
    /** Where the handle is, and what is chosen in words. */
    now: () => { value: number; text: string },
    pick: (value: number) => void,
    help?: string,
  ): HTMLElement => {
    const input = el("input", {
      attrs: { type: "range", min: String(min), max: String(max), step: String(step), "aria-label": label },
    });
    const fill = el("div", { className: "range-fill" });
    const words = el("span", { className: "f-value" });
    input.addEventListener("input", () => {
      pick(Number(input.value));
      changed();
    });
    syncs.push(() => {
      const { value, text } = now();
      const clamped = Math.min(Math.max(value, min), max);
      input.value = String(clamped);
      input.setAttribute("aria-valuetext", text);
      fill.style.left = "0%";
      fill.style.right = `${100 - ((clamped - min) / (max - min || 1)) * 100}%`;
      words.textContent = text;
    });
    return group(
      title,
      words,
      el("div", { className: "single-range" }, [el("div", { className: "range-track" }, [fill]), input]),
      help ? el("p", { className: "f-help", text: help }) : null,
    );
  };
  const ratingSection = sliderSection(
    "Minimum rating",
    "Minimum match-rating",
    { min: options.ratingLow, max: options.ratingHigh, step: RATING_STEP },
    () => ({
      value: filters.minRating ?? options.ratingLow,
      text: filters.minRating === null ? "Any" : `${formatWhole(filters.minRating)}+`,
    }),
    (value) => {
      // At the low end it is off, so players below the active floor still show.
      filters.minRating = value <= options.ratingLow ? null : value;
    },
    "Based on match-rating.",
  );
  const matchesSection = sliderSection(
    "Matches played",
    "Fewest matches played",
    { min: 1, max: options.matchesHigh, step: 1 },
    () => ({
      value: filters.minMatches,
      text: filters.minMatches <= 1 ? "Any (1+)" : `At least ${filters.minMatches}`,
    }),
    (value) => {
      filters.minMatches = value;
    },
  );
  const rdSection = sliderSection(
    "How sure the rating is",
    "Highest ± of the rating",
    { min: options.rdLow, max: options.rdHigh, step: RD_STEP },
    () => ({
      value: filters.maxRd ?? options.rdHigh,
      text: filters.maxRd === null ? "Any" : `± ${filters.maxRd} or less`,
    }),
    (value) => {
      // At the far end it is off: someone who just started can have a higher ± than that.
      filters.maxRd = value >= options.rdHigh ? null : value;
    },
    "A lower ± means a surer rating.",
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
    const count = el("span", { className: "org-count", text: String(org.count) });
    const row = el("label", { className: "org-row" }, [
      box,
      flagImg,
      el("span", { className: "org-name", text: org.label }),
      count,
    ]);
    const haystack = plainText(`${org.label} ${org.value}`);
    return { row, box, count, org, haystack };
  });
  const orgEmpty = el("p", { className: "no-match", text: "No matching countries.", attrs: { role: "status" } });
  orgEmpty.hidden = true;
  const orgList = el(
    "div",
    { className: "org-list" },
    orgRows.map((r) => r.row),
  );
  orgSearch.addEventListener("input", () => {
    const query = plainText(orgSearch.value.trim());
    let visible = 0;
    for (const r of orgRows) {
      const hidden = query !== "" && !r.haystack.includes(query);
      r.row.hidden = hidden;
      if (!hidden) visible += 1;
    }
    orgEmpty.hidden = visible > 0;
  });
  const orgPicked = el("span", { className: "f-value" });
  syncs.push(() => {
    for (const r of orgRows) r.box.checked = filters.orgs.includes(r.org.value);
    orgPicked.textContent = filters.orgs.length > 0 ? `${filters.orgs.length} picked` : "Any country";
  });
  const orgSection = group("Country", orgPicked, orgSearch, orgList, orgEmpty);

  // ---------- Sheet ----------
  const cross = closeButton("sheet-close", "Close filters");
  const clearButton = el("button", { className: "sheet-clear", text: "Clear all", attrs: { type: "button" } });
  const doneButton = el("button", { className: "sheet-done", text: "Show results", attrs: { type: "button" } });
  const summary = el("p", { className: "sheet-summary", attrs: { "aria-live": "polite" } });

  const top = el("section", { className: "f-group sheet-view" });
  const inner = el("div", { className: "sheet-inner" }, [
    el("header", { className: "sheet-head" }, [el("h2", { text: "Filters", attrs: { id: "filter-title" } }), cross]),
    el("div", { className: "sheet-body" }, [
      top,
      chipSection("Playing style", options.styles, "styles", true),
      chipSection("Hand", options.hands, "hands"),
      chipSection("Grip", options.grips, "grips"),
      ageSection,
      ratingSection,
      matchesSection,
      rdSection,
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
  const morph = morphDialog(dialog, inner, () => phone().matches);

  const close = (): void => morph.close();
  asSheet(dialog, inner, cross, morph);
  doneButton.addEventListener("click", close);
  let button: HTMLElement | null = null;
  // On a tablet the first row of the bar and the small tabs scroll away. The panel starts where the rest ends now.
  const underBar = (): void => {
    dialog.style.setProperty("--panel-top", `${topEnd()}px`);
  };
  dialog.addEventListener("close", () => {
    button?.setAttribute("aria-expanded", "false");
    for (const event of ["scroll", "resize"]) window.removeEventListener(event, underBar);
    // Restore focus across browsers (including non-modal close on Safari) without stealing focus from outside clicks.
    const active = document.activeElement;
    if ((active === document.body || active === null || dialog.contains(active)) && button?.checkVisibility()) {
      button.focus({ preventScroll: true });
    }
  });
  const clear = (): void => {
    Object.assign(filters, noFilters(usualMin));
    orgSearch.value = "";
    orgSearch.dispatchEvent(new Event("input"));
    changed();
  };
  clearButton.addEventListener("click", clear);

  return {
    top,
    close,
    toggle: (origin) => {
      if (dialog.open) {
        close();
        return;
      }
      syncAll();
      button = origin;
      button.setAttribute("aria-expanded", "true");
      doneButton.textContent = phone().matches ? "Show results" : "Close";
      underBar();
      for (const event of ["scroll", "resize"]) window.addEventListener(event, underBar, { passive: true });
      morph.open(origin);
    },
    sync: syncAll,
    clear,
    setSnapshot: ({ past }) => {
      ageSection.hidden = past !== null;
    },
    setCounts: (players) => {
      const counts = countPerOrg(players);
      for (const { org, count } of orgRows) count.textContent = String(counts.get(org.value) ?? 0);
    },
    setSummary: (text) => {
      summary.textContent = text;
    },
  };
}
