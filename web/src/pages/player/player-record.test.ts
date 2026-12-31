import { describe, expect, it } from "vitest";
import type { HistoryPoint } from "@/data/types";
import {
  byLeague,
  byRound,
  byTable,
  byTeam,
  byUnit,
  clutchRate,
  highlights,
  longestStreak,
  recordChance,
} from "./player-record";

function point(changes: Partial<HistoryPoint>): HistoryPoint {
  return {
    date: "2026-01-01",
    rating: 1500,
    rd: 80,
    delta: 0,
    result: "W",
    score: "3-0",
    opponent: `Player ${changes.opponent_sk ?? "x"}`,
    opponent_org: null,
    opponent_sk: "x",
    event: "Event",
    event_sk: "1",
    league: "wtt",
    competition: "WTT Feeder",
    team: false,
    round: "R32",
    expected_win: 0.5,
    match_rd: 80,
    before: [1500, 1500],
    ...changes,
  };
}

/** Several matches against one opponent, e.g. series("a", "WWL", 0.5). */
function series(sk: string, results: string, chance: number): HistoryPoint[] {
  return [...results].map((r) => point({ opponent_sk: sk, result: r as HistoryPoint["result"], expected_win: chance }));
}

describe("longestStreak", () => {
  it("takes the first of the longest, and names who ended it", () => {
    const list = series("a", "WWWWWWLWWWWWWNW", 0.5).map((p, i) => ({ ...p, opponent: `Player ${i}` }));
    expect(longestStreak(list)).toMatchObject({ wins: 6, endedBy: "Player 6" });
  });

  it("has nobody to name while it still runs", () => {
    expect(longestStreak(series("a", "LWWWWW", 0.5))).toMatchObject({ wins: 5, endedBy: null });
  });

  it("leaves out a short one", () => {
    expect(longestStreak(series("a", "WWWWLWWWW", 0.5))).toBeNull();
    expect(longestStreak([])).toBeNull();
  });
});

describe("clutchRate", () => {
  const count = (won: number, played: number, expected: number) =>
    clutchRate({ won, played, expected, other_played: 20, other_won: 18 });

  it("compares with the expected wins, not with the other matches", () => {
    expect(count(20, 40, 20)).toEqual({ percent: 50, expected: 50, verdict: "usual" });
  });

  it("only calls it better or worse if luck alone would rarely do that", () => {
    // 40 matches at 50% are off by about 3 wins on average, so 5 is luck and 6 is rare.
    expect(count(21, 40, 20)?.verdict).toBe("usual");
    expect(count(25, 40, 20)?.verdict).toBe("maybe-better");
    expect(count(15, 40, 20)?.verdict).toBe("maybe-worse");
    expect(count(26, 40, 20)?.verdict).toBe("better");
    expect(count(14, 40, 20)?.verdict).toBe("worse");
  });

  it("gives no win rate with too few", () => {
    expect(count(4, 4, 2)).toBeNull();
    expect(count(5, 5, 2.5)).not.toBeNull();
  });
});

describe("byUnit", () => {
  const matches = [point({}), point({ result: "L" }), point({ result: "D" })];

  it("has matches, sets and points, and no draws in the win %", () => {
    const rows = byUnit(matches, {
      sets: { matches: 3, won: 6, lost: 4 },
      points: { matches: 2, won: 55, lost: 45 },
    });
    expect(rows.map((r) => [r.label, r.wins, r.losses, r.percent])).toEqual([
      ["Matches", 1, 1, 50],
      ["Sets", 6, 4, 60],
      ["Points", 55, 45, 55],
    ]);
  });

  it("leaves out what is not known for any match", () => {
    expect(byUnit(matches, { sets: { matches: 3, won: 6, lost: 4 } }).map((r) => r.label)).toEqual(["Matches", "Sets"]);
    expect(byUnit(matches, undefined).map((r) => r.label)).toEqual(["Matches"]);
  });
});

describe("byLeague", () => {
  it("puts German competitions in one row, most matches first", () => {
    const rows = byLeague([
      point({ league: "wtt" }),
      point({ league: "ttbl", result: "L" }),
      point({ league: "ttbl_damen" }),
    ]);
    expect(rows.map((r) => [r.label, r.wins, r.losses])).toEqual([
      ["German competitions", 1, 1],
      ["WTT + ITTF", 1, 0],
    ]);
  });
});

describe("byTable", () => {
  it("compares each brand with the win chances there, most matches first", () => {
    const on = (table: string, results: string, chance: number) =>
      series("a", results, chance).map((p) => ({ ...p, table }));
    const rows = byTable([...on("Stag", "WWLLL", 0.5), ...on("DHS", "WWWWLD", 0.9), ...series("b", "WWWWWW", 0.5)]);
    expect(rows.map(({ label, wins, losses }) => [label, wins, losses])).toEqual([
      ["DHS", 4, 1],
      ["Stag", 2, 3],
    ]);
    // The draw is in neither of the two rates.
    expect(rows.map(({ percent, expected }) => [percent, Math.round(expected)])).toEqual([
      [80, 90],
      [40, 50],
    ]);
  });

  it("leaves out a brand with only a few matches", () => {
    expect(byTable(series("a", "WWWW", 0.5).map((p) => ({ ...p, table: "Andro" })))).toEqual([]);
  });
});

