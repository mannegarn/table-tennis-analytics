// Every rated match of a player, in a table that scrolls on its own.

import { nameWithFlag } from "@/components/player-ui";
import { columnHeading, orderButton, scrollBox } from "@/components/scroll-table";
import { thinLink } from "@/components/thin-link";
import type { HistoryPoint, PlayerEntry, Players } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDate, formatScore } from "@/lib/format";
import { eventUrl, playerUrl } from "@/lib/links";
import { roundName } from "@/stats/rounds";

function matchRow(players: Players, player: PlayerEntry, point: HistoryPoint): HTMLElement {
  const own = el("b", { text: player.name });
  const other = el("a", { attrs: { href: playerUrl(point.opponent_sk) } }, [
    nameWithFlag(point.opponent, players.get(point.opponent_sk)),
  ]);
  const [winner, loser] = point.result === "L" ? [other, own] : [own, other];
  const outcome = { W: "Won", L: "Lost", D: "No winner recorded" }[point.result];
  // Without a winner the two name columns say nothing about who won, so say it here.
  const note = [roundName(point.round), point.result === "D" ? outcome : null].filter(Boolean).join(" · ");
  return el("tr", {}, [
    el("td", { className: "m-result" }, [
      el("span", {
        className: `m-badge result-${point.result}`,
        text: point.result === "D" ? "–" : point.result,
        attrs: { role: "img", "aria-label": outcome, title: outcome },
      }),
    ]),
    el("td", { className: "m-date", text: formatDate(point.date) }),
    el("td", { className: "m-winner" }, [winner]),
    el("td", { className: "m-loser" }, [loser]),
    // The winner's sets come first. The history has the player's own first.
    el("td", { className: "m-sets num", text: formatScore(point.score, point.result === "L") }),
    el("td", { className: "m-event" }, [
      thinLink(point.event, eventUrl(point.event_sk)),
      note ? el("small", { text: note }) : null,
    ]),
  ]);
}

export function allMatches(players: Players, player: PlayerEntry, points: HistoryPoint[]): HTMLElement {
  const count = points.length;
  // The history is oldest first. The newest match goes on top, unless the
  // address asks for first to last.
  const address = new URL(location.href);
  const firstToLast = address.searchParams.get("order") === "first";
  const body = el(
    "tbody",
    {},
    (firstToLast ? points : [...points].reverse()).map((p) => matchRow(players, player, p)),
  );
  const table = el("table", {}, [
    el("thead", {}, [
      el(
        "tr",
        {},
        ["Result", "Date", "Winner", "Loser", "Sets", "Event"].map((text) => columnHeading(text)),
      ),
    ]),
    body,
  ]);
  const box = scrollBox(table, "All rated matches");
  const order = orderButton(firstToLast, (first) => {
    body.append(...[...body.children].reverse()); // Moves the rows, so nothing loads again.
    box.scrollTop = 0;
    if (first) address.searchParams.set("order", "first");
    else address.searchParams.delete("order");
    history.replaceState(history.state, "", address);
  });
  return el("section", { className: "info-panel panel pl-matches" }, [
    el("div", { className: "pl-matches-head" }, [
      el("h2", { text: count === 1 ? "1 rated match" : `All ${count} rated matches` }),
      count > 1 ? order : null,
    ]),
    box,
  ]);
}
