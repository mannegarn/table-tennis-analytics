// One player on a list: rank, photo, name, facts and rating.

import { avatar, flagInList, styleBadge } from "@/components/player-ui";
import type { Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatDate, formatPercent, formatWhole } from "@/lib/format";
import { playerUrl } from "@/lib/links";
import { DEFAULT_MIN_MATCHES, recordText, recordWords } from "@/stats/players";
import type { PopupPlayer } from "./player-popup";
import { preloadOnHover } from "./preload";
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

/**
 * A tap on the name opens the player's own page, as a normal link. A tap anywhere else on
 * the row opens the pop-up. The photo is the button for that, for keyboards and screen readers.
 */
function openOnTap(row: HTMLLIElement, photo: HTMLElement, entry: PopupPlayer, openPlayer: OpenPlayer): void {
  row.addEventListener("click", (event) => {
    const { target } = event;
    if (!(target instanceof Element) || target.closest("a")) return;
    // Selecting text, not tapping.
    if (!photo.contains(target) && window.getSelection()?.type === "Range") return;
    openPlayer(entry, photo);
  });
}

/** position is its place on the list, from 1. */
export function playerRow(
  { player, ratingRank }: RankedPlayer,
  position: number,
  gender: Gender,
  view: ViewState,
  { trendDays, openPlayer }: RowContext,
): HTMLLIElement {
  // --i staggers the fade-in, so a new batch of rows ripples in from the top.
  const stagger = Math.min((position - 1) % CHUNK_SIZE, 12);
  // The number is always the rating rank, so "3" means the same in any sort.
  // The top 3 are on balls (ratings.css).
  const podium = ratingRank <= 3 ? ` podium rank-${ratingRank}` : "";
  const basePool = view.hideInactive ? "active players" : "all players";
  // Not said for the usual number: that one is under the title of the page.
  const { minMatches } = view.filters;
  const poolText = minMatches === DEFAULT_MIN_MATCHES ? basePool : `${basePool}, ${minMatches}+ matches`;
  const photo = el(
    "button",
    {
      className: "photo",
      attrs: { type: "button", "aria-label": `Summary of ${player.name}`, "aria-haspopup": "dialog" },
    },
    [avatar(player, gender, PHOTO_SIZE)],
  );
  // Every row holds all the details. With Details off, ratings.css hides most
  // of them, so the switch flips at once without redrawing the boards.
  const row = el("li", { className: `row${podium}`, attrs: { style: `--i: ${stagger}` } }, [
    el("span", {
      className: podium ? "rank num ball" : "rank num",
      text: String(ratingRank),
      attrs: { title: `Rated #${ratingRank} of ${poolText}` },
    }),
    photo,
    el("div", { className: "who" }, [
      // The flag sits by the name, so it shows with Details on or off.
      el("div", { className: "name" }, [
        flagInList(player),
        el("a", {
          text: player.name,
          attrs: {
            href: playerUrl(player.player_sk),
            title: `Open the page of ${player.name}`,
          },
        }),
        // Nearly everyone attacks, so in a list only defenders get an icon.
        player.style.toLowerCase() === "defender" ? styleBadge(player) : null,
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
          attrs: { title: "How sure the rating is. Lower is surer." },
        }),
        trendBadge(player.trend, trendDays),
      ]),
    ]),
  ]);
  row.dataset.player = player.player_sk; // To find the row of a player again (row-motion.ts).
  preloadOnHover(row, player.player_sk);
  openOnTap(row, photo, { player: { ...player, gender }, ratingRank, rankPool: poolText }, openPlayer);
  return row;
}
