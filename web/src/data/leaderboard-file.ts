// leaderboard.json has one list per field of a player (all names, all ratings and so on): that is a
// quarter less to download than one object per player. The rest of the site wants the objects.

import type { GenderBoard, LeaderboardData, LeaderboardFile, Player } from "./types";

function board({ players: lists, ...rest }: LeaderboardFile["men"]): GenderBoard {
  const fields = Object.keys(lists) as (keyof Player)[];
  const players = lists.player_sk.map(
    (_, at) => Object.fromEntries(fields.map((field) => [field, lists[field][at]])) as unknown as Player,
  );
  return { ...rest, players };
}

export function readLeaderboardFile(file: LeaderboardFile): LeaderboardData {
  return { ...file, men: board(file.men), women: board(file.women) };
}
