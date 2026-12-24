// Who counts as active, and the rank on the default list. Shared by every page
// that shows a rank, so "#3" means the same everywhere.

import type { Gender, GenderBoard, LeaderboardData, Player, PlayerEntry } from "@/data/types";

export const GENDERS: readonly Gender[] = ["men", "women"];
export const GENDER_LABEL: Record<Gender, string> = { men: "Men", women: "Women" };
/** As in "the men's list". */
export const GENDER_OWN: Record<Gender, string> = { men: "men's", women: "women's" };

/** Fewest rated matches for a place on the default list. */
export const DEFAULT_MIN_MATCHES = 5;

export const INACTIVE_DAYS = 365;
const DAY_MS = 24 * 60 * 60 * 1000;

/** Active = a match within INACTIVE_DAYS of the latest match in the data. */
export function isActive(player: Player, latestMatchDate: string | null): boolean {
  if (!latestMatchDate) return true;
  if (!player.last_match_date) return false;
  const cutoff = Date.parse(latestMatchDate) - INACTIVE_DAYS * DAY_MS;
  return Date.parse(player.last_match_date) >= cutoff;
}

function entriesForBoard(board: GenderBoard, gender: Gender): PlayerEntry[] {
  let rank = 0;
  return board.players.map((p): PlayerEntry => {
    const qualified = p.matches >= DEFAULT_MIN_MATCHES && isActive(p, board.latest_match_date);
    return { ...p, gender, defaultRank: qualified ? ++rank : null };
  });
}

/** Men and women in one list, each tagged with their gender and default rank. */
export function allPlayers(data: LeaderboardData): PlayerEntry[] {
  return [...entriesForBoard(data.men, "men"), ...entriesForBoard(data.women, "women")];
}
