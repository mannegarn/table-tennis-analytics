// Parts of a table or list of leagues and events: a name with its flag, links to the pages of
// the events, and the numbers of matches. Used by About > Data and the Events page.

import { el } from "@/lib/dom";
import { formatWhole } from "@/lib/format";
import { eventUrl } from "@/lib/links";
import type { Listing } from "@/stats/events-view";
import { leagueFlag } from "./player-ui";
import { thinLink } from "./thin-link";
import "./event-table.css";

/**
 * Flag, name and small text of a league or an event. flag: a flagcdn code, null for a globe,
 * "" for nothing. name and about can be links.
 */
export function nameCell(flag: string | null, name: string | Node, about: string | Node): HTMLElement {
  const picture = leagueFlag(flag, 32) ?? el("span");
  const [title, small] = [el("b"), el("small")];
  title.append(name);
  small.append(about);
  return el("th", { attrs: { scope: "row", role: "rowheader" } }, [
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
    el("td", { className, text: n === 0 ? "–" : formatWhole(n), attrs: { role: "cell", "data-label": label } });
  return [cell("Men", men), cell("Women", women), cell("Total", men + women, "num total")];
}

/** "WTT Grand Smash · Singapore": what the name of an event leaves out. */
export function aboutListing({ name, competition, place }: Listing): string {
  // Most names already say the competition, such as "WTT Feeder Gdansk 2026".
  return [name.includes(competition) ? "" : competition, place].filter(Boolean).join(" · ");
}
