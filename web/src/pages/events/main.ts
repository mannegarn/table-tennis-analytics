// Entry of the "Events" page (events.html): every event and league season (event-list.ts), and the
// best players of a tournament series (series-lists.ts).
// The page of one event is src/pages/event/.

import "@/styles/index.css";
import { startPage } from "@/components/page";
import { eventsPage, loadEvents } from "./event-list";
import "./events.css";

startPage({
  className: "events-page",
  loading: "Loading events…",
  load: loadEvents,
  show: (app, data) => app.replaceChildren(...eventsPage(data)),
});
