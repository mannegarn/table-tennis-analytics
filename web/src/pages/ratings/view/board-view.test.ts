import { describe, expect, it } from "vitest";
import type { GenderBoard, Player } from "@/data/types";
import { activeFilterCount, type Filters, matchesFilters, noFilters } from "@/stats/player-filters";
import { boardView, shownView, sortPlayers, type ViewState } from "./board-view";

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
  hideInactive: true,
  sort: "rating",
  dir: "desc",
  filters: noFilters(),
  month: null,
  ...over,
});

const filters = (over: Partial<Filters>): Filters => ({ ...noFilters(), ...over });

const names = (shown: { player: Player }[]): string[] => shown.map((s) => s.player.name);

describe("boardView", () => {
  it("keeps rating order by default and drops inactive players", () => {
    const shown = boardView(board, view());
    expect(shown.length).toBe(4);
    expect(names(shown)).toEqual(["A", "B", "C", "D"]);
    expect(shown.map((s) => s.ratingRank)).toEqual([1, 2, 3, 4]);
  });

  it("ranks inactive players too when they are shown", () => {
    const shown = boardView(board, view({ hideInactive: false }));
    expect(names(shown)).toEqual(["A", "B", "Old", "C", "D"]);
    expect(shown.find((s) => s.player.name === "C")?.ratingRank).toBe(4);
  });

  it("keeps the rating rank when sorted another way", () => {
    const shown = boardView(board, view({ sort: "matches", dir: "desc" }));
    expect(names(shown)).toEqual(["C", "A", "B", "D"]);
    expect(shown.map((s) => s.ratingRank)).toEqual([3, 1, 2, 4]);
  });

  it("sorts by peak rating, highest first, keeping the rating rank", () => {
    // A, New (<5 matches), B, Old (inactive), C, D: the peak order differs from the rating order.
    const peakOf = [2450, 2700, 2500, 2600, 2300, 2480];
    const peaks = { ...board, players: board.players.map((p, i) => ({ ...p, peak_rating: peakOf[i] ?? 0 })) };
    const shown = boardView(peaks, view({ sort: "peak_rating", dir: "desc" }));
    expect(names(shown)).toEqual(["B", "D", "A", "C"]);
    expect(shown.map((s) => s.ratingRank)).toEqual([2, 4, 1, 3]);
    const low = boardView(peaks, view({ sort: "peak_rating", dir: "asc" }));
    expect(names(low)).toEqual(["C", "A", "D", "B"]);
  });

  it("keeps the rating order for equal values", () => {
    const shown = boardView(board, view({ sort: "win_pct", dir: "desc" }));
    expect(shown.length).toBe(4);
    expect(names(shown)).toEqual(["B", "A", "C", "D"]);
    const top2 = boardView(board, view({ sort: "trend", dir: "desc" })).slice(0, 2);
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
    const shown = boardView(board, view({ filters: filters({ minMatches: 1 }) }));
    expect(shown.length).toBe(5);
    expect(names(shown)).toEqual(["A", "New", "B", "C", "D"]);
    expect(shown.map((s) => s.ratingRank)).toEqual([1, 2, 3, 4, 5]);
  });

  it("keeps the real rating rank after filtering", () => {
    const shown = boardView(board, view({ filters: filters({ hands: ["Left"] }) }));
    expect(shown.length).toBe(2);
    expect(names(shown)).toEqual(["A", "C"]);
    expect(shown.map((s) => s.ratingRank)).toEqual([1, 3]);
  });

  it("drops unknown values once a list filter is on", () => {
    const unknown = player("U", { style: "Unknown" });
    expect(matchesFilters(unknown, filters({ styles: ["Attacker"] }))).toBe(false);
    expect(matchesFilters(unknown, filters({ styles: [] }))).toBe(true);
  });

  it("filters by age range, inclusive, and drops missing ages", () => {
    const shown = boardView(board, view({ filters: filters({ ageMin: 19, ageMax: 29 }) }));
    expect(names(shown)).toEqual(["B", "C"]);
    expect(matchesFilters(player("x", { age: null }), filters({ ageMax: 40 }))).toBe(false);
  });

  it("filters by the highest ±, as the row shows it, and keeps the real rating rank", () => {
    const rds = [80.4, 60, 80.6, 60, 79, 250];
    const sure = { ...board, players: board.players.map((p, i) => ({ ...p, rd: rds[i] ?? 0 })) };
    const shown = boardView(sure, view({ filters: filters({ maxRd: 80 }) }));
    // A is ±80 on the list. B is ±81.
    expect(names(shown)).toEqual(["A", "C"]);
    expect(shown.map((s) => s.ratingRank)).toEqual([1, 3]);
    expect(shown.length).toBe(2);
    expect(activeFilterCount(filters({ maxRd: 80 }))).toBe(1);
  });

  it("filters by minimum rating (rounded whole number) and keeps the real rating rank", () => {
    const rated = {
      ...board,
      players: board.players.map((p, i) => ({ ...p, rating: [2400, 2350, 2199.6, 2250, 2199.4, 2100][i] ?? 2000 })),
    };
    const shown = boardView(rated, view({ filters: filters({ minRating: 2200 }) }));
    // B rounds to 2200 (kept); C rounds to 2199 (dropped).
    expect(names(shown)).toEqual(["A", "B"]);
    expect(shown.map((s) => s.ratingRank)).toEqual([1, 2]);
    expect(activeFilterCount(filters({ minRating: 2200 }))).toBe(1);
  });

  it("combines filters with AND, and values in one list with OR", () => {
    const f = filters({ orgs: ["GER", "JPN"], hands: ["Left"] });
    expect(matchesFilters(player("x", { org: "JPN", hand: "Left" }), f)).toBe(true);
    expect(matchesFilters(player("x", { org: "JPN", hand: "Right" }), f)).toBe(false);
    expect(matchesFilters(player("x", { org: "CHN", hand: "Left" }), f)).toBe(false);
    expect(activeFilterCount(f)).toBe(2);
  });
});

describe("shownView", () => {
  const aged = { sort: "age", dir: "desc", filters: filters({ ageMin: 18, hands: ["Left"] }) } as const;

  it("leaves the view of today as it is", () => {
    const today = view(aged);
    expect(shownView(today)).toBe(today);
  });

  it("drops the age filter and the order by age in a past month, and nothing else", () => {
    const past = view({ ...aged, month: "2024-05" });
    expect(shownView(past)).toEqual(view({ month: "2024-05", filters: filters({ hands: ["Left"] }) }));
    // They wait in the view for the way back to today.
    expect(past.filters.ageMin).toBe(18);
    expect(shownView(view({ sort: "trend", dir: "asc", month: "2024-05" })).sort).toBe("trend");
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
