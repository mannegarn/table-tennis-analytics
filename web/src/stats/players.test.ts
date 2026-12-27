import { describe, expect, it } from "vitest";
import type { LeaderboardData, Player } from "@/data/types";
import { allPlayers, isActive, noRankReason } from "./players";

function player(player_sk: string, extra: Partial<Player> = {}): Player {
  return { player_sk, matches: 50, last_match_date: "2026-12-01", ...extra } as Player;
}

describe("isActive", () => {
  it("counts a match within 365 days of the latest match as active", () => {
    expect(isActive(player("x", { last_match_date: "2025-12-02" }), "2026-12-01")).toBe(true);
    expect(isActive(player("x", { last_match_date: "2025-11-30" }), "2026-12-01")).toBe(false);
  });

  it("treats a player with no match date as inactive", () => {
    expect(isActive(player("x", { last_match_date: null }), "2026-12-01")).toBe(false);
  });
});

describe("noRankReason", () => {
  it("names too few matches first, then the long break", () => {
    expect(noRankReason(player("x", { matches: 4 }))).toBe("Fewer than 5 matches");
    expect(noRankReason(player("x", { matches: 5 }))).toBe("No match in 365 days");
  });
});

describe("allPlayers", () => {
  it("ranks men and women apart, and skips inactive players and those under 5 matches", () => {
    const data: LeaderboardData = {
      snapshot: {},
      min_matches: 1,
      trend_days: 90,
      months: [],
      men: {
        latest_match_date: "2026-12-01",
        players: [
          player("first"),
          player("retired", { last_match_date: "2024-01-01" }),
          player("new", { matches: 4 }),
          player("second", { matches: 5 }),
        ],
      },
      women: { latest_match_date: "2026-12-01", players: [player("top woman")] },
    };
    expect(allPlayers(data).map((p) => [p.player_sk, p.gender, p.defaultRank])).toEqual([
      ["first", "men", 1],
      ["retired", "men", null],
      ["new", "men", null],
      ["second", "men", 2],
      ["top woman", "women", 1],
    ]);
  });
});
