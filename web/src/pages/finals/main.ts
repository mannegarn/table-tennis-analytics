// Entry of the "Finals" page (finals.html). With a player in the address (?player=<sk>) it
// shows their finals (player-finals.ts), else those of everyone (all-finals.ts).
//
// Opened from the finals record on a player's page, and from the records.

import "@/styles/index.css";
import { startPage } from "@/components/page";
import { loadFinals } from "@/data/load";
import { allFinals } from "./all-finals";
import { playerFinals } from "./player-finals";
import { finalsOf } from "./tally";
import "./finals.css";

// The finals of one player are one list, so the bar needs no room for Both / Men / Women.
if (new URLSearchParams(location.search).has("player")) {
  document.querySelector(".topbar-inner")?.classList.remove("with-lists");
}

startPage({
  className: "finals-page",
  loading: "Loading finals…",
  load: loadFinals,
  show: (app, data, bar) => {
    const sk = new URLSearchParams(location.search).get("player");
    const player = sk && Object.hasOwn(data.players, sk) ? data.players[sk] : undefined;
    if (player) {
      document.title = `Finals of ${player.name} · PingPongStats`;
      app.replaceChildren(...playerFinals(data, player, finalsOf(data.finals, player.player_sk)));
    } else {
      app.replaceChildren(...allFinals(data, sk !== null, bar));
    }
  },
});
