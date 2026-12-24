// Facts about one player, worded the same in the pop-up and on the player's own page.

import type { PlayerEntry } from "@/data/types";
import { formatDate, formatDecimal, formatPercent, formatWhole, formText, titleCase } from "@/lib/format";
import { recordText } from "@/stats/players";

/** "Germany · GER · Age 26". The code is left out when it is the same as the country. */
export function whereText(player: PlayerEntry): string {
  const country = titleCase(player.country);
  const org = player.org && player.org !== player.country ? player.org : null;
  return [country, org, player.age === null ? null : `Age ${player.age}`].filter((part) => part !== null).join(" · ");
}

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
  /** "up" or "down" for the form, else "". */
  className: string;
}

/** The six main numbers. Which rank to show depends on the page, so that comes in. */
export function playerStats(
  player: PlayerEntry,
  rank: { value: string; note: string },
  trendDays: number,
): PlayerStat[] {
  const form = formText(player.trend);
  const stat = (label: string, value: string, note: string, className = ""): PlayerStat => ({
    label,
    value,
    note,
    className,
  });
  return [
    stat("Rating", formatDecimal(player.rating), `±${Math.round(player.rd)}`),
    stat("Rank", rank.value, rank.note),
    stat("Peak", formatDecimal(player.peak_rating), formatDate(player.peak_date)),
    stat("Win %", formatPercent(player.win_pct), recordText(player)),
    stat("Matches", formatWhole(player.matches), `Latest ${formatDate(player.last_match_date)}`),
    stat("Form", form.text, `Last ${trendDays} days`, form.className),
  ];
}
