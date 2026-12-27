// Entry of the page of one event or league season (event.html?id=<event_sk>).
//
// Opened from the list of events on the About page, from a player's matches, and from the
// titles and streaks. Parts: event-view.ts and match-table.ts.

import "@/styles/index.css";
import { startPage } from "@/components/page";
import { loadEvent } from "@/data/load";
import { eventPage, unknownEvent } from "./event-view";
import "./event.css";

const id = new URLSearchParams(location.search).get("id") ?? "";

startPage({
  id: "event",
  className: "event-page",
  loading: "Loading event…",
  load: () => loadEvent(id),
  show: (app, event) => {
    document.title = `${event?.name ?? "Event not found"} · PingPongStats`;
    app.replaceChildren(...(event ? eventPage(event) : unknownEvent()));
  },
});
