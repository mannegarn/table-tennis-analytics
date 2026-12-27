// Every rated match of an event, men and women apart, in a table that scrolls on its own.
// The choices are in the address (?show=women&order=first), so a link and Back keep them.

import { choiceGroup } from "@/components/choice-group";
import { infoPanel } from "@/components/info-panel";
import { nameWithFlag } from "@/components/player-ui";
import { columnHeading, orderButton, scrollBox } from "@/components/scroll-table";
import { thinLink } from "@/components/thin-link";
import type { Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatChance, formatDate, formatScore, formatSigned } from "@/lib/format";
import { forgetImagesIn, renderInChunks } from "@/lib/lazy";
import { h2hUrl, playerUrl } from "@/lib/links";
import { savedPlace } from "@/lib/place";
import { GENDER_LABEL, GENDER_OWN } from "@/stats/players";
import { roundName } from "@/stats/rounds";
import type { EventMatch } from "./event-matches";

/** A league season has over 2,000 matches, so rows are added while you scroll. */
const CHUNK_SIZE = 40;
/** No row is lower than this, in px. */
const MIN_ROW_HEIGHT = 40;

/** showTeam: this event has team matches and singles of its own, so say which one it is. */
function matchRow(match: EventMatch, showTeam: boolean): HTMLElement {
  const { date, round, team, winner, loser, draw, score, chance, winnerChange, loserChange } = match;
  const person = (player: EventMatch["winner"], change: number, className: string): HTMLElement =>
    el("td", { className }, [
      el("div", { className: "em-player" }, [
        el("a", { attrs: { href: playerUrl(player.player_sk) } }, [nameWithFlag(player.name, player)]),
        el("small", { className: "num", text: formatSigned(change) }),
      ]),
    ]);
  const notes = [roundName(round), showTeam && team ? "Team match" : null, draw ? "Draw" : null];
  const note = notes.filter(Boolean).join(" · ");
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

export function matchTable(sides: { gender: Gender; matches: EventMatch[] }[]): HTMLElement | null {
  const address = new URL(location.href);
  let shown = sides.find(({ gender }) => gender === address.searchParams.get("show")) ?? sides[0];
  if (!shown) return null;
  let firstToLast = address.searchParams.get("order") === "first";

  const all = sides.flatMap(({ matches }) => matches);
  const showTeam = all.some((m) => m.team) && all.some((m) => !m.team);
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
  function show({ gender, matches }: { gender: Gender; matches: EventMatch[] }, scrolled = 0): void {
    stopChunks();
    forgetImagesIn(body);
    body.replaceChildren();
    const own = GENDER_OWN[gender];
    summary.textContent =
      `${countOf(matches.length, `${own} match`, `${own} matches`)}. ` +
      "The small number beside a name is the change in rating. Open the sets to compare the two players.";
    stopChunks = renderInChunks({
      list: body,
      items: firstToLast ? matches : [...matches].reverse(),
      chunkSize: CHUNK_SIZE,
      // Back to a place far down: enough rows for lib/place.ts to scroll there.
      firstChunk: scrolled > 0 ? Math.ceil(scrolled / MIN_ROW_HEIGHT) + CHUNK_SIZE : 0,
      root: box,
      after: table,
      rootMargin: "600px 0px",
      renderItem: (match) => matchRow(match, showTeam),
    });
    box.scrollTop = 0;
  }

  function changed(name: string, value: string | null): void {
    if (value) address.searchParams.set(name, value);
    else address.searchParams.delete(name);
    history.replaceState(history.state, "", address);
    if (shown) show(shown);
  }

  const genders = choiceGroup(
    "Men or women",
    sides.map(({ gender }) => ({ value: gender, label: GENDER_LABEL[gender] })),
    shown.gender,
    (gender) => {
      shown = sides.find((side) => side.gender === gender);
      changed("show", gender === sides[0]?.gender ? null : gender);
    },
  );
  const order = orderButton(firstToLast, (first) => {
    firstToLast = first;
    changed("order", first ? "first" : null);
  });
  show(shown, savedPlace()?.box);

  return infoPanel(
    "All rated matches",
    [
      el("div", { className: "em-tools" }, [sides.length > 1 ? genders.element : null, all.length > 1 ? order : null]),
      summary,
      box,
    ],
    { id: "matches", className: "event-matches" },
  );
}
