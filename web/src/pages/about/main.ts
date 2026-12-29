// About page: how the ratings work, how accurate they are, and the leagues that are covered,
// with a window for the events of each (events-popup.ts).
//
// All numbers come from about.json. League names and flags: src/stats/leagues.ts.

import "@/styles/index.css";
import { startPage } from "@/components/page";
import { loadAbout } from "@/data/load";
import type { AboutData, Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { formatWhole } from "@/lib/format";
import { type Listing, leagueCoverage, listEvents } from "@/stats/events-view";
import { accuracySection } from "./accuracy";
import { coveredSection } from "./coverage";
import { eventsPopup } from "./events-popup";
import { howItWorks } from "./how-it-works";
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

/** The list of events was on this page before it had its own. Its old addresses go there, with the same choices. */
const LIST_CHOICES = ["q", "type", "league", "in", "order"];
const query = new URLSearchParams(location.search);
const isOldList = location.hash === "#events" || LIST_CHOICES.some((name) => query.has(name));

if (isOldList) {
  location.replace(`${import.meta.env.BASE_URL}events${location.search}`);
} else {
  startPage({
    className: "about",
    loading: "Loading…",
    load: loadAbout,
    show: (app, data) => {
      const rows = leagueCoverage(data.events);
      const list = listEvents(data.events);
      const popup = eventsPopup(data, rows, list);
      app.replaceChildren(
        hero(data, list),
        howItWorks(),
        accuracySection(data.accuracy),
        coveredSection(data, rows, list, popup),
      );
      popup.restore();
    },
  });
}
