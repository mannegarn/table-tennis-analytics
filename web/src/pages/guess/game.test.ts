import { expect, it } from "vitest";
import type { GuessMatch } from "@/data/types";
import { pickMatches, picksText, ROUNDS, readGame, readPicks, scores } from "./game";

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

it("takes the game from the address, or a new one if it looks odd", () => {
  expect(readGame("?game=k3x9")).toBe("k3x9");
  expect(readGame("?game=<b>")).toMatch(/^[a-z0-9]{1,12}$/);
  expect(readGame("")).toMatch(/^[a-z0-9]{1,12}$/);
});

it("reads the guesses it saved, but only for the same game", () => {
  expect(readPicks(picksText("k3x9", ["a", "b"]), "k3x9")).toEqual(["a", "b"]);
  expect(readPicks(picksText("k3x9", ["a", "b"]), "other")).toEqual([]);
  expect(readPicks("k3x9:abx", "k3x9")).toEqual([]);
  expect(readPicks(`k3x9:${"a".repeat(30)}`, "k3x9")).toHaveLength(ROUNDS);
  expect(readPicks(null, "k3x9")).toEqual([]);
});
