// Every streak on Records against the history of its player, where the page takes the matches from.
// The files are not in git (make web-data makes them): without them this is skipped, except on GitHub.

import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, it } from "vitest";
import type { HistoryFile, RecordsData } from "@/data/types";
import { longestStreak } from "./streaks";

const DATA = resolve(import.meta.dirname, "../../../public/data");
const present = existsSync(resolve(DATA, "records.json"));
const read = <T>(file: string): T => JSON.parse(readFileSync(resolve(DATA, file), "utf8")) as T;

it.skipIf(!present && !process.env.CI)("every streak on Records is the one in the history of the player", () => {
  const records = read<RecordsData>("records.json");
  const lists = [records.men, records.women].flatMap(({ streaks, losing_streaks }) => [
    { streaks, kind: "wins" as const },
    { streaks: losing_streaks, kind: "losses" as const },
  ]);
  for (const { streaks, kind } of lists) {
    expect(streaks.length).toBeGreaterThan(0);
    for (const { player, length, from, to, ended_by } of streaks) {
      const found = longestStreak(read<HistoryFile>(`history/${player.player_sk}.json`).points, kind);
      expect(found.matches.length, player.name).toBe(length);
      expect(length, player.name).toBeGreaterThanOrEqual(records.min_streak);
      expect([found.matches[0]?.date, found.matches.at(-1)?.date], player.name).toEqual([from, to]);
      expect(found.end?.opponent_sk, player.name).toBe(ended_by?.player_sk);
    }
  }
});
