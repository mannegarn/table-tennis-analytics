// The game without the page: which ten matches, who was right, and the address.
//
// The address holds the game and the guesses (?game=k3x9&picks=abba), so a reload and Back
// keep them, and a friend can get the same ten matches.

import type { GuessMatch } from "@/data/types";

export type Side = "a" | "b";

export const ROUNDS = 10;

/** A number that looks random but is always the same for the same text (FNV-1a, then mixed). */
function hash(text: string): number {
  let h = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 0x01000193);
  h = Math.imul(h ^ (h >>> 15), 0x85ebca6b);
  h = Math.imul(h ^ (h >>> 13), 0xc2b2ae35);
  return (h ^ (h >>> 16)) >>> 0;
}

/**
 * The matches of one game: half men, half women, mixed. Every match gets its own number from
 * the name of the game, and the lowest ones play. New matches in the data then leave most
 * old games as they were.
 */
export function pickMatches(all: readonly GuessMatch[], game: string): GuessMatch[] {
  const order = new Map(all.map((match) => [match.id, hash(`${game}:${match.id}`)]));
  const byOrder = (x: GuessMatch, y: GuessMatch): number => (order.get(x.id) ?? 0) - (order.get(y.id) ?? 0);
  return (["men", "women"] as const)
    .flatMap((gender) =>
      all
        .filter((match) => match.gender === gender)
        .sort(byOrder)
        .slice(0, ROUNDS / 2),
    )
    .sort(byOrder);
}

/** The player the ratings had in front. */
export const favourite = (match: GuessMatch): Side => (match.chance_a > 0.5 ? "a" : "b");

/** How many of the matches played so far each side had right. */
export function scores(matches: readonly GuessMatch[], picks: readonly Side[]): { you: number; ratings: number } {
  const played = matches.slice(0, picks.length);
  return {
    you: played.filter((match, i) => match.winner === picks[i]).length,
    ratings: played.filter((match) => match.winner === favourite(match)).length,
  };
}

/** How often the ratings are right over all matches, as a share of 1. */
export function ratingsShare(all: readonly GuessMatch[]): number {
  return all.filter((match) => match.winner === favourite(match)).length / all.length;
}

export const newGame = (): string => Math.random().toString(36).slice(2, 8);

/** The game in the address, or a new one. Anything odd in the address is left out. */
export function readGame(search: string): { game: string; picks: Side[] } {
  const params = new URLSearchParams(search);
  const game = params.get("game") ?? "";
  if (!/^[a-z0-9]{1,12}$/.test(game)) return { game: newGame(), picks: [] };
  const picks = params.get("picks") ?? "";
  return { game, picks: /^[ab]*$/.test(picks) ? ([...picks].slice(0, ROUNDS) as Side[]) : [] };
}

export function gameQuery(game: string, picks: readonly Side[] = []): string {
  const params = new URLSearchParams({ game });
  if (picks.length > 0) params.set("picks", picks.join(""));
  return `?${params.toString()}`;
}
