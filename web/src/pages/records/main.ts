// Entry of the "Records" page (records.html). Its parts: records-view.ts and number-one.ts.

import "@/styles/index.css";
import { startPage } from "@/components/page";
import { loadRecords } from "@/data/load";
import { recordsPage } from "./records-view";
import "./records.css";

startPage({
  id: "records",
  className: "records-page",
  loading: "Loading…",
  load: loadRecords,
  show: (app, data) => app.replaceChildren(...recordsPage(data)),
});
