// The final rounds as lists: winner, sets and loser of each match.

import { matchOdds } from "@/components/match-odds";
import { withMedal } from "@/components/medal";
import { nameWithFlag } from "@/components/player-ui";
import { setPoints } from "@/components/set-points";
import { el } from "@/lib/dom";
import { formatScore } from "@/lib/format";
import { h2hUrl } from "@/lib/links";
import type { EventMatch, Round } from "./event-matches";

/** It opens the two players side by side. isFinal: the winner won the title. */
function roundRow({ winner, loser, score, sets, before, chance }: EventMatch, isFinal: boolean): HTMLElement {
  const name = (player: EventMatch["winner"]): HTMLElement => nameWithFlag(player.name, player);
  return el("a", { className: "round-match", attrs: { href: h2hUrl(winner.player_sk, loser.player_sk) } }, [
    isFinal ? withMedal(name(winner), "gold") : name(winner),
    el("strong", { className: "num", text: formatScore(score) }),
    name(loser),
    matchOdds({ before, chance }),
    setPoints(sets),
  ]);
}

export function roundLists(rounds: Round[]): HTMLElement[] {
  return rounds.flatMap(({ name, matches }) => [
    el("h4", { className: "round-name", text: name }),
    el(
      "ol",
      { className: "link-list" },
      matches.map((match) => el("li", {}, [roundRow(match, name === "Final")])),
    ),
  ]);
}
