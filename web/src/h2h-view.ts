// Parts of the head to head page that compare the two players:
// the win chance bar with their record, and the list of matches between them.
// Player A is series 1 (first card, first chart line), player B is series 2.

import { el } from "./dom";
import { winChance } from "./glicko";
import type { H2HMatch, H2HRecord } from "./h2h-record";
import { formatDate } from "./player-ui";
import { chanceText, type DominantEntry, type SurpriseEntry } from "./surprises";
import type { PlayerEntry } from "./types";

const oneDecimal = new Intl.NumberFormat("en-GB", {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

function percent(chance: number): string {
  return `${Math.round(chance * 100)}%`;
}

/** "4-1" becomes "4–1"; flip puts the other player's games first. */
function scoreText(score: string | null, flip: boolean): string | null {
  if (!score) return null;
  const parts = score.split("-");
  if (parts.length !== 2) return score;
  const [mine, theirs] = parts;
  return flip ? `${theirs}–${mine}` : `${mine}–${theirs}`;
}

function chanceBar(a: PlayerEntry, b: PlayerEntry): HTMLElement {
  const chanceA = winChance(a.rating, a.rd, b.rating, b.rd);
  const chanceB = 1 - chanceA;
  const fillA = el("span", { className: "chance-fill series-1" });
  const fillB = el("span", { className: "chance-fill series-2" });
  fillA.style.flexGrow = String(chanceA);
  fillB.style.flexGrow = String(chanceB);

  return el("section", { className: "chance" }, [
    el("h2", { className: "versus-label", text: "If they met now" }),
    el("div", { className: "chance-names" }, [
      el("span", { className: "chance-name series-1" }, [
        el("span", { className: "chance-pct num", text: percent(chanceA) }),
        el("span", { text: a.name }),
      ]),
      el("span", { className: "chance-name series-2" }, [
        el("span", { text: b.name }),
        el("span", { className: "chance-pct num", text: percent(chanceB) }),
      ]),
    ]),
    el(
      "div",
      {
        className: "chance-bar",
        attrs: {
          role: "img",
          "aria-label": `Win chance: ${a.name} ${percent(chanceA)}, ${b.name} ${percent(chanceB)}`,
        },
      },
      [fillA, fillB],
    ),
    el("p", {
      className: "versus-note",
      text: "Glicko-2 win chance from both ratings and how sure they are (±RD), after each player's last match.",
    }),
  ]);
}

function surpriseNote(surprise: SurpriseEntry): HTMLElement {
  const list = surprise.gender === "men" ? "men's" : "women's";
  return el("p", {
    className: "record-surprise",
    text:
      `Number ${surprise.row.rank} of ${surprise.listSize} on the ${list} surprise list: ` +
      `${chanceText(surprise.row.chance)} if Glicko-2 were right.`,
  });
}

function dominantNote(dominant: DominantEntry): HTMLElement {
  const list = dominant.gender === "men" ? "men's" : "women's";
  return el("p", {
    className: "record-surprise",
    text:
      `Number ${dominant.row.rank} of ${dominant.listSize} on the ${list} dominant list: ` +
      `${chanceText(dominant.row.fairChance)} if 50/50.`,
  });
}

function recordBlock(
  a: PlayerEntry,
  b: PlayerEntry,
  record: H2HRecord,
  surprise: SurpriseEntry | undefined,
  dominant: DominantEntry | undefined,
): HTMLElement {
  const label = el("h2", { className: "versus-label", text: "Record against each other" });
  if (record.matches.length === 0) {
    return el("section", { className: "record" }, [
      label,
      el("p", { className: "record-none", text: "They have not met in a rated match." }),
    ]);
  }

  const notes: string[] = [];
  if (record.expectedA !== null && record.expectedB !== null) {
    notes.push(
      `Glicko-2 expected ${oneDecimal.format(record.expectedA)}–${oneDecimal.format(record.expectedB)}, ` +
        "from the win chance before each match.",
    );
  }
  if (record.draws > 0) {
    notes.push(
      `${record.draws} ${record.draws === 1 ? "match has" : "matches have"} no winner recorded and ` +
        `${record.draws === 1 ? "is" : "are"} not counted.`,
    );
  }

  return el("section", { className: "record" }, [
    label,
    el("div", {
      className: "record-score",
      attrs: { role: "img", "aria-label": `${a.name} ${record.winsA}, ${b.name} ${record.winsB}` },
    }, [
      el("span", { className: "record-wins num series-1", text: String(record.winsA) }),
      el("span", { className: "record-dash", text: "–" }),
      el("span", { className: "record-wins num series-2", text: String(record.winsB) }),
    ]),
    notes.length > 0 ? el("p", { className: "versus-note", text: notes.join(" ") }) : null,
    surprise ? surpriseNote(surprise) : null,
    dominant ? dominantNote(dominant) : null,
  ]);
}

/** Win chance and record side by side (stacked on a phone). */
export function versusPanel(
  a: PlayerEntry,
  b: PlayerEntry,
  record: H2HRecord,
  surprise?: SurpriseEntry,
  dominant?: DominantEntry,
): HTMLElement {
  return el("div", { className: "versus panel" }, [
    chanceBar(a, b),
    recordBlock(a, b, record, surprise, dominant),
  ]);
}

function matchRow(a: PlayerEntry, b: PlayerEntry, match: H2HMatch): HTMLElement {
  const aWon = match.result === "W";
  const winner = match.result === "D" ? null : aWon ? a : b;
  const series = aWon ? "series-1" : "series-2";
  // The winner's games come first.
  const score = scoreText(match.score, match.result === "L");
  const winnerChance =
    match.chanceA === null || winner === null ? null : aWon ? match.chanceA : 1 - match.chanceA;
  // Judged on the shown number, so "50%" is never called an upset.
  const upset = winnerChance !== null && Math.round(winnerChance * 100) < 50;

  const where = `${formatDate(match.date)} · ${match.event}${match.round ? ` (${match.round})` : ""}`;
  return el("li", { className: `h2h-match${winner ? ` ${series}` : ""}` }, [
    el("div", { className: "h2h-winner" }, [
      el("span", { className: "h2h-dot", attrs: { "aria-hidden": "true" } }),
      el("span", { className: "h2h-winner-name", text: winner ? `${winner.name} won` : "No winner recorded" }),
      score ? el("span", { className: "h2h-score num", text: score }) : null,
    ]),
    el("span", { className: "h2h-event", text: where }),
    el("span", { className: "h2h-chance" }, [
      winnerChance === null
        ? null
        : el("span", { text: `Winner's chance before: ${percent(winnerChance)}` }),
      upset ? el("span", { className: "h2h-upset", text: "Upset" }) : null,
    ]),
  ]);
}

/** Every match between the two, newest first. */
export function matchesPanel(a: PlayerEntry, b: PlayerEntry, record: H2HRecord): HTMLElement {
  const count = record.matches.length;
  return el("section", { className: "h2h-matches panel" }, [
    el("h2", {
      className: "versus-label",
      text: count === 1 ? "Their 1 match" : `All ${count} matches, newest first`,
    }),
    el(
      "ol",
      { className: "h2h-list" },
      record.matches.map((match) => matchRow(a, b, match)),
    ),
  ]);
}