describe("a draw", () => {
  it("shows on its line, but is not in the player's win %", () => {
    const [row] = byLeague([point({}), point({}), point({ result: "L" }), point({ result: "D" })]);
    expect(row).toMatchObject({ wins: 2, losses: 1, draws: 1 });
    expect(row?.percent).toBeCloseTo(66.67);
    expect(byLeague([point({ result: "D" })])[0]).toMatchObject({ draws: 1, percent: null });
  });

  it("does count for the team, which played and did not win", () => {
    const team = { team: true, round: "LEAGUE", league: "ttbl_damen" };
    const { team: rows } = byTeam([
      point({ ...team, team_match: 1, team_result: "W" }),
      point({ ...team, team_match: 2, team_result: "D" }),
    ]);
    expect(rows[0]).toMatchObject({ wins: 1, draws: 1, percent: 50 });
  });
});

describe("byRound", () => {
  it("leaves team matches out, also team finals", () => {
    const points = [
      point({ round: "F" }),
      point({ round: "F", result: "L" }),
      point({ round: "F", team: true }),
      point({ round: "LEAGUE", team: true, result: "L" }),
      point({ round: "BRONZE" }),
    ];
    const rows = byRound(points);
    expect(rows.map((r) => [r.label, r.wins, r.losses])).toEqual([
      ["Finals", 1, 1],
      ["Other rounds", 1, 0],
    ]);
  });
});

describe("byTeam", () => {
  const rows = (list: ReturnType<typeof byTeam>["own"]): unknown[] =>
    list.map((r) => [r.label, r.wins, r.draws, r.losses]);
  const team = (team_match: number, result: "W" | "L", team_result: "W" | "L" | "D" | null, more = {}): HistoryPoint =>
    point({ team: true, round: "LEAGUE", league: "ttbl", result, team_match, team_result, ...more });

  it("counts a team match once, however many singles the player had in it", () => {
    const rates = byTeam([team(1, "W", "L"), team(1, "W", "L"), team(2, "L", "W"), point({ round: "F" })]);
    expect(rows(rates.own)).toEqual([["All team events", 2, 0, 1]]);
    expect(rows(rates.team)).toEqual([["All team events", 1, 0, 1]]);
    expect(rates.unknown).toBe(0);
  });

  it("has the same rows on both sides, with draws and unknown results apart", () => {
    const rates = byTeam([team(1, "W", "D"), team(2, "W", "W"), team(3, "L", null, { league: "wtt", round: "F" })]);
    expect(rows(rates.own)).toEqual([
      ["All team events", 2, 0, 1],
      ["German competitions", 2, 0, 0],
      ["WTT + ITTF", 0, 0, 1],
      ["Team finals", 0, 0, 1],
    ]);
    expect(rows(rates.team)).toEqual([
      ["All team events", 1, 1, 0],
      ["German competitions", 1, 1, 0],
      ["WTT + ITTF", 0, 0, 0],
      ["Team finals", 0, 0, 0],
    ]);
    expect(rates.unknown).toBe(1);
  });

  it("is empty for a player with no team matches", () => {
    expect(byTeam([point({})])).toEqual({ own: [], team: [], unknown: 0 });
  });
});

describe("recordChance", () => {
  it("gives the same answers as record_chance in app/lib/surprises.py", () => {
    expect(recordChance([0.5, 0.5, 0.5], 3)).toBeCloseTo(0.125);
    expect(recordChance([0.3, 0.3, 0.3], 3)).toBeCloseTo(0.027);
    expect(recordChance([0.8, 0.8, 0.8], 1)).toBeCloseTo(0.104);
  });
});

describe("highlights", () => {
  it("finds one-sided and surprising opponents", () => {
    const found = highlights([
      ...series("expected-win", "WWWWWW", 0.95),
      ...series("overachieved", "WWWW", 0.3),
      ...series("nemesis", "LLLLL", 0.1),
      ...series("underachieved", "LLL", 0.8),
    ]);
    expect(found.dominant?.sk).toBe("expected-win");
    expect(found.better?.sk).toBe("overachieved");
    expect(found.toughest?.sk).toBe("nemesis");
    expect(found.worse?.sk).toBe("underachieved");
    expect(found.upsetWin?.opponent_sk).toBe("overachieved");
    expect(found.upsetLoss?.opponent_sk).toBe("underachieved");
  });

  it("never shows one opponent as both dominant and better than expected", () => {
    const points = [...series("a", "WWWWWW", 0.3), ...series("b", "WWWW", 0.4)];
    const found = highlights(points);
    expect([found.dominant?.sk, found.better?.sk]).toEqual(["a", "b"]);
    expect(highlights(series("a", "WWWWWW", 0.3)).better).toBeNull();
  });

  it("leaves out surprises where a rating was still uncertain", () => {
    const found = highlights([
      point({ opponent_sk: "unsure", expected_win: 0.05, match_rd: 100.1 }),
      point({ opponent_sk: "sure", expected_win: 0.3, match_rd: 100 }),
      point({ opponent_sk: "unknown", result: "L", expected_win: 0.95, match_rd: null }),
    ]);
    expect(found.upsetWin?.opponent_sk).toBe("sure");
    expect(found.upsetLoss).toBeNull();
  });

  it("finds nothing in too few or even matches", () => {
    const found = highlights([...series("a", "WW", 0.5), ...series("b", "L", 0.496)]);
    expect(Object.values(found).every((value) => value === null)).toBe(true);
  });
});
