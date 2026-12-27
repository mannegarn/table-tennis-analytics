import { describe, expect, it } from "vitest";
import type { HistoryPoint, LeaderboardData, MonthBoard, Player } from "@/data/types";
import { isActive } from "@/stats/players";
import { monthsOfYear, neighbours, pastSnapshot, pointsUntil, yearsOf } from "./snapshot";

const player = (player_sk: string, over: Partial<Player> = {}): Player => ({
  rank: 1,
  player_sk,
  name: `Player ${player_sk}`,
  org: "GER",
  country: "Germany",
  continent: "Europe",
  flag_url: null,
  photo_url: "https://example.com/photo.png",
  rating: 2500,
  rd: 70,
  trend: 5,
  peak_rating: 2600,
  peak_date: "2026-01-01",
  matches: 300,
  wins: 200,
  losses: 100,
  win_pct: 66.7,
  style: "Attacker",
  grip: "Shakehand",
  hand: "Left",
  age: 25,
  last_match_date: "2026-12-01",
  ...over,
});

const today: LeaderboardData = {
  snapshot: {},
  min_matches: 1,
  trend_days: 90,
  months: ["2024-04", "2024-05"],
  men: { latest_match_date: "2026-12-20", players: [player("1"), player("2"), player("3")] },
  women: { latest_match_date: "2026-12-20", players: [] },
};

const none: MonthBoard = {
  player_sk: [],
  rating: [],
  rd: [],
  trend: [],
  peak_rating: [],
  peak_date: [],
  matches: [],
  wins: [],
  losses: [],
  win_pct: [],
  last_match_date: [],
};
const file = {
  month: "2024-05",
  end: "2024-05-31",
  // Player 2 was first then, and player 3 had not played yet.
  men: {
    player_sk: ["2", "1"],
    rating: [2300, 2200.5],
    rd: [90, 120.4],
    trend: [0, -12.5],
    peak_rating: [2310, 2250],
    peak_date: ["2024-03-02", "2023-01-05"],
    matches: [100, 20],
    wins: [80, 11],
    losses: [20, 8],
    win_pct: [80, 57.9],
    last_match_date: ["2024-05-30", "2023-05-01"],
  },
  women: none,
};

describe("pastSnapshot", () => {
  const { data, past } = pastSnapshot(today, file);

  it("has the order and the numbers of then, with the name and photo of now", () => {
    expect(past).toEqual({ month: "2024-05", end: "2024-05-31" });
    expect(data.men.players.map((p) => [p.player_sk, p.rank, p.rating])).toEqual([
      ["2", 1, 2300],
      ["1", 2, 2200.5],
    ]);
    const { name, photo_url, hand, rd, peak_date, wins } = data.men.players[1] as Player;
    expect({ name, photo_url, hand, rd, peak_date, wins }).toEqual({
      name: "Player 1",
      photo_url: "https://example.com/photo.png",
      hand: "Left",
      rd: 120.4,
      peak_date: "2023-01-05",
      wins: 11,
    });
  });

  it("knows no ages: an age per month would give away the month of birth", () => {
    expect(data.men.players.map((p) => p.age)).toEqual([null, null]);
  });

  it("counts who is active back from the end of the month", () => {
    expect(data.men.players.map((p) => isActive(p, data.men.latest_match_date))).toEqual([true, false]);
  });

  it("leaves the list of today as it was", () => {
    expect(today.men.players.map((p) => p.rating)).toEqual([2500, 2500, 2500]);
  });
});

describe("pointsUntil", () => {
  it("keeps the matches up to and on the last day", () => {
    const points = ["2024-05-30", "2024-05-31", null, "2024-06-01"].map((date) => ({ date }) as HistoryPoint);
    expect(pointsUntil(points, "2024-05-31").map((p) => p.date)).toEqual(["2024-05-30", "2024-05-31"]);
  });
});

describe("years and their months", () => {
  it("lists every year once, and 12 months for each", () => {
    expect(yearsOf(["2022-11", "2022-12", "2023-01"])).toEqual(["2022", "2023"]);
    const months = monthsOfYear("2023");
    expect([months.length, months[0], months[11]]).toEqual([12, "2023-01", "2023-12"]);
  });
});

describe("neighbours", () => {
  const months = ["2023-12", "2024-01", "2024-02"];

  it("gives the months on both sides, and null at the ends", () => {
    expect(neighbours(months, "2024-01")).toEqual({ before: "2023-12", after: "2024-02" });
    expect(neighbours(months, "2023-12")).toEqual({ before: null, after: "2024-01" });
    expect(neighbours(months, "2024-02")).toEqual({ before: "2024-01", after: null });
  });

  it("gives nothing for a month that is not there", () => {
    expect(neighbours(months, "2020-01")).toEqual({ before: null, after: null });
  });
});
