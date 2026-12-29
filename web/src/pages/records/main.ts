// Entry of the "Records" page (records.html). Its parts: records-view.ts, number-one.ts and streaks.ts.

import "@/styles/index.css";
import { genderSwitch } from "@/components/gender-columns";
import { startPage } from "@/components/page";
import { loadRecords } from "@/data/load";
import { recordsPage } from "./records-view";
import "./records.css";

startPage({
  className: "records-page",
  loading: "Loading…",
  load: loadRecords,
  show: (app, data, bar) => app.replaceChildren(...recordsPage(data, genderSwitch(bar))),
});
