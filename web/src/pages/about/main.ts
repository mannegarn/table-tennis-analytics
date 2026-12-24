// About page: how the ratings work, how accurate they are, the leagues that are
// covered, and a list of every event and league season that you can search.
//
// All numbers come from about.json. League names and flags: src/stats/leagues.ts.

import "@/styles/index.css";
import { startPage } from "@/components/page";
import { loadAbout } from "@/data/load";
import type { AboutData } from "@/data/types";
import { el } from "@/lib/dom";
import { formatWhole } from "@/lib/format";
import { accuracySection } from "./accuracy";
import { coveredSection } from "./coverage";
import { eventListSection } from "./event-list";
import { type LeagueCoverage, leagueCoverage, listEvents } from "./events-view";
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

startPage({
  id: "about",
  className: "about",
  loading: "Loading…",
  load: loadAbout,
  show: (app, data) => {
    const rows = leagueCoverage(data.events);
    const list = listEvents(data.events);
    app.replaceChildren(
      hero(data, rows),
      howItWorks(),
      accuracySection(data.accuracy),
      coveredSection(data, rows, list),
      eventListSection(data, rows, list),
    );
  },
});
