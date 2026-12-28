import { expect, it } from "vitest";
import type { BestRow } from "@/data/types";
import { AGAINST, listOf, listText, shownRows, UNDER_PRESSURE } from "./lists";

it("finds every list by its own address", () => {
  for (const { key } of [...AGAINST, ...UNDER_PRESSURE]) expect(listOf(listText(key).address)).toBe(key);
});

it("starts with the first list for an address it does not know", () => {
  expect(listOf("robots")).toBe("left_handers");
  expect(listOf(null)).toBe("left_handers");
});

it("counts the players it can show, with or without those of the group itself", () => {
  const rows = Array.from({ length: 24 }, (_, i): BestRow => {
    const row = { player: String(i), played: 30, won: 20, rate: 66.7, other_rate: 60 };
    return i % 2 === 0 ? { ...row, own_group: true } : row;
  });
  expect(shownRows(rows, "10", false)).toEqual({ rows: rows.slice(0, 10), of: 24 });
  expect(shownRows(rows, "all", false).rows).toHaveLength(24);
  const others = shownRows(rows, "10", true);
  expect(others.of).toBe(12);
  expect(others.rows.map((row) => row.player).slice(0, 3)).toEqual(["1", "3", "5"]);
});
