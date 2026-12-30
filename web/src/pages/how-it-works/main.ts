// "How the ratings work" of About: from match to rating, all the ratings, and how accurate they are.
//
// The accuracy comes from about.json, the rest is text.

import "@/styles/index.css";
import { startPage } from "@/components/page";
import { wayBack } from "@/components/way-back";
import { loadAbout } from "@/data/load";
import { accuracySection } from "./accuracy";
import { ratingsSection } from "./all-ratings";
import { openLinkedTile } from "./parts";
import { ratingsHead, stepsSection } from "./steps";
import "./how-it-works.css";

startPage({
  loading: "Loading…",
  load: loadAbout,
  show: (app, data) => {
    app.replaceChildren(ratingsHead(), stepsSection(), ratingsSection(), accuracySection(data.accuracy), wayBack());
    openLinkedTile();
    window.addEventListener("hashchange", openLinkedTile);
  },
});
