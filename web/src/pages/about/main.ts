// "Project" of About: what the site is, in numbers, and how it is built (built.ts). The other pages of About are how-it-works/ and
// coverage/, and the menu with all three is in components/about-pane.ts.
//
// All numbers come from about.json.

import "@/styles/index.css";
import { startPage } from "@/components/page";
import { loadAbout } from "@/data/load";
import type { AboutData, Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { formatWhole } from "@/lib/format";
import { type Listing, listEvents } from "@/stats/events-view";
import { howItIsBuilt, intro } from "./built";
import "./about.css";

function hero(data: AboutData, list: Listing[]): HTMLElement {
  /** The total, with the men and the women under it. An event can have both, so those two can add up to more. */
  const tile = (label: string, total: number, men: number, women: number): HTMLElement =>
    el("div", { className: "score-tile" }, [
      el("span", { text: label }),
      el("strong", { className: "num", text: formatWhole(total) }),
      ...[`${formatWhole(men)} men`, `${formatWhole(women)} women`].map((text) =>
        el("small", { className: "num", text }),
      ),
    ]);
  const matches = (gender: Gender): number => data.events.reduce((total, event) => total + event[gender], 0);
  const listings = (gender: Gender): number => list.filter((item) => item[gender] > 0).length;
  const { men, women } = data.rated_players;
  const years = data.events.map((e) => e.start.slice(0, 4)).sort();
  return el("section", { className: "page-head" }, [
    el("h1", { text: "About PingPongStats" }),
    el("p", { className: "lead", text: `Senior singles from ${years[0] ?? ""} to ${years.at(-1) ?? ""}.` }),
    el("div", { className: "controls about-score" }, [
      tile("Rated matches", matches("men") + matches("women"), matches("men"), matches("women")),
      tile("Rated players", men + women, men, women),
      tile("Events and seasons", list.length, listings("men"), listings("women")),
    ]),
  ]);
}

/** Where the parts are that were on this page before it had pages beside it. */
const MOVED: Record<string, string> = {
  "#ratings": "how-it-works",
  "#plus-minus": "how-it-works",
  "#accuracy": "how-it-works",
  "#covered": "coverage",
  "#events": "events",
};
/** The list of events had its choices in the address. */
const LIST_CHOICES = ["q", "type", "league", "in", "order"];
const query = new URLSearchParams(location.search);
const { hash } = location;
const moved = LIST_CHOICES.some((name) => query.has(name)) ? "events" : MOVED[hash];

if (moved) {
  location.replace(`${import.meta.env.BASE_URL}${moved}${moved === "events" ? location.search : hash}`);
} else {
  startPage({
    loading: "Loading…",
    load: loadAbout,
    show: (app, data) => app.replaceChildren(hero(data, listEvents(data.events)), intro(), howItIsBuilt()),
  });
}
