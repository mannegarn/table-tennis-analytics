// One player on a list: rank, photo, name, facts and rating.

import { openOnTap, photoButton } from "@/components/player-pop";
import { flagInList, handMark, styleBadge } from "@/components/player-ui";
import { preloadOnHover } from "@/components/preload-player";
import type { Gender, GenderBoard, Player } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatDate, formatPercent, formatWhole } from "@/lib/format";
import { playerUrl } from "@/lib/links";
import { DEFAULT_MIN_MATCHES, isActive, MAX_SURE_RD, recordText, recordWords } from "@/stats/players";
import type { PopupPlayer } from "./player-popup";
import type { RankedPlayer, ViewState } from "./view/board-view";

/** Rows drawn at a time when the list shows "All". */
export const CHUNK_SIZE = 50;
const PHOTO_SIZE = 72;

/** Opens the pop-up. It grows out of photo, a button that gets the focus back after it. */
export type OpenPlayer = (entry: PopupPlayer, photo: HTMLElement) => void;

/** What is the same for every row. */
export interface RowContext {
  /** The form counts this many days back. */
  trendDays: number;
  openPlayer: OpenPlayer;
  /** For a list where nobody is left. */
  clearFilters: () => void;
}

function trendBadge(trend: number, trendDays: number): HTMLElement {
  const rounded = Math.sign(trend) * Math.round(Math.abs(trend));
  const title = `Change in the last ${trendDays} days`;
  if (rounded === 0) {
    return el("span", { className: "trend flat", text: "±0", attrs: { title } });
  }
  const up = rounded > 0;
  return el("span", {
    className: `trend ${up ? "up" : "down"}`,
    text: `${up ? "▲" : "▼"} ${formatWhole(Math.abs(rounded))}`,
    attrs: { title },
  });
}

/** Under a list with such a rating on it. */
export const UNSURE_NOTE = "Less certain than most, after few matches or a long break.";
/** Judged on the shown number. Someone above it shows their ± with Details off too. */
export const isSure = ({ rd }: Player): boolean => Math.round(rd) <= MAX_SURE_RD;

/** Beside the name of someone who is only on the list with "Show inactive" on. */
function inactiveTag(lastMatch: string | null): HTMLElement {
  const last = lastMatch ? `. The last one was on ${formatDate(lastMatch)}` : "";
  return el("span", {
    className: "inactive-tag",
    text: "Inactive",
    attrs: { title: `No match for more than a year${last}` },
  });
}

/** position is its place on the list, from 1. */
export function playerRow(
  { player, ratingRank }: RankedPlayer,
  position: number,
  { gender, data }: { gender: Gender; data: GenderBoard },
  view: ViewState,
  { trendDays, openPlayer }: RowContext,
): HTMLLIElement {
  // --i staggers the fade-in, so a new batch of rows ripples in from the top.
  const stagger = Math.min((position - 1) % CHUNK_SIZE, 12);
  // The number is always the rating rank, so "3" means the same in any sort.
  // The top 3 are on balls (ratings.css).
  const podium = ratingRank <= 3 ? ` podium rank-${ratingRank}` : "";
  const basePool = view.hideInactive ? "active players" : "all players";
  // Not said for the usual number: that one is in the text under the title.
  const { minMatches } = view.filters;
  const poolText = minMatches === DEFAULT_MIN_MATCHES ? basePool : `${basePool}, ${minMatches}+ matches`;
  const photo = photoButton(player, gender, PHOTO_SIZE);
  // Every row holds all the details. With Details off, ratings.css hides most
  // of them, so the switch flips at once without redrawing the boards.
  const active = isActive(player, data.latest_match_date);
  const sure = isSure(player);
  const row = el(
    "li",
    {
      className: `row${podium}${active ? "" : " is-inactive"}${sure ? "" : " is-unsure"}`,
      attrs: { style: `--i: ${stagger}` },
    },
    [
      el("span", {
        className: podium ? "rank num ball" : "rank num",
        text: String(ratingRank),
        attrs: { title: `Rated #${ratingRank} of ${poolText}` },
      }),
      photo,
      el("div", { className: "who" }, [
        // The flag sits by the name, so it shows with Details on or off.
        el("div", { className: "name" }, [
          el("span", { className: "name-link" }, [
            flagInList(player),
            el("a", {
              text: player.name,
              attrs: {
                href: playerUrl(player.player_sk),
                title: `Open the page of ${player.name}`,
              },
            }),
          ]),
          el("span", { className: "name-marks" }, [
            handMark(player),
            active ? null : inactiveTag(player.last_match_date),
            // Nearly everyone attacks, so in a list only defenders get an icon.
            player.style.toLowerCase() === "defender" ? styleBadge(player) : null,
          ]),
        ]),
        el("div", { className: "meta" }, [
          el("span", { className: "org", text: player.org ?? player.country, attrs: { title: player.country } }),
          player.age === null ? null : el("span", { className: "age", text: `Age ${player.age}` }),
          el("span", { className: "peak", attrs: { title: "Highest rating the player has reached" } }, [
            document.createTextNode(`Peak ${formatWhole(player.peak_rating)} `),
            // Its own piece, so on a narrow screen the date wraps as a whole.
            player.peak_date ? el("span", { className: "peak-date", text: `(${formatDate(player.peak_date)})` }) : null,
          ]),
        ]),
        el(
          "div",
          {
            className: "record",
            attrs: { title: recordWords(player) },
          },
          [
            el("span", { className: "win-pct", text: `${formatPercent(player.win_pct)} won` }),
            el("span", { className: "matches", text: countOf(player.matches, "match", "matches") }),
            // Its own piece, so on a narrow screen it wraps instead of being cut.
            el("span", { className: "wl", text: `(${recordText(player)})` }),
          ],
        ),
      ]),
      el("div", { className: "score" }, [
        el("div", { className: "rating num", text: formatWhole(player.rating) }),
        el("div", { className: "sub" }, [
          el("span", {
            className: "rd",
            text: `±${Math.round(player.rd)}`,
            attrs: { title: `${sure ? "" : `${UNSURE_NOTE} `}How sure the rating is. Lower is surer.` },
          }),
          trendBadge(player.trend, trendDays),
        ]),
      ]),
    ],
  );
  row.dataset.player = player.player_sk; // To find the row of a player again (row-motion.ts).
  preloadOnHover(row, player.player_sk, { chart: true });
  const entry = { player: { ...player, gender }, ratingRank, rankPool: poolText };
  openOnTap(row, photo, () => openPlayer(entry, photo));
  return row;
}
