// "Rating gained and lost": three players each, for the men and the women.

import { factList, factRow } from "@/components/fact-rows";
import { infoHint, infoPanel } from "@/components/info-panel";
import type { Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatWhole } from "@/lib/format";
import { playerUrl } from "@/lib/links";
import { MIN_GAIN_MATCHES, mostGained, mostLost, type PlayerTally } from "./event-matches";
import type { Side, SidePair } from "./sides";

const changeRow = ({ player, won, played, gained }: PlayerTally, gender: Gender): HTMLElement =>
  factRow(
    {
      player,
      gender,
      value: `${gained > 0 ? "+" : "−"}${formatWhole(Math.abs(gained))}`,
      notes: [`${countOf(played, "match", "matches")}, ${formatWhole(won)} won`],
    },
    playerUrl(player.player_sk),
    gained > 0 ? "is-rise" : "",
  );

export function ratingChanges(sides: Side[], pair: SidePair, maxRd: number): HTMLElement | null {
  if (sides.every(({ players }) => mostGained(players).length + mostLost(players).length === 0)) return null;
  const list = (players: PlayerTally[], gender: Gender, change: "gained" | "lost"): HTMLElement =>
    el("div", { className: `is-${change}` }, [
      el("h4", { className: "round-name", text: `Most ${change}` }),
      factList(players, (player) => changeRow(player, gender), "None at this event."),
    ]);
  return infoPanel(
    "Rating gained and lost",
    [
      pair(({ gender, players }) =>
        el("div", { className: "change-lists" }, [
          list(mostGained(players), gender, "gained"),
          list(mostLost(players), gender, "lost"),
        ]),
      ),
      infoHint(
        `The number is the change in rating over the whole event. Players with ${MIN_GAIN_MATCHES} or more matches here, and a sure rating (± of ${maxRd} or less) before the first one.`,
      ),
    ],
    { id: "changes" },
  );
}
