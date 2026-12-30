// "Data" of About: how many matches there are (totals.ts), and the leagues and events, with a window for the events of each
// (events-popup.ts).
//
// All numbers come from about.json. League names and flags: src/stats/leagues.ts.

import "@/styles/index.css";
import { startPage } from "@/components/page";
import { loadAbout } from "@/data/load";
import { leagueCoverage, listEvents } from "@/stats/events-view";
import { coveredSection, coveredTitle } from "./covered";
import { eventsPopup } from "./events-popup";
import { totals } from "./totals";
import "./coverage.css";

startPage({
  loading: "Loading…",
  load: loadAbout,
  show: (app, data) => {
    const rows = leagueCoverage(data.events);
    const list = listEvents(data.events);
    const popup = eventsPopup(data, rows, list);
    app.replaceChildren(coveredTitle(data), totals(data), coveredSection(data, rows, list, popup));
    popup.restore();
  },
});
