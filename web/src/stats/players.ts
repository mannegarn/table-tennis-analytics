// Who counts as active, and the rank on the default list. Shared by every page
// that shows a rank, so "#3" means the same everywhere.

import type { Gender, GenderBoard, LeaderboardData, Player, PlayerEntry } from "@/data/types";
import { countOf, formatWhole } from "@/lib/format";

export const GENDERS = ["men", "women"] as const satisfies readonly Gender[];
export const GENDER_LABEL: Record<Gender, string> = { men: "Men", women: "Women" };
/** Which lists are on screen: both side by side, or just one. */
export const SHOWS = ["both", ...GENDERS] as const;
export type Show = (typeof SHOWS)[number];
/** As in "the men's list". */
export const GENDER_OWN: Record<Gender, string> = { men: "men's", women: "women's" };

/** Fewest rated matches for a place on the default list. */
export const DEFAULT_MIN_MATCHES = 5;

export const INACTIVE_DAYS = 365;

/** Highest ± of a rating that counts as sure: for upsets, rises and records, and for the mark on the
    Ratings page. Above it a rating is still a rough guess. It takes about 20 to 30 matches to get
    below it. The same as MAX_RD in app/lib/recent.py. */
export const MAX_SURE_RD = 100;
const DAY_MS = 24 * 60 * 60 * 1000;

/** Days from a player's last match to the latest match in the data. */
export function daysWithoutMatch(player: Player, latestMatchDate: string | null): number {
  if (!latestMatchDate) return 0;
  if (!player.last_match_date) return Number.POSITIVE_INFINITY;
  return (Date.parse(latestMatchDate) - Date.parse(player.last_match_date)) / DAY_MS;
}

/** Active = a match within INACTIVE_DAYS of the latest match in the data. */
export function isActive(player: Player, latestMatchDate: string | null): boolean {
  return daysWithoutMatch(player, latestMatchDate) <= INACTIVE_DAYS;
}

/** Why a player has no rank on the default list. */
export function noRankReason(player: Player): string {
  return player.matches < DEFAULT_MIN_MATCHES
    ? `Fewer than ${DEFAULT_MIN_MATCHES} matches`
    : `No match in ${INACTIVE_DAYS} days`;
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

type Results = Pick<Player, "matches" | "wins" | "losses">;

/** Matches without a winner. The win % leaves them out, so the pages show how many there are. */
const draws = ({ matches, wins, losses }: Results): number => matches - wins - losses;

/** "200 W / 29 L", with "/ 1 D" only for a player with a draw. */
export function recordText(player: Results): string {
  const drawn = draws(player);
  return `${formatWhole(player.wins)} W / ${formatWhole(player.losses)} L${drawn > 0 ? ` / ${drawn} D` : ""}`;
}

/** The same in words: "7 wins, 1 loss". */
export function recordWords(player: Results): string {
  const drawn = draws(player);
  const parts = [countOf(player.wins, "win", "wins"), countOf(player.losses, "loss", "losses")];
  if (drawn > 0) parts.push(countOf(drawn, "draw", "draws"));
  return parts.join(", ");
}
