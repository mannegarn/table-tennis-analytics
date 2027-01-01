// The panel to pick a month: a row of years, the 12 months of the chosen year, and Today.
// It grows out of the button that opened it (src/components/morph.ts).
//
// Computer and tablet: a small window next to that button. Phone: a sheet at the bottom,
// like the filter menu.

import { choiceGroup } from "@/components/choice-group";
import { morphDialog } from "@/components/morph";
import { asSheet, closeButton } from "@/components/sheet";
import { el } from "@/lib/dom";
import { formatLongMonth, formatMonthName } from "@/lib/format";
import { monthsOfYear, yearsOf } from "@/stats/snapshot";

// The same width as the phone breakpoint in months.css.
const phone = matchMedia("(max-width: 600px)");
/** Between the button and the window. */
const GAP_PX = 10;

export interface MonthPanel {
  /** Open it next to this button, or close it. */
  toggle: (opener: HTMLElement) => void;
  /** Mark this month as the choice. Null is today. */
  choose: (month: string | null) => void;
}

/** months: every month with a file, the oldest first. onPick gets one of them, or null for today. */
export function createMonthPanel(
  months: readonly string[],
  onPick: (month: string | null) => void,
  onClosed: () => void,
  onOpen?: () => void,
): MonthPanel {
  let chosen: string | null = null;
  const years = yearsOf(months);
  const lastYear = years.at(-1) ?? "";
  let year = lastYear;

  const pick = (month: string | null): void => {
    morph.close();
    onPick(month);
  };
  const today = el("button", { className: "month-today", text: "Today", attrs: { type: "button" } });
  today.addEventListener("click", () => pick(null));
  const grid = el("div", { className: "month-grid" });
  const yearRow = choiceGroup(
    "Year",
    years.map((value) => ({ value, label: value })),
    year,
    (value) => {
      year = value;
      drawMonths();
    },
  );

  function drawMonths(): void {
    grid.setAttribute("role", "group");
    grid.setAttribute("aria-label", `Months of ${year}`);
    grid.replaceChildren(
      ...monthsOfYear(year).map((month) => {
        const button = el("button", {
          className: "month-choice",
          text: formatMonthName(month),
          attrs: { type: "button", "aria-label": formatLongMonth(month), "aria-pressed": String(month === chosen) },
        });
        button.disabled = !months.includes(month);
        button.addEventListener("click", () => pick(month));
        return button;
      }),
    );
  }

  const cross = closeButton("sheet-close", "Close months");
  const inner = el("div", { className: "month-inner" }, [
    el("header", { className: "sheet-head" }, [
      el("h2", { text: "Ratings by month", attrs: { id: "month-title" } }),
      cross,
    ]),
    el("div", { className: "month-body" }, [
      el("p", { className: "month-help", text: "The lists as they stood at the end of a month." }),
      yearRow.element,
      grid,
      today,
    ]),
  ]);
  const dialog = el("dialog", { className: "month-sheet", attrs: { "aria-labelledby": "month-title" } }, [inner]);
  document.body.append(dialog);
  const morph = morphDialog(dialog, inner, () => phone.matches);

  let opener: HTMLElement | null = null;
  asSheet(dialog, inner, cross, morph);
  // On a computer the page stays usable, and a click anywhere on it puts the window away. (On a phone the page
  // around the sheet is part of the dialog: morph.ts.)
  document.addEventListener("pointerdown", (event) => {
    if (!dialog.open || !(event.target instanceof Node)) return;
    if (!dialog.contains(event.target) && !opener?.contains(event.target)) morph.close();
  });
  dialog.addEventListener("close", () => {
    opener?.setAttribute("aria-expanded", "false");
    const active = document.activeElement;
    if ((active === document.body || active === null || dialog.contains(active)) && opener?.checkVisibility()) {
      opener.focus({ preventScroll: true });
    }
    onClosed();
  });

  /** Next to the button: under it, or above it when it is low on the screen. */
  function place(button: HTMLElement): void {
    const box = button.getBoundingClientRect();
    const above = box.top > window.innerHeight - box.bottom;
    dialog.style.setProperty("--middle", `${box.left + box.width / 2}px`);
    dialog.style.setProperty("--top", above ? "auto" : `${box.bottom + GAP_PX}px`);
    dialog.style.setProperty("--bottom", above ? `${window.innerHeight - box.top + GAP_PX}px` : "auto");
  }

  const choose = (month: string | null): void => {
    chosen = month;
    today.setAttribute("aria-pressed", String(month === null));
    year = month?.slice(0, 4) ?? lastYear;
    yearRow.choose(year);
    drawMonths();
  };
  choose(null);

  return {
    choose,
    toggle(button) {
      if (dialog.open) {
        morph.close();
        return;
      }
      onOpen?.();
      choose(chosen); // Back to its own year, after looking at another one.
      opener = button;
      button.setAttribute("aria-expanded", "true");
      place(button);
      morph.open(button);
      const now = chosen === null ? today : grid.querySelector<HTMLElement>('[aria-pressed="true"]');
      now?.focus({ preventScroll: true });
    },
  };
}
