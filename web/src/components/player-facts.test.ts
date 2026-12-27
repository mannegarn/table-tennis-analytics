import { expect, it } from "vitest";
import type { LeaderboardData, PlayerEntry } from "@/data/types";
import { playerStats } from "./player-facts";

const board = { latest_match_date: "2026-12-20", players: [] };
const data: LeaderboardData = { snapshot: {}, min_matches: 1, trend_days: 90, months: [], men: board, women: board };

function form(last_match_date: string, trend: number): (string | undefined)[] {
  const player = {
    gender: "men",
    rating: 2000,
    rd: 80,
    trend,
    peak_rating: 2000,
    peak_date: null,
    matches: 10,
    wins: 5,
    losses: 5,
    win_pct: 50,
    last_match_date,
  } as PlayerEntry;
  const stat = playerStats(player, { value: "#1", note: "" }, data).find(({ label }) => label === "Form");
  return [stat?.value, stat?.note];
}

it("shows the form only for a player with a match in that time, counted like the export", () => {
  // 90 days before 20 December is 21 September. The export starts the day after.
  expect(form("2026-09-22", 12)).toEqual(["▲ 12.0", "Last 90 days"]);
  expect(form("2026-09-22", 0)).toEqual(["±0", "Last 90 days"]);
  expect(form("2026-09-21", 0)).toEqual(["None", "No match in 90 days"]);
});
