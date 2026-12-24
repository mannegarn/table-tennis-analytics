// Entry of the "Guess the winner" page (guess.html). Its parts: game.ts (which matches, who
// was right) and guess-view.ts (what you see).

import "@/styles/index.css";
import { startPage } from "@/components/page";
import { loadGuess } from "@/data/load";
import { guessPage } from "./guess-view";
import "./guess.css";

startPage({
  id: "guess",
  className: "guess-page",
  loading: "Loading…",
  load: loadGuess,
  show: guessPage,
});
