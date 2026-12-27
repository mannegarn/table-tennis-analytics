// Small parts used in more than one section of the About page.

import { countryFlag } from "@/components/player-ui";
import { thinLink } from "@/components/thin-link";
import { el, svgIcon } from "@/lib/dom";
import { formatWhole } from "@/lib/format";
import { eventUrl } from "@/lib/links";
import type { Listing } from "./events-view";

const GLOBE_SVG =
  '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/>' +
  '<path d="M3 12h18M12 3c3 2.6 4.2 5.6 4.2 9s-1.2 6.4-4.2 9c-3-2.6-4.2-5.6-4.2-9s1.2-6.4 4.2-9z"/></svg>';

/** A section with a title. A link can jump to it (#id). */
export function section(id: string, title: string, children: (Node | null)[]): HTMLElement {
  return el("section", { className: "about-section", attrs: { id } }, [el("h2", { text: title }), ...children]);
}

/** One point of an explanation: a short title and the text. */
export function point(title: string, text: string): HTMLElement {
  return el("li", {}, [el("h3", { text: title }), el("p", { text })]);
}

/**
 * Flag, name and small text of a league or an event. flag: a flagcdn code, null for a globe,
 * "" for nothing. name and about can be links.
 */
export function nameCell(flag: string | null, name: string | Node, about: string | Node): HTMLElement {
  const picture = flag === null ? svgIcon("flag-globe", GLOBE_SVG) : flag === "" ? el("span") : countryFlag(flag, 32);
  const [title, small] = [el("b"), el("small")];
  title.append(name);
  small.append(about);
  return el("th", { attrs: { scope: "row" } }, [
    el("span", { className: "league-name" }, [
      picture,
      el("span", { className: "league-text" }, [title, about ? small : null]),
    ]),
  ]);
}

/** The name of an event or season, as a link to its page. With two events behind it, only the name. */
export function eventName({ name, events: [event, ...more] }: Listing): string | Node {
  return event && more.length === 0 ? thinLink(name, eventUrl(event.event_sk)) : name;
}

/** Links to both events of a line that has two: the men's and the women's. Else nothing. */
export function genderLinks({ name, events }: Listing): string | Node {
  if (events.length < 2) return "";
  return el(
    "span",
    { className: "gender-links" },
    events.map(({ event_sk, label }) => thinLink(label, eventUrl(event_sk), `${name}, ${label}`)),
  );
}

/** Three cells with the number of matches. On a phone the label shows in the cell. */
export function matchCells(men: number, women: number): HTMLElement[] {
  const cell = (label: string, n: number, className = "num"): HTMLElement =>
    el("td", { className, text: n === 0 ? "–" : formatWhole(n), attrs: { "data-label": label } });
  return [cell("Men", men), cell("Women", women), cell("Total", men + women, "num total")];
}
