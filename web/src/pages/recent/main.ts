// Entry of the "Last 30 days" page (recent.html). Its parts: recent-view.ts.

import "@/styles/index.css";
import { startPage } from "@/components/page";
import { loadRecent } from "@/data/load";
import { recentPage } from "./recent-view";
import "./recent.css";

startPage({
  id: "recent",
  className: "recent-page",
  loading: "Loading…",
  load: loadRecent,
  show: (app, data) => app.replaceChildren(...recentPage(data)),
});
