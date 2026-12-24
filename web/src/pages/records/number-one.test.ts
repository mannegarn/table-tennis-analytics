import { expect, it } from "vitest";
import type { NumberOne } from "@/data/types";
import { holders, spellText, yearMarks } from "./number-one";

const spell = (sk: string, from: string, to: string, months: number): NumberOne => ({
  player: { player_sk: sk, name: `Player ${sk}`, flag_url: null, photo_url: null },
  from,
  to,
  months,
});

const spells = [
  spell("1", "2022-03-31", "2022-03-31", 1),
  spell("2", "2022-04-30", "2023-01-31", 10),
  spell("1", "2023-02-28", "2023-04-12", 3),
];

it("adds up the months of a player who was number one more than once", () => {
  expect(holders(spells).map((h) => [h.player.player_sk, h.months])).toEqual([
    ["2", 10],
    ["1", 4],
  ]);
});

/** The browser puts thin spaces around the dash. */
const plain = (text: string): string => text.replace(/\s/gu, " ");

it("says when a player was number one, and that the last one still is", () => {
  const [, first] = holders(spells);
  expect(spellText(first?.spells ?? [], "2023-04-12")).toBe("Mar 2022, since Feb 2023");
  expect(plain(spellText(spells.slice(1, 2), "2023-04-12"))).toBe("Apr 2022 – Jan 2023");
  expect(spellText(spells.slice(2), "2023-04-12")).toBe("Since Feb 2023");
});

it("puts each year where January starts", () => {
  // March 2022 to February 2023 is 12 months, and January is the 11th.
  expect(yearMarks("2022-03-31", "2023-02-10")).toEqual([{ year: 2023, at: 10 / 12 }]);
  expect(yearMarks("2022-01-31", "2022-12-31")).toEqual([{ year: 2022, at: 0 }]);
});
