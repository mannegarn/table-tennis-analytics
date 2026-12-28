// About page: how the ratings work, how accurate they are, and the leagues that are covered,
// with a window for the events of each (events-popup.ts).
//
// All numbers come from about.json. League names and flags: src/stats/leagues.ts.

import "@/styles/index.css";
import { startPage } from "@/components/page";
import { loadAbout } from "@/data/load";
import type { AboutData } from "@/data/types";
import { el } from "@/lib/dom";
import { formatWhole } from "@/lib/format";
import { type LeagueCoverage, leagueCoverage, listEvents } from "@/stats/events-view";
import { accuracySection } from "./accuracy";
import { coveredSection } from "./coverage";
import { eventsPopup } from "./events-popup";
import { howItWorks } from "./how-it-works";
import "./about.css";

const sum = (rows: LeagueCoverage[], pick: (row: LeagueCoverage) => number): number =>
  rows.reduce((total, row) => total + pick(row), 0);

function hero(data: AboutData, rows: LeagueCoverage[]): HTMLElement {
  const tile = (value: string, label: string): HTMLElement =>
    el("div", { className: "score-tile" }, [
      el("strong", { className: "num", text: value }),
      el("span", { text: label }),
    ]);
  const years = data.events.map((e) => e.start.slice(0, 4)).sort();
  return el("section", { className: "table-hero" }, [
    el("h1", { text: "About PingPongStats" }),
    el("div", { className: "controls about-score" }, [
      tile(formatWhole(sum(rows, (r) => r.total)), "rated matches"),
      tile(formatWhole(data.rated_players), "rated players"),
      tile(formatWhole(sum(rows, (r) => r.events + r.seasons)), "events and seasons"),
      tile(`${years[0] ?? ""}–${years.at(-1) ?? ""}`, "years covered"),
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
        hero(data, rows),
        howItWorks(),
        accuracySection(data.accuracy),
        coveredSection(data, rows, list, popup),
      );
      popup.restore();
    },
  });
}
