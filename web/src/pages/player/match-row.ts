// One match of a player as a row, and the table around the rows. Used for the last matches
// (Overview) and for all of them (Matches).

import { nameWithFlag } from "@/components/player-ui";
import { columnHeading } from "@/components/scroll-table";
import { thinLink } from "@/components/thin-link";
import type { HistoryPoint, PlayerEntry, Players } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDate, formatScore, formatSigned } from "@/lib/format";
import { eventUrl, h2hUrl, playerUrl } from "@/lib/links";
import { roundName } from "@/stats/rounds";

export function matchRow(players: Players, player: PlayerEntry, point: HistoryPoint): HTMLElement {
  const own = el("b", { text: player.name });
  const other = el("a", { attrs: { href: playerUrl(point.opponent_sk) } }, [
    nameWithFlag(point.opponent, players.get(point.opponent_sk)),
  ]);
  const [winner, loser] = point.result === "L" ? [other, own] : [own, other];
  const outcome = { W: "Won", L: "Lost", D: "No winner recorded" }[point.result];
  // Without a winner the two name columns say nothing about who won, so say it here.
  const note = [roundName(point.round), point.result === "D" ? outcome : null].filter(Boolean).join(" · ");
  const cell = (className: string, children: (Node | null)[]): HTMLElement =>
    el("td", { className, attrs: { role: "cell" } }, children);
  const score = formatScore(point.score, point.result === "L");
  return el("tr", { attrs: { role: "row" } }, [
    cell("m-result", [
      el("span", {
        className: `m-badge result-${point.result}`,
        text: point.result === "D" ? "–" : point.result,
        attrs: { role: "img", "aria-label": outcome, title: outcome },
      }),
    ]),
    cell("m-date", [document.createTextNode(formatDate(point.date))]),
    cell("m-winner", [winner]),
    cell("m-loser", [loser]),
    // The winner's sets come first. The history has the player's own first.
    cell("m-sets num", [
      thinLink(
        score || "–",
        h2hUrl(player.player_sk, point.opponent_sk),
        `${score} Compare ${player.name} and ${point.opponent}`.trim(),
      ),
    ]),
    cell(`m-change num ${point.delta >= 0 ? "up" : "down"}`, [document.createTextNode(formatSigned(point.delta))]),
    cell("m-event", [thinLink(point.event, eventUrl(point.event_sk)), note ? el("small", { text: note }) : null]),
  ]);
}

/** A phone lays every match out as a small grid (player.css). Browsers then forget that this
    is a table, so its parts say so themselves. */
export function matchTable(rows: HTMLElement[] = []): { table: HTMLElement; body: HTMLElement } {
  const headings = ["Result", "Date", "Winner", "Loser", "Sets", "Change", "Event"].map((text) => {
    const heading = columnHeading(text);
    heading.setAttribute("role", "columnheader");
    if (text === "Change") heading.title = "Change in the rating of this player";
    return heading;
  });
  const body = el("tbody", { attrs: { role: "rowgroup" } }, rows);
  const table = el("table", { className: "pl-table", attrs: { role: "table" } }, [
    el("thead", { attrs: { role: "rowgroup" } }, [el("tr", { attrs: { role: "row" } }, headings)]),
    body,
  ]);
  return { table, body };
}
