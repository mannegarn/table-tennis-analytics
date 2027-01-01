// Everything to go through the months: the calendar button in the header, the panel it opens
// (month-panel.ts), and a bar at the bottom of the screen while a past month is shown.
//
// The bar floats, so it moves nothing on the page and is still there far down a list: step
// through the months and watch the list change.

import { errorNotice } from "@/components/notice";
import { el, svgIcon } from "@/lib/dom";
import { formatLongMonth, formatMonth } from "@/lib/format";
import { neighbours } from "@/stats/snapshot";
import { createMonthPanel } from "./month-panel";

const CALENDAR_SVG =
  '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="5.5" width="16" height="14.5" rx="2.5"/>' +
  '<path d="M4 10.5h16M8.5 3.5v4M15.5 3.5v4"/></svg>';

export interface MonthControls {
  /** The calendar button, for beside the Filters button. */
  button: HTMLButtonElement;
  /** The bar and any error, fixed to the bottom of the screen. */
  dock: HTMLElement;
  /** Show this month as the choice, also while it is on its way. Null is today. */
  choose: (month: string | null) => void;
  /** The month did not come. */
  fail: (error: unknown, onRetry: () => void) => void;
  /** Tell a screen reader what the lists show now. */
  announce: (month: string | null) => void;
}

/** onPick gets the month to go to. Null is today. */
export function createMonthControls(
  months: readonly string[],
  onPick: (month: string | null) => void,
  onPanelOpen?: () => void,
): MonthControls {
  const panel = createMonthPanel(
    months,
    onPick,
    () => {
      // Opened from the bar, and Today was picked: the bar is gone, so the focus needs a place.
      if (bar.hidden && document.activeElement === document.body) button.focus({ preventScroll: true });
    },
    onPanelOpen,
  );
  const opensPanel = { type: "button", "aria-haspopup": "dialog", "aria-expanded": "false" };

  const buttonText = el("span", { className: "month-text" });
  const button = el(
    "button",
    {
      className: "filter-btn month-btn",
      attrs: { ...opensPanel, title: "See the ratings at the end of a past month" },
    },
    [svgIcon("filter-icon", CALENDAR_SVG), buttonText],
  );
  button.addEventListener("click", () => panel.toggle(button));

  // ---------- The bar ----------
  let before: string | null = null;
  let after: string | null = null;
  // aria-disabled at the ends, not disabled: that would drop the focus of someone stepping by key.
  const arrow = (text: string, to: () => string | null): HTMLButtonElement => {
    const step = el("button", { className: "month-step", text, attrs: { type: "button" } });
    step.addEventListener("click", () => {
      const month = to();
      if (month !== null) onPick(month);
    });
    return step;
  };
  const back = arrow("‹", () => before);
  const forward = arrow("›", () => after);
  const label = (step: HTMLButtonElement, words: string, month: string | null): void => {
    step.setAttribute("aria-label", month ? `${words} month, ${formatLongMonth(month)}` : `${words} month`);
    step.setAttribute("aria-disabled", String(month === null));
  };
  const monthNow = el("button", { className: "month-now", attrs: opensPanel });
  monthNow.addEventListener("click", () => panel.toggle(monthNow));
  const toToday = el("button", { className: "month-back", text: "Back to today", attrs: { type: "button" } });
  toToday.addEventListener("click", () => onPick(null));
  const bar = el("div", { className: "month-bar", attrs: { role: "group", "aria-label": "Month of the ratings" } }, [
    back,
    monthNow,
    forward,
    toToday,
  ]);

  const errorBox = el("div", { className: "month-error" });
  const live = el("p", { className: "sr-only", attrs: { role: "status" } });
  const dock = el("div", { className: "month-dock" }, [errorBox, bar, live]);

  /** Do something that can take away the button with the focus. It then goes to the month, or to the calendar button. */
  const keepFocus = (change: () => void): void => {
    const had = dock.contains(document.activeElement);
    change();
    const now = document.activeElement;
    if (had && (!dock.contains(now) || bar.hidden)) (bar.hidden ? button : monthNow).focus({ preventScroll: true });
  };

  return {
    button,
    dock,
    choose(month) {
      keepFocus(() => {
        errorBox.replaceChildren();
        bar.hidden = month === null;
      });
      panel.choose(month);
      buttonText.textContent = month ? formatMonth(month) : "Past months";
      if (month) button.setAttribute("aria-label", `${formatMonth(month)}, pick another month`);
      else button.removeAttribute("aria-label");
      if (month === null) return;
      ({ before, after } = neighbours(months, month));
      label(back, "Previous", before);
      label(forward, "Next", after);
      monthNow.textContent = formatMonth(month);
      monthNow.setAttribute("aria-label", `${formatMonth(month)}, pick another month`);
    },
    fail(error, onRetry) {
      const dismiss = el("button", {
        className: "month-dismiss",
        text: "×",
        attrs: { type: "button", "aria-label": "Close this message" },
      });
      dismiss.addEventListener("click", () => keepFocus(() => errorBox.replaceChildren()));
      const note = errorNotice(error, onRetry);
      note.append(dismiss);
      errorBox.replaceChildren(note);
    },
    announce(month) {
      live.textContent = month ? `Ratings at the end of ${formatLongMonth(month)}.` : "Ratings of today.";
    },
  };
}
