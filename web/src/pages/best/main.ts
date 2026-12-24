// Entry of the "Best against" page (best.html). Its parts: best-view.ts, and lists.ts with
// the words for each list.

import "@/styles/index.css";
import { startPage } from "@/components/page";
import { loadBest } from "@/data/load";
import { bestPage } from "./best-view";
import "./best.css";

startPage({
  id: "best",
  className: "best-page",
  loading: "Loading…",
  load: loadBest,
  show: bestPage,
});
