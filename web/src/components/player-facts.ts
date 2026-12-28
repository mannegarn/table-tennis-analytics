// Facts about one player, worded the same in the pop-up and on the player's own page.

import type { LeaderboardData, PlayerEntry } from "@/data/types";
import { formatDate, formatDecimal, formatPercent, formatWhole, formText } from "@/lib/format";
import { plusMinusUrl } from "@/lib/links";
import { daysWithoutMatch, recordText } from "@/stats/players";
import { thinLink } from "./thin-link";

/** "Right-handed · Shakehand · Attacker", leaving out what is unknown. */
export function traitsText(player: PlayerEntry): string {
  const hand = player.hand === "Right" || player.hand === "Left" ? `${player.hand}-handed` : null;
  return [hand, player.grip, player.style]
    .filter((t): t is string => t !== null && t !== "" && t !== "Unknown")
    .join(" · ");
}

export interface PlayerStat {
  label: string;
  value: string;
  /** Small text under the number. */
  note: string;
  /** What the note means, for one that is not clear by itself. */
  explain?: { url: string; label: string };
  /** "up" or "down" for the form, else "". */
  className: string;
}

/** The note as text, or as a link to what it means. */
export const statNote = ({ note, explain }: PlayerStat): string | Node =>
  explain ? thinLink(note, explain.url, explain.label) : note;

/** The six main numbers. Which rank to show depends on the page, so that comes in. */
export function playerStats(
  player: PlayerEntry,
  rank: { value: string; note: string },
  data: LeaderboardData,
): PlayerStat[] {
  const days = data.trend_days;
  // The export gives 0 to a player with no match in this time. "±0" would read as a steady form.
  const form =
    daysWithoutMatch(player, data[player.gender].latest_match_date) >= days
      ? { text: "None", className: "", note: `No match in ${days} days` }
      : { ...formText(player.trend), note: `Last ${days} days` };
  const stat = (label: string, value: string, note: string, className = ""): PlayerStat => ({
    label,
    value,
    note,
    className,
  });
  const sure = `±${Math.round(player.rd)}`;
  return [
    {
      ...stat("Rating", formatDecimal(player.rating), sure),
      explain: { url: plusMinusUrl(), label: `${sure}, how sure the rating is. What this means` },
    },
    stat("Rank", rank.value, rank.note),
    stat("Peak", formatDecimal(player.peak_rating), formatDate(player.peak_date)),
    stat("Win %", formatPercent(player.win_pct), recordText(player)),
    stat("Matches", formatWhole(player.matches), `Latest ${formatDate(player.last_match_date)}`),
    stat("Form", form.text, form.note, form.className),
  ];
}
