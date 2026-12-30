// Entry of the "Events" page (events.html): every event and league season (event-list.ts).
// The page of one event is src/pages/event/.

import "@/styles/index.css";
import { startPage } from "@/components/page";
import { loadAbout } from "@/data/load";
import { el } from "@/lib/dom";
import { leagueCoverage, listEvents } from "@/stats/events-view";
import { eventList } from "./event-list";
import "./events.css";

startPage({
  className: "events-page",
  loading: "Loading events…",
  load: loadAbout,
  show: (app, data) => {
    app.replaceChildren(
      el("section", { className: "page-head" }, [
        el("h1", { text: "Events" }),
        el("p", {
          className: "lead not-on-phones",
          text: "Every event and league season with rated singles matches. Open one for its winners, upsets and matches.",
        }),
      ]),
      eventList(data, leagueCoverage(data.events), listEvents(data.events)),
    );
  },
});
