import { describe, expect, it } from "vitest";
import type { EventData } from "@/data/types";
import {
  biggestUpsets,
  type EventMatch,
  type EventPlayer,
  finalRounds,
  hasTeamAndSingles,
  inOneList,
  matchesOf,
  mostGained,
  mostLost,
  mostWon,
  roundNote,
  tallies,
} from "./event-matches";

const player = (name: string, sure = true): EventPlayer => ({
  player_sk: name,
  name,
  flag_url: null,
  photo_url: null,
  sure,
});
const [ann, bea, cat, dee] = [player("Ann"), player("Bea"), player("Cat"), player("Dee")];

function match(over: Partial<EventMatch>): EventMatch {
  return {
    date: "2026-01-01",
    round: "R16",
    team: false,
    winner: ann,
    loser: bea,
    draw: false,
    score: "3-1",
    chance: 0.5,
    winnerChange: 10,
    loserChange: -10,
    sure: true,
    ...over,
  };
}

const times = (n: number, over: Partial<EventMatch>): EventMatch[] => Array.from({ length: n }, () => match(over));

describe("the matches in the file", () => {
  const data: EventData = {
    event_sk: "1",
    name: "Event",
    league: "wtt",
    competition: "Feeder",
    start: "2026-01-01",
    end: "2026-01-02",
    city: null,
    country: null,
    iso: null,
    in_progress: false,
    max_rd: 100,
    players: [ann, bea],
    titles: { men: null, women: null },
    men: [],
    women: [["2026-01-02", "F", 0, 1, 0, 0, "4-2", 0.25, 12.5, -11, 1]],
  };

  it("get a name for each part", () => {
    expect(matchesOf(data, "men")).toEqual([]);
    expect(matchesOf(data, "women")).toEqual([
      {
        date: "2026-01-02",
        round: "F",
        team: false,
        winner: bea,
        loser: ann,
        draw: false,
        score: "4-2",
        chance: 0.25,
        winnerChange: 12.5,
        loserChange: -11,
        sure: true,
      },
    ]);
  });
});

describe("per player", () => {
  it("counts wins, losses and rating, and a draw as neither won nor lost", () => {
    const [first, second] = tallies([
      match({}),
      match({ winner: bea, loser: ann, winnerChange: 4, loserChange: -5 }),
      match({ draw: true, winnerChange: 1, loserChange: -1 }),
    ]);
    expect(first).toEqual({ player: ann, won: 1, lost: 1, played: 3, gained: 6 });
    expect(second).toEqual({ player: bea, won: 1, lost: 1, played: 3, gained: -7 });
  });

  it("lists the most wins first, then the fewest losses, and nobody with one or two wins", () => {
    const players = tallies([
      ...times(3, { winner: ann, loser: dee }),
      ...times(1, { winner: dee, loser: ann }),
      ...times(3, { winner: bea, loser: dee }),
      ...times(2, { winner: cat, loser: dee }),
    ]);
    expect(mostWon(players).map((p) => p.player.name)).toEqual(["Bea", "Ann"]);
  });

  it("leaves out gains of a new rating, of fewer than three matches, and of nothing", () => {
    const fresh = player("Eve", false);
    const players = tallies([
      ...times(3, { winner: ann, loser: dee, winnerChange: 5 }),
      ...times(3, { winner: fresh, loser: dee, winnerChange: 90 }),
      ...times(2, { winner: bea, loser: dee, winnerChange: 40 }),
      ...times(3, { winner: cat, loser: dee, winnerChange: 0.1 }),
    ]);
    expect(mostGained(players).map((p) => [p.player.name, p.gained])).toEqual([["Ann", 15]]);
  });

  it("lists losses by the same rules, the largest first", () => {
    const fresh = player("Eve", false);
    const players = tallies([
      ...times(3, { loser: bea, loserChange: -5 }),
      ...times(3, { loser: cat, loserChange: -20 }),
      ...times(3, { loser: fresh, loserChange: -90 }),
      ...times(2, { loser: dee, loserChange: -40 }),
    ]);
    expect(mostLost(players).map((p) => [p.player.name, p.gained])).toEqual([
      ["Cat", -60],
      ["Bea", -15],
    ]);
  });
});

describe("the round of a match", () => {
  const [single, team] = [match({ round: "F" }), match({ round: "F", team: true })];

  it("says which final it is at an event with singles and team matches", () => {
    const both = hasTeamAndSingles([single, team]);
    expect(roundNote(single, both)).toBe("Final");
    expect(roundNote(team, both)).toBe("Final · Team match");
  });

  it("does not say it where every match is a team match", () => {
    expect(roundNote(team, hasTeamAndSingles([team, team]))).toBe("Final");
    expect(roundNote(match({ round: "LEAGUE", team: true, draw: true }), false)).toBe("Draw");
  });
});

describe("the biggest upsets", () => {
  it("are the lowest chances, without draws, unsure ratings and an even match", () => {
    const found = biggestUpsets([
      match({ chance: 0.3 }),
      match({ chance: 0.1 }),
      match({ chance: 0.05, sure: false }),
      match({ chance: 0.02, draw: true }),
      match({ chance: 0.496 }), // Shown as 50%.
    ]);
    expect(found.map((m) => m.chance)).toEqual([0.1, 0.3]);
  });
});

describe("the final rounds", () => {
  const names = (matches: EventMatch[]) => finalRounds(matches).map((r) => [r.name, r.matches.length]);

  it("go up to the final, and leave out a round that is not there and team matches", () => {
    expect(
      names([
        match({ round: "F" }),
        match({ round: "SF" }),
        match({ round: "SF", winner: bea }),
        match({ round: "QF", team: true }),
        match({ round: "R16" }),
      ]),
    ).toEqual([
      ["Semi-finals", 2],
      ["Final", 1],
    ]);
    expect(finalRounds([match({ round: "LEAGUE", team: true })])).toEqual([]);
  });

  it("leave out qualifying matches that the source calls semi-final or quarter-final too", () => {
    const other = [player("X1"), player("X2")] as const;
    const real = [
      ...[ann, bea, cat, dee].map((winner) => match({ round: "QF", winner, loser: other[0] })),
      match({ round: "SF", winner: ann, loser: cat }),
      match({ round: "SF", winner: bea, loser: dee }),
      match({ round: "F", winner: ann, loser: bea }),
    ];
    const extra = [
      match({ round: "QF", winner: other[0], loser: other[1] }),
      match({ round: "SF", winner: other[1], loser: other[0] }),
    ];
    expect(finalRounds([...extra, ...real])).toEqual(finalRounds(real));
  });

  it("show every match of an event with more than one final", () => {
    expect(names([...times(3, { round: "SF" }), ...times(2, { round: "F" })])).toEqual([
      ["Semi-finals", 3],
      ["Finals", 2],
    ]);
  });
});

describe("the men and the women in one list", () => {
  it("goes by date, with the men first on the same day", () => {
    const on = (date: string) => match({ date });
    const [first, second, third] = ["2026-01-01", "2026-01-02", "2026-01-03"] as const;
    const men = { name: "men", matches: [on(second), on(third)] };
    const women = { name: "women", matches: [on(first), on(second), on(second)] };
    expect(inOneList([men, women]).map(([{ date }, { name }]) => [date, name])).toEqual([
      [first, "women"],
      [second, "men"],
      [second, "women"],
      [second, "women"],
      [third, "men"],
    ]);
    expect(inOneList([women]).map(([m]) => m)).toEqual(women.matches);
  });
});
