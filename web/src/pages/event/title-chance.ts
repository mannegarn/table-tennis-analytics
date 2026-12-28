// How likely a title was: the win chances of the winner's matches, multiplied. The same rules
// as "Titles against the odds" on Records (app/lib/records.py), so a title has one number on
// both pages. Pure functions, tested in title-chance.test.ts.

import type { EventMatch, EventPlayer } from "./event-matches";
import type { Title } from "./podium";

/** Rounds that do not count: after a loss there you can still win the title. */
const NOT_KNOCK_OUT = new Set(["GROUP", "PLACEMENT", "CONSOLATION"]);
/** The rounds of the main draw, in order. Qualifying comes before them, with any number of matches. */
const DRAW = ["R128", "R64", "R32", "R16", "QF", "SF", "F"];

export type TitleChance =
  | { chance: number; wins: EventMatch[] }
  /** Why there is no number: a match that was not rated, or a rating that was a rough guess. */
  | { missing: "match" | "rating" };

/** True if the winner has a rated match in each round from the first one they played. */
function everyRound(wins: readonly EventMatch[], singles: readonly EventMatch[]): boolean {
  const rounds = wins.map((m) => m.round ?? "").filter((round) => DRAW.includes(round));
  const start = DRAW.indexOf(rounds[0] ?? "");
  const way = DRAW.slice(start);
  // Only a final says that the matches before it are not in the data.
  if (start < 0 || way.length < 2 || rounds.join() !== way.join()) return false;

  // Did the winner start in this round, or was the match before it not played? Top players who
  // start later do so together. One player alone had an opponent who did not come.
  const playersIn = (round: string | undefined): Set<EventPlayer> =>
    new Set(singles.filter((m) => m.round === round).flatMap((m) => [m.winner, m.loser]));
  const before = playersIn(DRAW[start - 1]);
  const startedHere = [...playersIn(way[0])].filter((player) => !before.has(player));
  return before.size === 0 || startedHere.length > 1;
}

export function titleChance(
  players: readonly EventPlayer[],
  title: Title,
  matches: readonly EventMatch[],
): TitleChance {
  const winner = players[title.winner];
  // The singles only: an event can have team matches too, with a final of their own.
  const singles = matches.filter((m) => !m.team && !m.draw);
  const wins = singles.filter((m) => m.winner === winner && m.round && !NOT_KNOCK_OUT.has(m.round));
  if (!everyRound(wins, singles)) return { missing: "match" };
  if (!wins.every((m) => m.sure)) return { missing: "rating" };
  return { chance: wins.reduce((product, m) => product * m.chance, 1), wins };
}

/** 0.042 -> "about 1 in 24", 0.00125 -> "about 1 in 800". Null for a favourite, where it says nothing. */
export function oneIn(chance: number): string | null {
  if (chance <= 0 || chance > 0.55) return null;
  const times = Math.round(1 / chance);
  // Two digits are enough: "1 in 820", not "1 in 817".
  const step = 10 ** Math.max(0, String(times).length - 2);
  return `about 1 in ${(Math.round(times / step) * step).toLocaleString("en-GB")}`;
}
