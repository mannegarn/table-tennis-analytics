// The title in the header and the line below it: what is on the lists, and from when.
//
// Both keep the room of their longest text, so the lists below never move when you go to
// another month. The longest texts are drawn unseen in the same place (months.css).
// A phone gets shorter lines, so the first players are on the first screen.

import type { LeaderboardData } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatDate, formatLongDate, formatLongMonth } from "@/lib/format";
import { howItWorksUrl } from "@/lib/links";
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

/** The text starts with these words. They are the link to how the ratings work. */
const GLICKO = "Glicko-2 ratings";

/**
 * What comes after GLICKO, on two lines: from when the ratings are, and who is on the lists.
 * "Active" is explained here, so the switch can say just "Show inactive".
 */
export function leadText(
  { filters, hideInactive }: Pick<ViewState, "filters" | "hideInactive">,
  latest: string | null,
  past: PastMonth | null,
  short: boolean,
): string {
  const day = past?.end ?? latest;
  // The date stays in one piece when the line is too long.
  const upTo = day ? ` up to ${(short ? formatDate(day) : formatLongDate(day)).replaceAll(" ", "\u00a0")}` : "";
  const active = `${short ? "" : "players "}active ${past ? "in the year before" : "in the last year"}`;
  return [
    `${short ? ", singles" : " from singles matches"}${upTo}`,
    `Min ${countOf(filters.minMatches, "match", "matches")} | ${hideInactive ? active : "all players"}`,
  ].join("\n");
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
  const words = document.createTextNode("");
  const link = el("a", { text: GLICKO, attrs: { href: howItWorksUrl(), title: "How the ratings work" } });
  const leadNow = el("span", {}, [link, words]);
  const title = el("h1", {}, [titleNow]);
  const lead = el("p", { className: "lead" }, [leadNow]);
  let drawLead = (): void => {};
  phone.addEventListener("change", () => drawLead());
  return {
    title,
    lead,
    update(view, country, { past }) {
      titleNow.textContent = titleText(country, past);
      // Both, as the one with more letters is not always the wider one.
      title.dataset.room = titleText(country, null);
      title.dataset.roomPast = titleText(country, LONGEST);
      drawLead = () => {
        const text = (when: PastMonth | null): string => leadText(view, latest, when, phone.matches);
        words.data = text(past);
        lead.dataset.room = GLICKO + text(null);
        lead.dataset.roomPast = GLICKO + text(LONGEST);
      };
      drawLead();
    },
  };
}
