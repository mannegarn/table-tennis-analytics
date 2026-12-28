// The title on the table and the line below it: what is on the lists, and from when.
//
// Both keep the room of their longest text, so the lists below never move when you go to
// another month. The longest texts are drawn unseen in the same place (months.css).
// A phone gets a shorter text, so the first players are on the first screen.

import type { LeaderboardData } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDate, formatLongDate, formatLongMonth } from "@/lib/format";
import { aboutUrl } from "@/lib/links";
import type { PastMonth, Snapshot } from "@/stats/snapshot";

/** No month has a longer name, so no other month takes more room. */
const LONGEST: PastMonth = { month: "2022-09", end: "2022-09-30" };

/** country: its name when exactly one is chosen. A country link opens the page that way. */
export function titleText(country: string | null, past: PastMonth | null): string {
  const when = past ? ` in ${formatLongMonth(past.month)}` : "";
  if (country) return `Players from ${country}${when}`;
  return past ? `Ratings${when}` : "Table tennis player ratings";
}

/** For someone who has never been here: what the numbers are, and what they are not. */
export function leadText(latest: string | null, past: PastMonth | null): string {
  const apart = "Men and women are rated separately.";
  if (past) return `As they stood on ${formatLongDate(past.end)}, from matches up to then. ${apart}`;
  const upTo = latest ? ` up to ${formatLongDate(latest)}` : "";
  return `Our own ratings, not the official world ranking, from singles matches${upTo}. ${apart}`;
}

/** On a phone. It shows one list at a time, so there is nothing to say about the two. */
export function shortLead(latest: string | null, past: PastMonth | null): string {
  if (past) return `As they stood on ${formatLongDate(past.end)}.`;
  return `Our own ratings, not the official ranking${latest ? `. Matches up to ${formatDate(latest)}` : ""}.`;
}

const HOW = "How it works";

export interface Heading {
  title: HTMLElement;
  lead: HTMLElement;
  update: (country: string | null, now: Snapshot) => void;
}

export function createHeading(today: LeaderboardData, phone: MediaQueryList): Heading {
  const latest =
    [today.men.latest_match_date, today.women.latest_match_date]
      .filter((d) => d !== null)
      .sort()
      .at(-1) ?? null;
  const titleNow = el("span");
  const words = document.createTextNode("");
  const leadNow = el("span", {}, [words, el("a", { text: HOW, attrs: { href: aboutUrl() } })]);
  const title = el("h1", {}, [titleNow]);
  const lead = el("p", { className: "lead" }, [leadNow]);
  let drawLead = (): void => {};
  phone.addEventListener("change", () => drawLead());
  return {
    title,
    lead,
    update(country, { past }) {
      titleNow.textContent = titleText(country, past);
      const titles = [titleText(country, null), titleText(country, LONGEST)];
      title.dataset.room = titles.sort((a, b) => b.length - a.length)[0];
      drawLead = () => {
        const text = (when: PastMonth | null): string => `${(phone.matches ? shortLead : leadText)(latest, when)} `;
        words.data = text(past);
        lead.dataset.room = text(null) + HOW;
        lead.dataset.roomPast = text(LONGEST) + HOW;
      };
      drawLead();
    },
  };
}
