import { expect, it } from "vitest";
import type { HistoryPoint } from "@/data/types";
import { isKind, kindNames } from "./match-kinds";

const point = (changes: Partial<HistoryPoint>): HistoryPoint => ({ result: "W", ...changes }) as HistoryPoint;

it("names every kind of a match", () => {
  expect(kindNames(point({ kinds: ["left_handers", "chinese", "deciders"], deuce: [2, 3] }))).toEqual([
    "Left-handers",
    "Chinese players",
    "Deciding sets",
    "Sets at deuce",
  ]);
  expect(kindNames(point({}))).toEqual([]);
});

it("finds sets at deuce by their count", () => {
  expect(isKind(point({ deuce: [0, 1] }), "deuce")).toBe(true);
  expect(isKind(point({ kinds: ["finals"] }), "deuce")).toBe(false);
  expect(isKind(point({ kinds: ["finals"] }), "finals")).toBe(true);
});
