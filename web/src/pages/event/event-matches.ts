// The matches of one event, and what the page adds up from them: who won the most, the biggest
// upsets, the rating gained and lost, and the final rounds. Pure functions, tested in event-matches.test.ts.

import type { EventData, Gender } from "@/data/types";
import { roundName } from "@/stats/rounds";

export type EventPlayer = EventData["players"][number];

export interface EventMatch {
  date: string;
  round: string | null;
  /** A singles match inside a team match. */
  team: boolean;
  /** After a draw: the two players, in no special order. */
  winner: EventPlayer;
  loser: EventPlayer;
  draw: boolean;
  /** The winner's sets first. */
  score: string | null;
  /** The winner's chance before the match. */
  chance: number;
  winnerChange: number;
  loserChange: number;
  /** Both ratings were sure enough before the match to call it an upset. */
  sure: boolean;
}

/** The matches of the men or the women, the first one first. The order of the parts is that of eventMatchSchema. */
export function matchesOf(data: EventData, gender: Gender): EventMatch[] {
  return data[gender].flatMap(
    ([date, round, team, winnerAt, loserAt, draw, score, chance, winnerChange, loserChange, sure]) => {
      const [winner, loser] = [data.players[winnerAt], data.players[loserAt]];
      if (!winner || !loser) return [];
      return [
        {
          date,
          round,
          team: team === 1,
          winner,
          loser,
          draw: draw === 1,
          score,
          chance,
          winnerChange,
          loserChange,
          sure: sure === 1,
        },
      ];
    },
  );
}

// ---------- Per player ----------

export interface PlayerTally {
  player: EventPlayer;
  won: number;
  lost: number;
  /** Also counts draws. */
  played: number;
  /** All rating changes at this event together. */
  gained: number;
}

/** One entry for everyone who played. */
export function tallies(matches: readonly EventMatch[]): PlayerTally[] {
  const byPlayer = new Map<EventPlayer, PlayerTally>();
  const add = (player: EventPlayer, change: number, result: "won" | "lost" | null): void => {
    const tally = byPlayer.get(player) ?? { player, won: 0, lost: 0, played: 0, gained: 0 };
    tally.played += 1;
    tally.gained += change;
    if (result) tally[result] += 1;
    byPlayer.set(player, tally);
  };
  for (const { winner, loser, draw, winnerChange, loserChange } of matches) {
    add(winner, winnerChange, draw ? null : "won");
    add(loser, loserChange, draw ? null : "lost");
  }
  return [...byPlayer.values()];
}

/** Lines per list, as on the page of the last 30 days. */
const TOP = 5;

/** With one or two wins, half the event would share first place. */
const MIN_WINS = 3;

/** Most wins first. With as many wins, the one who lost less. */
export function mostWon(players: readonly PlayerTally[]): PlayerTally[] {
  return players
    .filter((p) => p.won >= MIN_WINS)
    .sort((a, b) => b.won - a.won || a.lost - b.lost)
    .slice(0, TOP);
}

/** The last 30 days ask for 5 matches. Here that would leave out the winner of the WTT Finals, who plays 4. */
export const MIN_GAIN_MATCHES = 3;

/** Gained and lost stand beside each other, so each is short. */
const TOP_CHANGES = 3;

/** Those whose change says something: a sure rating before the event, and enough matches here. */
const withChange = (players: readonly PlayerTally[]): PlayerTally[] =>
  players.filter((p) => p.player.sure && p.played >= MIN_GAIN_MATCHES);

/** Who gained the most rating. */
export function mostGained(players: readonly PlayerTally[]): PlayerTally[] {
  return withChange(players)
    .filter((p) => Math.round(p.gained) > 0)
    .sort((a, b) => b.gained - a.gained)
    .slice(0, TOP_CHANGES);
}

/** Who lost the most rating, the largest loss first. */
export function mostLost(players: readonly PlayerTally[]): PlayerTally[] {
  return withChange(players)
    .filter((p) => Math.round(p.gained) < 0)
    .sort((a, b) => a.gained - b.gained)
    .slice(0, TOP_CHANGES);
}

// ---------- Matches ----------

/** An event with team matches and singles of its own. Both can have a final, so each match has to say which it is. */
export const hasTeamAndSingles = (matches: readonly EventMatch[]): boolean =>
  matches.some((m) => m.team) && matches.some((m) => !m.team);

/** "Final", "Final · Team match" or "Draw". showTeam: hasTeamAndSingles() of the whole event. */
export function roundNote({ round, team, draw }: EventMatch, showTeam: boolean): string {
  return [roundName(round), showTeam && team ? "Team match" : null, draw ? "Draw" : null].filter(Boolean).join(" · ");
}

/** All matches in one list, the first one first. On one day the men come before the women, as on the page. */
export function inOneList<T extends { matches: readonly EventMatch[] }>(sides: readonly T[]): [EventMatch, T][] {
  return sides
    .flatMap((side) => side.matches.map((match): [EventMatch, T] => [match, side]))
    .sort(([a], [b]) => a.date.localeCompare(b.date));
}

/** Wins with the lowest chance. Judged on the shown percentage, so "50%" is never called an upset. */
export function biggestUpsets(matches: readonly EventMatch[]): EventMatch[] {
  return matches
    .filter((m) => m.sure && !m.draw && Math.round(m.chance * 100) < 50)
    .sort((a, b) => a.chance - b.chance)
    .slice(0, TOP);
}

export interface Round {
  name: string;
  matches: EventMatch[];
}

/** The final rounds of the singles that were played, up to the final. */
export function finalRounds(matches: readonly EventMatch[]): Round[] {
  const inRound = (code: string): EventMatch[] => matches.filter((m) => !m.team && m.round === code);
  /** Those won by someone who also plays in the next round. */
  const leadingTo = (next: EventMatch[], from: EventMatch[]): EventMatch[] => {
    const players = new Set(next.flatMap((m) => [m.winner, m.loser]));
    return from.filter((m) => players.has(m.winner));
  };

  const finals = inRound("F");
  let semis = inRound("SF");
  let quarters = inRound("QF");
  // A few sources call qualifying matches quarter-finals and semi-finals too, such as the Europe
  // Top 16 of 2025. With one final there are at most two semi-finals and four quarter-finals.
  if (finals.length === 1) {
    if (semis.length > 2) semis = leadingTo(finals, semis);
    if (quarters.length > 4) quarters = leadingTo(semis, quarters);
  }
  const round = (one: string, more: string, found: EventMatch[]): Round[] =>
    found.length === 0 ? [] : [{ name: found.length === 1 ? one : more, matches: found }];
  return [
    ...round("Quarter-final", "Quarter-finals", quarters),
    ...round("Semi-final", "Semi-finals", semis),
    ...round("Bronze medal match", "Bronze medal matches", inRound("BRONZE")),
    ...round("Final", "Finals", finals),
  ];
}
