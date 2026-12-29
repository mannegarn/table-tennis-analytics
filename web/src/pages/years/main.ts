// Entry of the "By year" page (years.html). Its parts: years-view.ts.

import "@/styles/index.css";
import { genderSwitch } from "@/components/gender-columns";
import { startPage } from "@/components/page";
import { loadYears } from "@/data/load";
import { yearsPage } from "./years-view";
import "./years.css";

startPage({
  className: "years-page",
  loading: "Loading…",
  load: loadYears,
  show: (app, data, bar) => app.replaceChildren(...yearsPage(data, genderSwitch(bar))),
});
