// Who finished where in the singles of an event, from its title and its rounds.
// Pure functions, tested in podium.test.ts.

import type { EventData } from "@/data/types";
import type { EventMatch, EventPlayer } from "./event-matches";

export type Title = NonNullable<EventData["titles"]["men"]>;

export interface Finisher {
  player: EventPlayer;
  place: "Winner" | "Runner-up" | "Third place" | "Fourth place" | "Semi-finalist";
}

/**
 * Winner, runner-up, and then third and fourth place if there was a bronze medal match, or else
 * the losing semi-finalists. Matches that were not played or not finished are not in the data,
 * so there can be one semi-finalist, or none. If the rounds do not add up, only the first two.
 */
export function podium(players: readonly EventPlayer[], title: Title, matches: readonly EventMatch[]): Finisher[] {
  const [winner, loser] = [players[title.winner], players[title.loser]];
  if (!winner || !loser) return [];
  const firstTwo: Finisher[] = [
    { player: winner, place: "Winner" },
    { player: loser, place: "Runner-up" },
  ];
  const finalists = [winner, loser];
  // The singles only: an event can have team matches too, with a final of their own.
  const inRound = (code: string): EventMatch[] => matches.filter((m) => !m.team && !m.draw && m.round === code);

  // A few sources call the matches before the last four semi-finals too, so only those that a
  // finalist won count. The one that the winner of the title won comes first.
  const semis = finalists.map((player) => inRound("SF").filter((m) => m.winner === player));
  const bronze = inRound("BRONZE");
  const known = semis.flatMap((won) => won.map((m) => m.loser));
  const clear =
    semis.every((won) => won.length <= 1) &&
    new Set([...finalists, ...known]).size === finalists.length + known.length &&
    // Some qualification events have a "bronze medal match" that leads to the final.
    bronze.every((m) => !finalists.includes(m.winner) && !finalists.includes(m.loser));
  if (!clear) return firstTwo;

  // Both players who lost a semi-final, as far as those are known.
  const forThird = bronze.filter((m) => known.every((player) => player === m.winner || player === m.loser));
  const [match] = forThird;
  if (match && forThird.length === 1) {
    return [
      ...firstTwo,
      { player: match.winner, place: "Third place" },
      { player: match.loser, place: "Fourth place" },
    ];
  }
  return [...firstTwo, ...known.map((player): Finisher => ({ player, place: "Semi-finalist" }))];
}
