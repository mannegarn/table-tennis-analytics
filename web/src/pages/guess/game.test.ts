import { expect, it } from "vitest";
import type { GuessMatch } from "@/data/types";
import { gameQuery, pickMatches, ROUNDS, readGame, scores } from "./game";

const match = (id: number, extra: Partial<GuessMatch> = {}): GuessMatch => ({
  id: String(id),
  gender: id % 2 ? "men" : "women",
  event: "WTT Finals",
  round: "F",
  date: "2026-01-10",
  a: "1",
  b: "2",
  chance_a: 0.6,
  winner: "a",
  score: "4-2",
  ...extra,
});

const all = Array.from({ length: 200 }, (_, i) => match(i + 1));
const ids = (game: string, matches = all): string[] => pickMatches(matches, game).map((m) => m.id);

it("gives ten different matches, half men and half women", () => {
  const picked = pickMatches(all, "abc");
  expect(new Set(picked.map((m) => m.id)).size).toBe(ROUNDS);
  expect(picked.filter((m) => m.gender === "men")).toHaveLength(ROUNDS / 2);
});

it("gives the same matches for the same game, and others for another game", () => {
  expect(ids("abc")).toEqual(ids("abc"));
  expect(ids("abc")).not.toEqual(ids("abd"));
});

it("picks from the whole list over many games", () => {
  const seen = new Set(Array.from({ length: 200 }, (_, i) => ids(`g${i}`)).flat());
  expect(seen.size).toBeGreaterThan(190);
});

it("counts only the matches played so far", () => {
  const matches = [match(1), match(2, { winner: "b" }), match(3, { chance_a: 0.4 }), match(4)];
  expect(scores(matches, [])).toEqual({ you: 0, ratings: 0 });
  // Right, right against the favourite, wrong like the ratings.
  expect(scores(matches, ["a", "b", "b"])).toEqual({ you: 2, ratings: 1 });
});

it("reads the address it writes, and leaves out what it cannot use", () => {
  expect(readGame(gameQuery("k3x9", ["a", "b"]))).toEqual({ game: "k3x9", picks: ["a", "b"] });
  expect(readGame("?game=k3x9&picks=abx")).toEqual({ game: "k3x9", picks: [] });
  expect(readGame(`?game=k3x9&picks=${"a".repeat(30)}`).picks).toHaveLength(ROUNDS);
  expect(readGame("?game=<b>&picks=ab").picks).toEqual([]);
  expect(readGame("").game).toMatch(/^[a-z0-9]{1,12}$/);
});
