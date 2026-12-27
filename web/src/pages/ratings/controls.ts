// The controls on the purple table: how many, sort, details, inactive and filters.
// Each one changes the view it is given and then calls onChange().

import { choiceGroup } from "@/components/choice-group";
import { flag } from "@/components/player-ui";
import { fadeWhileMore } from "@/components/scroll-row";
import { slidingPill } from "@/components/sliding-pill";
import { el, svgIcon } from "@/lib/dom";
import { capitalise } from "@/lib/format";
import { activeFilterCount, LIMITS, SORT_KEYS, SORTS, type ViewState } from "./board-view";
import type { OrgChoice } from "./filter-sheet";

/** A small label in front of a control group, e.g. "Sort". */
function labelled(text: string, control: HTMLElement): HTMLElement {
  fadeWhileMore(control);
  return el("div", { className: "control-row" }, [
    el("span", { className: "control-label", text, attrs: { "aria-hidden": "true" } }),
    control,
  ]);
}

export function limitControl(view: ViewState, onChange: () => void): HTMLElement {
  const choices = LIMITS.map((value) => ({ value, label: value === "all" ? "All" : String(value) }));
  const group = choiceGroup("Top how many players", choices, view.limit, (limit) => {
    view.limit = limit;
    onChange();
  });
  return labelled("Top", group.element);
}

/**
 * Sort buttons. Tapping the chosen sort again flips its order; an arrow on
 * the chosen button shows which way it runs.
 */
export function sortControl(view: ViewState, onChange: () => void): HTMLElement {
  const arrow = el("span", { className: "sort-dir", attrs: { "aria-hidden": "true" } });
  const entries = SORT_KEYS.map((key) => {
    const { label } = SORTS[key];
    const button = el("button", { text: label, attrs: { type: "button" } });
    button.addEventListener("click", () => {
      if (view.sort === key) {
        view.dir = view.dir === "asc" ? "desc" : "asc";
      } else {
        view.sort = key;
        view.dir = SORTS[key].first;
      }
      show();
      onChange();
    });
    return { key, label, button };
  });

  const show = (): void => {
    for (const { key, label, button } of entries) {
      const chosen = key === view.sort;
      const order = SORTS[key][chosen ? view.dir : SORTS[key].first];
      button.setAttribute("aria-pressed", String(chosen));
      button.setAttribute("aria-label", `Sort by ${label}, ${order}`);
      button.title = chosen ? `${capitalise(order)}. Tap again to flip.` : `Sort ${order}`;
      if (chosen) {
        // ↓ = high to low, ↑ = low to high.
        arrow.textContent = view.dir === "desc" ? "↓" : "↑";
        button.append(arrow);
      }
    }
  };
  show();

  const group = el(
    "div",
    { className: "seg", attrs: { role: "group", "aria-label": "Sort players" } },
    entries.map((e) => e.button),
  );
  slidingPill(group);
  return labelled("Sort", group);
}

// ---------- Filters ----------

const FILTER_SVG =
  '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h10M18 7h2M4 17h4M12 17h8"/>' +
  '<circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/></svg>';

/** "Filters" button with a badge showing how many filters are on. */
export function filterButton(
  view: ViewState,
  onOpen: (button: HTMLButtonElement) => void,
): {
  button: HTMLButtonElement;
  update: () => void;
} {
  const badge = el("span", { className: "filter-badge" });
  const button = el(
    "button",
    { className: "filter-btn", attrs: { type: "button", "aria-haspopup": "dialog", "aria-expanded": "false" } },
    [svgIcon("filter-icon", FILTER_SVG), el("span", { text: "Filters" }), badge],
  );
  button.addEventListener("click", () => onOpen(button));
  const update = (): void => {
    const count = activeFilterCount(view.filters);
    badge.textContent = count > 0 ? String(count) : "";
    badge.hidden = count === 0;
    button.setAttribute("aria-label", count > 0 ? `Filters, ${count} on` : "Filters");
  };
  return { button, update };
}

/** The chosen country beside the Filters button, "China ×". A tap shows every country again. */
export function countryChip(
  view: ViewState,
  orgs: OrgChoice[],
  onClear: () => void,
): { element: HTMLElement; update: () => void } {
  const element = el("span", { className: "country-chip" });
  const update = (): void => {
    const [picked, ...others] = orgs.filter((org) => view.filters.orgs.includes(org.value));
    if (!picked) {
      element.replaceChildren();
      return;
    }
    const name = others.length > 0 ? `${others.length + 1} countries` : picked.label;
    const button = el(
      "button",
      { className: "filter-btn", attrs: { type: "button", "aria-label": `Remove ${name}` } },
      [
        others.length > 0 ? null : flag({ flag_url: picked.flagUrl }),
        el("span", { className: "country-chip-name", text: name }),
        el("span", { className: "country-chip-x", text: "×", attrs: { "aria-hidden": "true" } }),
      ],
    );
    button.addEventListener("click", onClear);
    element.replaceChildren(button);
  };
  return { element, update };
}

// ---------- Switches ----------

/** An on/off switch with a label. onChange gets the new value. */
function switchControl(label: string, checked: boolean, onChange: (on: boolean) => void): HTMLElement {
  const input = el("input", { attrs: { type: "checkbox", role: "switch" } });
  input.checked = checked;
  input.addEventListener("change", () => onChange(input.checked));
  return el("label", { className: "switch" }, [
    input,
    el("span", { className: "switch-track", attrs: { "aria-hidden": "true" } }),
    el("span", { text: label }),
  ]);
}

/** Off by default: inactive players are left out unless you ask for them. The line under the title says who that is. */
export function inactiveControl(view: ViewState, onChange: () => void): HTMLElement {
  return switchControl("Show inactive", !view.hideInactive, (on) => {
    view.hideInactive = !on;
    onChange();
  });
}

// Details on or off is a personal choice, like the theme, so it is kept in
// this browser rather than in the address bar.
const DETAILS_KEY = "pps-details";

function loadDetails(): boolean {
  try {
    return localStorage.getItem(DETAILS_KEY) === "on";
  } catch {
    return false; // Storage can be blocked (private mode).
  }
}

function saveDetails(on: boolean): void {
  try {
    localStorage.setItem(DETAILS_KEY, on ? "on" : "off");
  } catch {
    // Storage can be blocked. The switch still works for this visit.
  }
}

/**
 * Details off: rank, photo, name, style, rating and win %. Details on: also
 * country, age, matches, wins and losses, rating deviation and form.
 */
export function detailsControl(boards: HTMLElement): HTMLElement {
  const show = (on: boolean): void => {
    boards.classList.toggle("compact", !on);
  };
  show(loadDetails());
  return switchControl("Details", loadDetails(), (on) => {
    saveDetails(on);
    show(on);
  });
}
