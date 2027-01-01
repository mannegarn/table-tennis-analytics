// The small print of a list: what is counted, and what a line opens. Lists go on for as long as you
// scroll, so nobody would find it below them. It opens from the "i" beside how many lines there are.
// It is a popover of the browser: a tap beside it or Escape closes it. Below it is a link to the part of
// "How the ratings work" that explains the list, and that page has a way back (way-back.ts).

import { el, svgIcon } from "@/lib/dom";
import { howItWorksUrl } from "@/lib/links";
import { RATING_PARTS, type RatingPart } from "@/stats/rating-parts";
import { infoHint } from "./info-panel";
import "./list-info.css";

const INFO_SVG =
  '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 7.5v.5"/></svg>';

export interface ListInfo {
  /** What opens. It can stand anywhere on the page. */
  element: HTMLElement;
  /** A new button for it: the men and the women each have one in their heading. */
  button: () => HTMLButtonElement;
  /** What it says. Without anything to say there is no button. */
  fill: (parts: readonly (string | Node | null)[], explained: RatingPart) => void;
}

function explainLink(part: RatingPart): HTMLElement {
  const words = `How the ratings work: ${RATING_PARTS[part]}`;
  return el("p", { className: "list-info-more" }, [el("a", { text: words, attrs: { href: howItWorksUrl(part) } })]);
}

export function listInfo(): ListInfo {
  const element = el("div", {
    className: "list-info",
    attrs: { popover: "auto", role: "note", "aria-label": "About this list" },
  });
  const close = el("button", {
    className: "list-info-close",
    text: "×",
    attrs: { type: "button", "aria-label": "Close" },
  });
  close.popoverTargetElement = element;
  close.popoverTargetAction = "hide";
  const buttons: HTMLButtonElement[] = [];
  // The way back finds the page as it was left, which was with this open.
  addEventListener("pageshow", ({ persisted }) => {
    if (persisted && element.matches(":popover-open")) element.hidePopover();
  });
  return {
    element,
    button() {
      const button = el(
        "button",
        { className: "info-btn", attrs: { type: "button", "aria-label": "About this list" } },
        [svgIcon("info-icon", INFO_SVG)],
      );
      button.popoverTargetElement = element;
      buttons.push(button);
      return button;
    },
    fill(parts, explained) {
      const lines = parts.flatMap((part) => (typeof part === "string" ? infoHint(part) : (part ?? [])));
      element.replaceChildren(close, ...lines, explainLink(explained));
      for (const button of buttons) button.hidden = lines.length === 0;
    },
  };
}
