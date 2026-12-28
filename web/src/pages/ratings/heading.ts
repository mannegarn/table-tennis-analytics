// The title on the table and the line below it: what is on the lists, and from when.
//
// Both keep the room of their longest text, so the lists below never move when you go to
// another month. The longest texts are drawn unseen in the same place (months.css).
// A phone gets one short line, so the first players are on the first screen.

import type { LeaderboardData } from "@/data/types";
import { el } from "@/lib/dom";
import { formatLongDate, formatLongMonth } from "@/lib/format";
import { INACTIVE_DAYS } from "@/stats/players";
import type { PastMonth, Snapshot } from "@/stats/snapshot";
import type { ViewState } from "./view/board-view";

/** No month has a longer name, so no other month takes more room. */
const LONGEST: PastMonth = { month: "2022-09", end: "2022-09-30" };

/** country: its name when exactly one is chosen. A country link opens the page that way. */
export function titleText(country: string | null, past: PastMonth | null): string {
  const when = past ? ` in ${formatLongMonth(past.month)}` : "";
  if (country) return `Players from ${country}${when}`;
  return past ? `Ratings${when}` : "Table tennis player ratings";
}

/** "Active" is explained here, so the switch can say just "Show inactive". */
export function leadText(
  { filters, hideInactive }: Pick<ViewState, "filters" | "hideInactive">,
  latest: string | null,
  past: PastMonth | null,
): string {
  const upTo = latest ? ` up to ${formatLongDate(latest)}` : "";
  const what = past
    ? `As they stood on ${formatLongDate(past.end)}, from matches up to then.`
    : `Glicko-2 ratings from singles matches${upTo}.`;
  const who = filters.minMatches <= 1 ? "All rated players" : `Players with ${filters.minMatches} or more matches`;
  const active = hideInactive ? `, the last one within ${INACTIVE_DAYS} days` : "";
  return `${what} ${who}${active}.`;
}

/** On a phone. Who is on the lists is in the filter menu there. */
export function shortLead(latest: string | null, past: PastMonth | null): string {
  if (past) return `As they stood on ${formatLongDate(past.end)}.`;
  return latest ? `Singles matches up to ${formatLongDate(latest)}.` : "From singles matches.";
}

export interface Heading {
  title: HTMLElement;
  lead: HTMLElement;
  update: (view: ViewState, country: string | null, now: Snapshot) => void;
}

export function createHeading(today: LeaderboardData, phone: MediaQueryList): Heading {
  const latest =
    [today.men.latest_match_date, today.women.latest_match_date]
      .filter((d) => d !== null)
      .sort()
      .at(-1) ?? null;
  const titleNow = el("span");
  const leadNow = el("span");
  const title = el("h1", {}, [titleNow]);
  const lead = el("p", { className: "lead" }, [leadNow]);
  let drawLead = (): void => {};
  phone.addEventListener("change", () => drawLead());
  return {
    title,
    lead,
    update(view, country, { past }) {
      titleNow.textContent = titleText(country, past);
      const titles = [titleText(country, null), titleText(country, LONGEST)];
      title.dataset.room = titles.sort((a, b) => b.length - a.length)[0];
      drawLead = () => {
        const text = (when: PastMonth | null): string =>
          phone.matches ? shortLead(latest, when) : leadText(view, latest, when);
        leadNow.textContent = text(past);
        lead.dataset.room = text(null);
        lead.dataset.roomPast = text(LONGEST);
      };
      drawLead();
    },
  };
}
