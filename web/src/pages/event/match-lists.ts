// Every rated match of an event, a list for the men and one for the women. The winner is on top.
// The order is in the address (?order=first), so a link and Back keep it.

import { type GenderSwitch, setCount } from "@/components/gender-columns";
import { longLists } from "@/components/long-lists";
import { nameWithFlag } from "@/components/player-ui";
import { orderButton } from "@/components/scroll-table";
import { thinLink } from "@/components/thin-link";
import type { Gender } from "@/data/types";
import { readChoice, saveChoice } from "@/lib/address";
import { el } from "@/lib/dom";
import { countOf, formatChance, formatDate, formatScore, formatSigned } from "@/lib/format";
import { h2hUrl, playerUrl } from "@/lib/links";
import { type EventMatch, hasTeamAndSingles, roundNote } from "./event-matches";
import type { Side, SidePair } from "./sides";

/** Matches per list at the start. */
const FIRST_MATCHES = 20;

/** Newest first, or the other way round. */
const ORDERS = ["last", "first"] as const;

/** note: what to say of the match after its date. added: how many rows ripple in before it. */
function matchRow(match: EventMatch, note: string, added: number): HTMLElement {
  const { date, winner, loser, draw, score, chance, winnerChange, loserChange } = match;
  const person = (player: EventMatch["winner"], change: number, className: string): HTMLElement =>
    el("div", { className: `em-player ${className}` }, [
      el("a", { attrs: { href: playerUrl(player.player_sk) } }, [nameWithFlag(player.name, player)]),
      el("small", { className: "num", text: formatSigned(change) }),
    ]);
  return el(
    "li",
    { className: `row match-row${draw ? " is-draw" : ""}`, attrs: { style: `--i: ${Math.min(added, 12)}` } },
    [
      person(winner, winnerChange, "em-winner"),
      person(loser, loserChange, "em-loser"),
      el("div", { className: "em-sets num" }, [
        thinLink(
          formatScore(score) || "–",
          h2hUrl(winner.player_sk, loser.player_sk),
          `${formatScore(score)} Compare ${winner.name} and ${loser.name}`.trim(),
        ),
      ]),
      el("small", { className: "em-when", text: [formatDate(date), note].filter(Boolean).join(" · ") }),
      // After a draw there is no winner to have a chance.
      draw ? null : el("small", { className: "em-chance num", text: `${formatChance(chance)} chance` }),
    ],
  );
}

/** columns: null for an event of only men or only women. */
export function matchLists(sides: Side[], columns: GenderSwitch | null, pair: SidePair): HTMLElement | null {
  if (sides.length === 0) return null;
  let firstToLast = readChoice("order", ORDERS, "last") === "first";
  /** This event has team matches and singles of its own, so say which one it is. */
  const showTeam = hasTeamAndSingles(sides.flatMap(({ matches }) => matches));

  // They come with the first match first.
  const all: Record<Gender, EventMatch[]> = { men: [], women: [] };
  const sort = (): void => {
    for (const { gender, matches } of sides) all[gender] = firstToLast ? matches : [...matches].reverse();
  };
  const lists = { men: el("ol", { className: "rows" }), women: el("ol", { className: "rows" }) };
  const rows = longLists(columns, {
    first: FIRST_MATCHES,
    lists,
    all: (gender) => all[gender],
    row: (gender, index, added) => {
      const match = all[gender][index] as EventMatch;
      return matchRow(match, roundNote(match, showTeam), added);
    },
  });
  const order = orderButton(firstToLast, (first) => {
    firstToLast = first;
    saveChoice("order", first ? "first" : "last", "last");
    draw();
  });
  const { element, panels } = pair(
    {
      title: "All rated matches",
      id: "matches",
      tools: sides.some(({ matches }) => matches.length > 1)
        ? el("div", { className: "em-tools" }, [order.element])
        : null,
      more: rows.button,
      hints: [
        "The winner is on top. The small number beside a name is the change in rating, and the percentage is the win chance the winner had. Open the sets to compare the two players.",
      ],
    },
    ({ gender }) => lists[gender],
  );
  function draw(): void {
    sort();
    rows.draw();
    for (const { gender, matches } of sides) {
      const panel = panels[gender];
      if (!panel) continue;
      setCount(panel, countOf(matches.length, "match", "matches"), firstToLast ? "oldest first" : "newest first");
    }
  }
  draw();
  return element;
}
