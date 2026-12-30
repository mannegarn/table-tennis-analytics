// Entry of the page of one event or league season (event.html?id=<event_sk>).
//
// Opened from the Events page, the window of events on About > Data, the search, the matches of a player,
// and the titles and streaks. Parts: event-view.ts has the tabs, and sides.ts the men and the women.

import "@/styles/index.css";
import { startPage } from "@/components/page";
import { loadEvent } from "@/data/load";
import { eventPage, unknownEvent } from "./event-view";
import "./event.css";

const id = new URLSearchParams(location.search).get("id") ?? "";

startPage({
  className: "event-page",
  loading: "Loading event…",
  load: () => loadEvent(id),
  show: (app, event) => {
    document.title = `${event?.name ?? "Event not found"} · PingPongStats`;
    app.replaceChildren(...(event ? eventPage(event) : unknownEvent()));
  },
});
