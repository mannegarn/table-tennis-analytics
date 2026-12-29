import { expect, it } from "vitest";
import { readLeaderboardFile } from "./leaderboard-file";
import type { LeaderboardFile } from "./types";

it("puts the players together from the lists, in the same order", () => {
  const lists = { player_sk: ["2", "1"], name: ["Bea", "Ann"], age: [null, 26] };
  const file = {
    min_matches: 1,
    men: { latest_match_date: "2026-01-01", players: lists },
    women: { latest_match_date: null, players: { player_sk: [] } },
  } as unknown as LeaderboardFile;
  expect(readLeaderboardFile(file)).toEqual({
    min_matches: 1,
    men: {
      latest_match_date: "2026-01-01",
      players: [
        { player_sk: "2", name: "Bea", age: null },
        { player_sk: "1", name: "Ann", age: 26 },
      ],
    },
    women: { latest_match_date: null, players: [] },
  });
});
