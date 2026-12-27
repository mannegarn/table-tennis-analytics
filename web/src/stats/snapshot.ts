// What the lists show: the ratings of today, or as they stood at the end of a past month.
// A past month has the same shape as today, so everything that draws the lists works for both.

import type { Gender, GenderBoard, HistoryPoint, LeaderboardData, MonthData, Player } from "@/data/types";

export interface PastMonth {
  /** e.g. "2024-05". */
  month: string;
  /** Its last day. */
  end: string;
}

export interface Snapshot {
  data: LeaderboardData;
  /** Null for today. */
  past: PastMonth | null;
}

/**
 * The boards of a past month: its numbers, with the names, photos and countries of today.
 * Its last day takes the place of the latest match, so "active" is counted back from there.
 * The file has no ages, on purpose (src/data/schema.ts), so the age of now goes too.
 */
export function pastSnapshot(today: LeaderboardData, file: MonthData): Snapshot {
  const board = (gender: Gender): GenderBoard => {
    const known = new Map(today[gender].players.map((player) => [player.player_sk, player]));
    const lists = file[gender];
    const players = lists.player_sk.flatMap((playerSk, i): Player[] => {
      const player = known.get(playerSk);
      if (!player) return [];
      return [
        {
          ...player,
          rank: i + 1,
          age: null,
          // Every list is as long as player_sk (real-data.test.ts).
          rating: lists.rating[i]!,
          rd: lists.rd[i]!,
          trend: lists.trend[i]!,
          peak_rating: lists.peak_rating[i]!,
          peak_date: lists.peak_date[i]!,
          matches: lists.matches[i]!,
          wins: lists.wins[i]!,
          losses: lists.losses[i]!,
          win_pct: lists.win_pct[i]!,
          last_match_date: lists.last_match_date[i]!,
        },
      ];
    });
    return { latest_match_date: file.end, players };
  };
  return {
    data: { ...today, men: board("men"), women: board("women") },
    past: { month: file.month, end: file.end },
  };
}

/** The matches up to a day, that day included. A match without a date cannot be placed, so it is left out. */
export function pointsUntil(points: HistoryPoint[], end: string): HistoryPoint[] {
  return points.filter(({ date }) => date !== null && date <= end);
}

/** "2024-01" up to "2024-12". */
export function monthsOfYear(year: string): string[] {
  return Array.from({ length: 12 }, (_, i) => `${year}-${String(i + 1).padStart(2, "0")}`);
}

/** The years with at least one month, the oldest first. */
export function yearsOf(months: readonly string[]): string[] {
  return [...new Set(months.map((month) => month.slice(0, 4)))];
}

/** The months before and after this one, or null at an end. months is oldest first. */
export function neighbours(months: readonly string[], month: string): { before: string | null; after: string | null } {
  const place = months.indexOf(month);
  if (place < 0) return { before: null, after: null };
  return { before: months[place - 1] ?? null, after: months[place + 1] ?? null };
}
