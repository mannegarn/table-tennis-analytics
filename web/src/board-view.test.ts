import { describe, expect, it } from "vitest";

import {
  activeFilterCount,
  boardView,
  type Filters,
  isActive,
  matchesFilters,
  noFilters,
  sortPlayers,
  type ViewState,
} from "./board-view";
import type { GenderBoard, Player } from "./types";

/** A player with sensible defaults; only the fields a test cares about change. */
function player(name: string, over: Partial<Player> = {}): Player {
  return {
    rank: 0,
    player_sk: name,
    name,
    org: "GER",
    country: "Germany",
    continent: "Europe",
    flag_url: null,
    photo_url: null,
    rating: 2000,
    rd: 70,
    trend: 0,
    peak_rating: 2000,
    peak_date: null,
    matches: 50,
    wins: 25,
    losses: 25,
    win_pct: 50,
    style: "Attacker",
    grip: "Shakehand",
    hand: "Right",
    age: 25,
    last_match_date: "2026-11-01",
    ...over,
  };
}

// In rating order, as the JSON is.
const board: GenderBoard = {
  latest_match_date: "2026-12-01",
  players: [
    player("A", { rating: 2400, age: 30, win_pct: 70, matches: 100, trend: -5, hand: "Left" }),
    player("New", { rating: 2350, age: 21, win_pct: 100, matches: 2, trend: 20 }),
    player("B", { rating: 2300, age: 19, win_pct: 80, matches: 40, trend: 30 }),
    player("Old", { rating: 2250, age: 35, last_match_date: "2024-06-01" }),
    player("C", { rating: 2200, age: 19, win_pct: 60, matches: 200, trend: 10, hand: "Left" }),
    player("D", { rating: 2100, age: null, win_pct: 55, matches: 10, trend: 0 }),
  ],
};

const view = (over: Partial<ViewState> = {}): ViewState => ({
  show: "both",
  limit: "all",
  hideInactive: true,
  sort: "rating",
  dir: "desc",
  filters: noFilters(),
  ...over,
});

const filters = (over: Partial<Filters>): Filters => ({ ...noFilters(), ...over });

const names = (shown: { player: Player }[]): string[] => shown.map((s) => s.player.name);

describe("isActive", () => {
  it("counts a match within 365 days of the latest match as active", () => {
    expect(isActive(player("x", { last_match_date: "2025-12-02" }), "2026-12-01")).toBe(true);
    expect(isActive(player("x", { last_match_date: "2025-11-30" }), "2026-12-01")).toBe(false);
  });

  it("treats a player with no match date as inactive", () => {
    expect(isActive(player("x", { last_match_date: null }), "2026-12-01")).toBe(false);
  });
});

describe("boardView", () => {
  it("keeps rating order by default and drops inactive players", () => {
    const { poolSize, shown } = boardView(board, view());
    expect(poolSize).toBe(4);
    expect(names(shown)).toEqual(["A", "B", "C", "D"]);
    expect(shown.map((s) => s.ratingRank)).toEqual([1, 2, 3, 4]);
  });

  it("ranks inactive players too when they are shown", () => {
    const { shown } = boardView(board, view({ hideInactive: false }));
    expect(names(shown)).toEqual(["A", "B", "Old", "C", "D"]);
    expect(shown.find((s) => s.player.name === "C")?.ratingRank).toBe(4);
  });

  it("keeps the rating rank when sorted another way", () => {
    const { shown } = boardView(board, view({ sort: "matches", dir: "desc" }));
    expect(names(shown)).toEqual(["C", "A", "B", "D"]);
    expect(shown.map((s) => s.ratingRank)).toEqual([3, 1, 2, 4]);
  });

  it("sorts by peak rating, highest first, keeping the rating rank", () => {
    // A, New (<5 matches), B, Old (inactive), C, D: the peak order differs from the rating order.
    const peakOf = [2450, 2700, 2500, 2600, 2300, 2480];
    const peaks = { ...board, players: board.players.map((p, i) => ({ ...p, peak_rating: peakOf[i] ?? 0 })) };
    const { shown } = boardView(peaks, view({ sort: "peak_rating", dir: "desc" }));
    expect(names(shown)).toEqual(["B", "D", "A", "C"]);
    expect(shown.map((s) => s.ratingRank)).toEqual([2, 4, 1, 3]);
    const low = boardView(peaks, view({ sort: "peak_rating", dir: "asc" })).shown;
    expect(names(low)).toEqual(["C", "A", "D", "B"]);
  });

  it("sorts first, then cuts to Top N", () => {
    const { poolSize, shown } = boardView(board, view({ limit: 10, sort: "win_pct", dir: "desc" }));
    expect(poolSize).toBe(4);
    expect(names(shown)).toEqual(["B", "A", "C", "D"]);
    const top2 = boardView(board, view({ limit: 10, sort: "trend", dir: "desc" })).shown.slice(0, 2);
    expect(names(top2)).toEqual(["B", "C"]);
  });
});

