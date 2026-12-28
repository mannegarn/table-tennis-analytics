// Entry of the "Last 30 days" page (recent.html). Its parts: recent-view.ts.

import "@/styles/index.css";
import { genderSwitch } from "@/components/gender-columns";
import { startPage } from "@/components/page";
import { loadRecent } from "@/data/load";
import { recentPage } from "./recent-view";
import "./recent.css";

startPage({
  className: "recent-page",
  loading: "Loading…",
  load: loadRecent,
  show: (app, data, bar) => app.replaceChildren(...recentPage(data, genderSwitch(bar))),
});
