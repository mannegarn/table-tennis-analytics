// What every window about one player has in common: the photo that opens it, the header, the tiles
// with numbers and the lines with matches. The window itself is pop-window.ts.
//
// Used for the pop-up on Ratings (rating chart, latest matches) and on Best against (the matches
// behind a win rate). Give the content of the window the class "player-pop".

import type { Gender, HistoryPoint, RecentUpset } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDate, formatScore, formatSigned } from "@/lib/format";
import { h2hUrl, playerUrl } from "@/lib/links";
import { eventWithRound } from "@/stats/rounds";
import { matchOdds } from "./match-odds";
import { avatar, detailsLink } from "./player-ui";
import "./player-pop.css";

type Person = RecentUpset["winner"];

/** The photo on a row, as the button that opens the window. */
export function photoButton(
  player: Person,
  gender: Gender,
  size: number,
  label = `Summary of ${player.name}`,
): HTMLElement {
  return el(
    "button",
    {
      className: "photo",
      attrs: { type: "button", "aria-label": label, "aria-haspopup": "dialog" },
    },
    [avatar(player, gender, size)],
  );
}

/**
 * A tap on the name opens the player's own page, as a normal link. A tap anywhere else on
 * the row opens the pop-up. The photo is the button for that, for keyboards and screen readers.
 */
export function openOnTap(row: HTMLElement, photo: HTMLElement, open: () => void): void {
  row.classList.add("opens-pop");
  row.addEventListener("click", (event) => {
    const { target } = event;
    if (!(target instanceof Element) || target.closest("a")) return;
    // Selecting text, not tapping.
    if (!photo.contains(target) && window.getSelection()?.type === "Range") return;
    open();
  });
}

/** Photo, name with a badge, lines under it, and the button to the player's page. id: of the name. */
export function popHead(
  player: Person,
  gender: Gender,
  { id, badge = null, lines }: { id: string; badge?: HTMLElement | null; lines: (HTMLElement | null)[] },
): HTMLElement[] {
  return [
    avatar(player, gender, 88),
    el("div", { className: "pop-who" }, [
      el("h2", { className: "pop-name", attrs: { id } }, [document.createTextNode(player.name), badge]),
      ...lines,
    ]),
    detailsLink(player.name, playerUrl(player.player_sk)),
  ];
}

export interface PopStat {
  label: string;
  value: string;
  note: string | Node;
  className?: string;
}

export function popStats(stats: PopStat[]): HTMLElement {
  return el(
    "div",
    { className: "pop-stats" },
    stats.map(({ label, value, note, className = "" }) => {
      const noteLine = el("span", { className: "pop-stat-note" });
      noteLine.append(note);
      return el("div", { className: "pop-stat" }, [
        el("span", { className: "pop-stat-label", text: label }),
        el("span", { className: `pop-stat-value num ${className}`.trim(), text: value }),
        noteLine,
      ]);
    }),
  );
}

const RESULT_LABEL: Record<HistoryPoint["result"], string> = { W: "Won", L: "Lost", D: "Draw" };

/** One match. It opens all matches between the two. side: on the right, or else the change in rating. */
export function popMatch(playerSk: string, p: HistoryPoint, side?: string): HTMLElement {
  const opponent = p.opponent_org ? `${p.opponent} (${p.opponent_org})` : p.opponent;
  const outcome = RESULT_LABEL[p.result];
  const line = el("a", { className: "pop-match", attrs: { href: h2hUrl(playerSk, p.opponent_sk) } }, [
    el("span", {
      className: `pop-result result-${p.result}`,
      text: p.result === "D" ? "–" : p.result,
      attrs: { role: "img", "aria-label": outcome, title: outcome },
    }),
    el("div", { className: "pop-match-main" }, [
      el("span", { className: "pop-match-who", text: `${formatScore(p.score)} vs ${opponent}`.trim() }),
      el("span", { className: "pop-match-event", text: `${formatDate(p.date)} · ${eventWithRound(p)}` }),
      matchOdds({ before: p.before, chance: p.expected_win }),
    ]),
    side === undefined
      ? el("span", { className: `pop-delta num ${p.delta >= 0 ? "up" : "down"}`, text: formatSigned(p.delta) })
      : el("span", { className: "pop-delta num", text: side }),
  ]);
  return el("li", {}, [line]);
}

/** Empty lines that hold the room for matches still on their way, so the window does not grow. */
export function matchPlaceholders(count: number): HTMLElement[] {
  return Array.from({ length: count }, () =>
    el("li", { attrs: { "aria-hidden": "true" } }, [
      el("div", { className: "pop-match" }, [
        el("span"),
        el("div", { className: "pop-match-main" }, [
          el("span", { className: "pop-match-who", text: "\u00a0" }),
          el("span", { className: "pop-match-event", text: "\u00a0" }),
          el("small", { className: "match-odds", text: "\u00a0" }),
        ]),
      ]),
    ]),
  );
}
