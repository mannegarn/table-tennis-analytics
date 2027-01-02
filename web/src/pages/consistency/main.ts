// Entry of the "Player consistency" page (consistency.html): which active players win the matches
// they should, and which are streaky. The numbers come from consistency.json (app/lib/consistency.py).

import "@/styles/index.css";
import { factLines, factRow } from "@/components/fact-rows";
import { genderSwitch } from "@/components/gender-columns";
import { listTabs } from "@/components/list-tabs";
import { startPage } from "@/components/page";
import { personIn } from "@/components/player-lines";
import { loadConsistency } from "@/data/load";
import type { ConsistencyRow, Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf } from "@/lib/format";
import { playerUrl } from "@/lib/links";
import "./consistency.css";

const STEADY_BELOW = 0.95;
const STREAKY_ABOVE = 1.05;

function ratioClass(ratio: number): string {
  if (ratio < STEADY_BELOW) return "is-steady";
  if (ratio > STREAKY_ABOVE) return "is-streaky";
  return "";
}

startPage({
  className: "consistency-page",
  loading: "Loading consistency…",
  load: loadConsistency,
  show: (app, data) => {
    const person = personIn(data.players);
    const row = (item: ConsistencyRow, gender: Gender, place?: number): HTMLElement =>
      factRow(
        {
          player: person(item.player),
          gender,
          place,
          value: item.ratio.toFixed(2),
          notes: [
            `Error ${item.rmse.toFixed(2)} vs ${item.expected_rmse.toFixed(2)} expected`,
            countOf(item.matches, "match", "matches"),
          ],
        },
        playerUrl(item.player),
        ratioClass(item.ratio),
      );

    const head = el("section", { className: "page-head" }, [
      el("h1", { text: "Player consistency" }),
      el("p", { className: "lead" }, [
        el("span", { text: "Who wins the matches they should, and who is streaky." }),
        el("span", {
          className: "not-on-phones",
          text: " 1.00 is as expected from match-ratings. Lower is more consistent; higher is more streaky.",
        }),
      ]),
    ]);

    const lists = listTabs(
      genderSwitch(),
      [
        factLines({
          id: "consistency",
          tab: "Consistency",
          explained: "consistency",
          of: ["player", "players"],
          order: "most consistent first",
          pick: (gender) => data[gender],
          playersOf: (item) => item.player,
          row,
          hints: [
            "Compares each player's actual match error against what their Glicko-2 win chances expected. 1.00 is as expected. Under 1.00 is more consistent (wins matches they should and loses matches they should). Over 1.00 is more streaky (beats stronger players and loses to weaker ones).",
            `Only decided matches where both players had a ± of ${data.max_rd} or less count, for active players with at least ${data.min_matches} of those. Scores are pulled slightly toward 1.00 so short runs do not distort the list. Open a player to see their favourite and underdog breakdown.`,
          ],
        }),
      ],
      { head },
    );

    app.replaceChildren(head, lists.element);
  },
});
