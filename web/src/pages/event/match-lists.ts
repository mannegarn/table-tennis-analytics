// Every rated match of an event, a list for the men and one for the women. The winner is on top.
// The order is in the address (?order=first), so a link and Back keep it.

import { lineList, type PageList, ripple } from "@/components/list-tabs";
import { matchOdds } from "@/components/match-odds";
import { nameWithFlag } from "@/components/player-ui";
import { setPoints } from "@/components/set-points";
import { thinLink } from "@/components/thin-link";
import type { Gender } from "@/data/types";
import { readChoice, saveChoice } from "@/lib/address";
import { el } from "@/lib/dom";
import { formatDate, formatScore, formatSigned } from "@/lib/format";
import { h2hUrl, playerUrl } from "@/lib/links";
import { type EventMatch, hasTeamAndSingles, roundNote } from "./event-matches";
import type { SideOf } from "./sides";

/** Newest first, or the other way round. */
const ORDERS = ["last", "first"] as const;

/** note: what to say of the match after its date. added: how many rows ripple in before it. */
function matchRow(match: EventMatch, note: string, added: number): HTMLElement {
  const { date, winner, loser, draw, score, sets, chance, before, winnerChange, loserChange } = match;
  const person = (player: EventMatch["winner"], change: number, className: string): HTMLElement =>
    el("div", { className: `em-player ${className}` }, [
      el("a", { attrs: { href: playerUrl(player.player_sk) } }, [nameWithFlag(player.name, player)]),
      el("small", { className: "num", text: formatSigned(change) }),
    ]);
  return el("li", { className: `row match-row${draw ? " is-draw" : ""}`, attrs: ripple(added) }, [
    person(winner, winnerChange, "em-winner"),
    person(loser, loserChange, "em-loser"),
    el("div", { className: "em-sets num" }, [
      thinLink(
        formatScore(score) || "–",
        h2hUrl(winner.player_sk, loser.player_sk),
        `${formatScore(score)} Compare ${winner.name} and ${loser.name}`.trim(),
      ),
    ]),
    // After a draw there is no winner to have a chance.
    matchOdds({ before, chance: draw ? null : chance }),
    setPoints(sets),
    el("small", { className: "em-when", text: [formatDate(date), note].filter(Boolean).join(" · ") }),
  ]);
}

/** Makes the list, in the order chosen now. redraw: draws the page's lists again after a new choice. */
export function matchList(sideOf: SideOf, genders: readonly Gender[], redraw: () => void): () => PageList {
  let firstToLast = readChoice("order", ORDERS, "last") === "first";
  const all = genders.flatMap((gender) => sideOf(gender).matches);
  /** This event has team matches and singles of its own, so say which one it is. */
  const showTeam = hasTeamAndSingles(all);
  const turn = (first: boolean): void => {
    firstToLast = first;
    saveChoice("order", first ? "first" : "last", "last");
    redraw();
  };
  return () =>
    lineList({
      id: "matches",
      explained: "win-chance",
      tab: "Matches",
      intro: "Every rated match, with the winner on top.",
      plainIntro: true,
      of: ["match", "matches"],
      order: firstToLast ? "oldest first" : "newest first",
      ownOrder: { words: ["newest first", "oldest first"], turned: firstToLast, turn },
      places: false,
      hints: [
        "The small number beside a name is the change in rating. Below are both ratings before the match and the winner's win chance. Open the sets to compare the two players. With filters on, one player who fits is enough.",
      ],
      // They come with the first match first.
      pick: (gender) => (firstToLast ? sideOf(gender).matches : [...sideOf(gender).matches].reverse()),
      playersOf: ({ winner, loser }) => [winner.player_sk, loser.player_sk],
      line: (match, _gender, _index, added) => matchRow(match, roundNote(match, showTeam), added),
    });
}
