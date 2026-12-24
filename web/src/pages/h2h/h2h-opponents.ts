// With one player picked: the opponents they met most, to compare with in one tap.

import { nameWithFlag } from "@/components/player-ui";
import { fadeWhileMore } from "@/components/scroll-row";
import type { HistoryPoint, PlayerEntry } from "@/data/types";
import { el } from "@/lib/dom";
import { opponents, topOpponents } from "@/stats/opponents";

/** As many as fit on one line on a computer. */
const SHOWN = 5;

export interface OpponentsPanel {
  element: HTMLElement;
  /** Fill in the opponents, once the matches are here. */
  show: (points: HistoryPoint[]) => void;
}

/** It keeps its height while it waits for the matches, so the chart below stays in place. */
export function opponentsPanel(
  players: Map<string, PlayerEntry>,
  onPick: (player: PlayerEntry) => void,
): OpponentsPanel {
  const row = el("div", { className: "rival-row" });
  const updateFade = fadeWhileMore(row);
  return {
    element: el("section", { className: "rivals panel" }, [
      el("h2", { className: "versus-label", text: "Most met opponents, with wins–losses" }),
      row,
    ]),
    show(points) {
      const buttons = topOpponents(opponents(points), "matches", SHOWN, 1).flatMap(({ sk, wins, losses }) => {
        const player = players.get(sk);
        if (!player) return [];
        const button = el("button", { className: "rival", attrs: { type: "button" } }, [
          nameWithFlag(player.name, player),
          el("span", { className: "rival-score num", text: `${wins}–${losses}` }),
        ]);
        button.addEventListener("click", () => onPick(player));
        return [button];
      });
      row.replaceChildren(...buttons);
      updateFade();
    },
  };
}
