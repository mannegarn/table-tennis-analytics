import { describe, expect, it } from "vitest";
import type { YearData, YearRecord } from "@/data/types";
import { usualYear } from "./usual-year";

const rate: YearRecord = { player: "1", matches: 40, wins: 30, losses: 10 };

function year(name: string, men: number, women: number): YearData {
  const lists = (rates: number) => ({ titles: [], wins: [], rises: [], rates: Array(rates).fill(rate) });
  return {
    year: name,
    to: `${name}-12-28`,
    matches: 1,
    players: 2,
    finals: 0,
    men: lists(men),
    women: lists(women),
  };
}

describe("the year a visitor sees first", () => {
  it("is the newest one with enough on the lists of the men and the women", () => {
    expect(usualYear([year("2027", 5, 5), year("2026", 20, 20)])).toBe("2027");
    // January: the men have a list already, the women not.
    expect(usualYear([year("2027", 5, 4), year("2026", 20, 20)])).toBe("2026");
  });

  it("is the newest one if there is no full year", () => {
    expect(usualYear([year("2022", 0, 0), year("2021", 0, 0)])).toBe("2022");
  });
});
