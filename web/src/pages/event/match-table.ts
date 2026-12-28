// Every rated match of an event, in a table that scrolls on its own. Both / Men / Women in the top
// bar chooses here too. Both is one list by date, and each match says which of the two it is: two
// tables beside each other would be too narrow, and only the men would not be what the bar says.
// The order is in the address (?order=first), so a link and Back keep it.

import type { GenderSwitch } from "@/components/gender-columns";
import { infoPanel } from "@/components/info-panel";
import { nameWithFlag } from "@/components/player-ui";
import { columnHeading, orderButton, scrollBox } from "@/components/scroll-table";
import { thinLink } from "@/components/thin-link";
import { readChoice, saveChoice } from "@/lib/address";
import { el } from "@/lib/dom";
import { formatChance, formatDate, formatScore, formatSigned, formatWhole } from "@/lib/format";
import { forgetImagesIn, renderInChunks } from "@/lib/lazy";
import { h2hUrl, playerUrl } from "@/lib/links";
import { savedPlace } from "@/lib/place";
import { GENDER_LABEL, GENDER_OWN } from "@/stats/players";
import { type EventMatch, hasTeamAndSingles, inOneList, roundNote } from "./event-matches";
import type { Side } from "./sides";

/** A league season has over 2,000 matches, so rows are added while you scroll. */
const CHUNK_SIZE = 40;
/** No row is lower than this, in px. */
const MIN_ROW_HEIGHT = 40;

/** Newest first, or the other way round. */
const ORDERS = ["last", "first"] as const;

/** note: what to say of the match after its date. */
function matchRow(match: EventMatch, note: string): HTMLElement {
  const { date, winner, loser, draw, score, chance, winnerChange, loserChange } = match;
  const person = (player: EventMatch["winner"], change: number, className: string): HTMLElement =>
    el("td", { className }, [
      el("div", { className: "em-player" }, [
        el("a", { attrs: { href: playerUrl(player.player_sk) } }, [nameWithFlag(player.name, player)]),
        el("small", { className: "num", text: formatSigned(change) }),
      ]),
    ]);
  return el("tr", { className: draw ? "is-draw" : "" }, [
    el("td", { className: "em-when" }, [
      el("span", { text: formatDate(date) }),
      note ? el("small", { text: note }) : null,
    ]),
    person(winner, winnerChange, "em-winner"),
    person(loser, loserChange, "em-loser"),
    el("td", { className: "em-sets num" }, [
      thinLink(
        formatScore(score) || "–",
        h2hUrl(winner.player_sk, loser.player_sk),
        `${formatScore(score)} Compare ${winner.name} and ${loser.name}`.trim(),
      ),
    ]),
    // After a draw there is no winner to have a chance.
    el("td", { className: "em-chance num" }, [
      el("span", { text: draw ? "–" : formatChance(chance) }),
      draw ? null : el("small", { text: " chance" }),
    ]),
  ]);
}

/** columns: null for an event of only men or only women. */
export function matchTable(sides: Side[], columns: GenderSwitch | null): HTMLElement | null {
  if (sides.length === 0) return null;
  let firstToLast = readChoice("order", ORDERS, "last") === "first";
  const inView = (): Side[] => sides.filter(({ gender }) => !columns || columns.shown().includes(gender));
  let shown = inView();

  const all = sides.flatMap(({ matches }) => matches);
  /** This event has team matches and singles of its own, so say which one it is. */
  const showTeam = hasTeamAndSingles(all);
  const body = el("tbody");
  const table = el("table", {}, [
    el("thead", {}, [
      el("tr", {}, [
        columnHeading("Date"),
        columnHeading("Winner"),
        columnHeading("Loser"),
        columnHeading("Sets"),
        columnHeading("Winner's chance", "num"),
      ]),
    ]),
    body,
  ]);
  const box = scrollBox(table, "All rated matches");
  const summary = el("p", { className: "em-summary", attrs: { "aria-live": "polite" } });

  let stopChunks = (): void => {};
  function show(scrolled = 0): void {
    stopChunks();
    forgetImagesIn(body);
    body.replaceChildren();
    const own = shown.map(({ gender, matches }) => `${formatWhole(matches.length)} ${GENDER_OWN[gender]}`);
    const total = shown.reduce((sum, { matches }) => sum + matches.length, 0);
    summary.textContent =
      `${own.join(" and ")} ${total === 1 ? "match" : "matches"}. ` +
      "The small number beside a name is the change in rating. Open the sets to compare the two players.";
    const list = inOneList(shown);
    stopChunks = renderInChunks({
      list: body,
      items: firstToLast ? list : list.reverse(),
      chunkSize: CHUNK_SIZE,
      // Back to a place far down: enough rows for lib/place.ts to scroll there.
      firstChunk: scrolled > 0 ? Math.ceil(scrolled / MIN_ROW_HEIGHT) + CHUNK_SIZE : 0,
      root: box,
      after: table,
      rootMargin: "600px 0px",
      renderItem: ([match, { gender }]) =>
        matchRow(
          match,
          [shown.length > 1 ? GENDER_LABEL[gender] : "", roundNote(match, showTeam)].filter(Boolean).join(" · "),
        ),
    });
    box.scrollTop = 0;
  }

  const order = orderButton(firstToLast, (first) => {
    firstToLast = first;
    saveChoice("order", first ? "first" : "last", "last");
    show();
  });
  columns?.onChange(() => {
    shown = inView();
    show();
  });
  show(savedPlace()?.box);

  return infoPanel(
    "All rated matches",
    [all.length > 1 ? el("div", { className: "em-tools" }, [order.element]) : null, summary, box],
    { id: "matches", className: "event-matches" },
  );
}
