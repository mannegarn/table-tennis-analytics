import { describe, expect, it } from "vitest";
import type { EventMatch, EventPlayer } from "./event-matches";
import { oneIn, titleChance } from "./title-chance";

const player = (name: string): EventPlayer => ({
  player_sk: name,
  name,
  flag_url: null,
  photo_url: null,
  sure: true,
});
const [ann, bea, cat, dee] = [player("Ann"), player("Bea"), player("Cat"), player("Dee")];
const players = [ann, bea, cat, dee];
/** Ann beat Bea. */
const title = { winner: 0, loser: 1, score: "4-1" };

/** A match that Ann won, unless it says otherwise. */
const match = (round: string, over: Partial<EventMatch> = {}): EventMatch => ({
  date: "2026-01-01",
  round,
  team: false,
  winner: ann,
  loser: dee,
  draw: false,
  score: "4-1",
  chance: 0.5,
  winnerChange: 10,
  loserChange: -10,
  sure: true,
  sets: null,
  before: [2000, 2000],
  ...over,
});
const way = [match("QF"), match("SF"), match("F", { loser: bea, chance: 0.4 })];
const chanceOf = (matches: EventMatch[]): unknown => {
  const result = titleChance(players, title, matches);
  return "missing" in result ? result.missing : result.chance;
};

describe("the chance of a title", () => {
  it("is the chances of all wins on the way, multiplied", () => {
    expect(chanceOf(way)).toBeCloseTo(0.1);
    expect(chanceOf([match("QUAL"), match("QUAL"), ...way])).toBeCloseTo(0.025);
  });

  it("leaves out group matches, team matches and matches of others", () => {
    const others = [
      match("GROUP", { sure: false }),
      match("F", { team: true, chance: 0.1 }),
      match("QF", { winner: bea, loser: cat }),
    ];
    expect(chanceOf([...others, ...way])).toBeCloseTo(0.1);
  });

  it("is not known if a match on the way was not rated", () => {
    const [quarter, semi, final] = way as [EventMatch, EventMatch, EventMatch];
    expect(chanceOf([quarter, semi])).toBe("match");
    expect(chanceOf([quarter, final])).toBe("match");
    // Only the final is in the data: nothing says how the winner got there.
    expect(chanceOf([final])).toBe("match");
    expect(chanceOf([])).toBe("match");
  });

  it("tells a start in a later round from an opponent who did not come", () => {
    const before = match("R16", { winner: cat, loser: dee });
    const catInQuarter = match("QF", { winner: bea, loser: cat });
    // Ann and Bea both start in the quarter-final.
    expect(chanceOf([before, catInQuarter, ...way.map((m) => ({ ...m, loser: bea }))])).toBeCloseTo(0.1);
    // Only Ann has no match before it.
    const beaBefore = match("R16", { winner: bea, loser: dee });
    expect(chanceOf([before, beaBefore, catInQuarter, ...way])).toBe("match");
  });

  it("is not known if a rating on the way was a rough guess", () => {
    expect(chanceOf([match("QUAL", { sure: false }), ...way])).toBe("rating");
  });
});

describe("one in so many", () => {
  it.each([
    [0.042, "about 1 in 24"],
    [0.432, "about 1 in 2"],
    [0.00125, "about 1 in 800"],
    [0.00098, "about 1 in 1,000"],
    [0.6, null],
    [0, null],
  ])("%s is %s", (chance, words) => {
    expect(oneIn(chance)).toBe(words);
  });
});