describe("filters", () => {
  it("applies the default 5-match floor and counts 0 active filters", () => {
    expect(board.players.filter((p) => matchesFilters(p, noFilters())).map((p) => p.name)).toEqual([
      "A",
      "B",
      "Old",
      "C",
      "D",
    ]);
    expect(activeFilterCount(noFilters())).toBe(0);
    expect(activeFilterCount(filters({ minMatches: 1 }))).toBe(1);
  });

  it("includes low-match players and updates ranks when minMatches is lowered to 1", () => {
    const { poolSize, shown } = boardView(board, view({ filters: filters({ minMatches: 1 }) }));
    expect(poolSize).toBe(5);
    expect(names(shown)).toEqual(["A", "New", "B", "C", "D"]);
    expect(shown.map((s) => s.ratingRank)).toEqual([1, 2, 3, 4, 5]);
  });

  it("keeps the real rating rank and cuts to Top N after filtering", () => {
    const { poolSize, shown } = boardView(board, view({ limit: 10, filters: filters({ hands: ["Left"] }) }));
    expect(poolSize).toBe(2);
    expect(names(shown)).toEqual(["A", "C"]);
    expect(shown.map((s) => s.ratingRank)).toEqual([1, 3]);
  });

  it("drops unknown values once a list filter is on", () => {
    const unknown = player("U", { style: "Unknown" });
    expect(matchesFilters(unknown, filters({ styles: ["Attacker"] }))).toBe(false);
    expect(matchesFilters(unknown, filters({ styles: [] }))).toBe(true);
  });

  it("filters by age range, inclusive, and drops missing ages", () => {
    const { shown } = boardView(board, view({ filters: filters({ ageMin: 19, ageMax: 29 }) }));
    expect(names(shown)).toEqual(["B", "C"]);
    expect(matchesFilters(player("x", { age: null }), filters({ ageMax: 40 }))).toBe(false);
  });

  it("combines filters with AND, and values in one list with OR", () => {
    const f = filters({ orgs: ["GER", "JPN"], hands: ["Left"] });
    expect(matchesFilters(player("x", { org: "JPN", hand: "Left" }), f)).toBe(true);
    expect(matchesFilters(player("x", { org: "JPN", hand: "Right" }), f)).toBe(false);
    expect(matchesFilters(player("x", { org: "CHN", hand: "Left" }), f)).toBe(false);
    expect(activeFilterCount(f)).toBe(2);
  });
});

describe("sortPlayers", () => {
  const items = board.players.map((p, i) => ({ player: p, ratingRank: i + 1 }));

  it("breaks ties by rating, in both directions", () => {
    // B and C are both 19; B is rated higher, so B comes first either way.
    expect(names(sortPlayers(items, "age", "asc")).slice(0, 2)).toEqual(["B", "C"]);
    expect(names(sortPlayers(items, "age", "desc")).slice(-3, -1)).toEqual(["B", "C"]);
  });

  it("puts missing ages last in both directions", () => {
    expect(names(sortPlayers(items, "age", "asc")).at(-1)).toBe("D");
    expect(names(sortPlayers(items, "age", "desc")).at(-1)).toBe("D");
  });

  it("does not change the list it was given", () => {
    const before = names(items);
    sortPlayers(items, "matches", "asc");
    expect(names(items)).toEqual(before);
  });
});
