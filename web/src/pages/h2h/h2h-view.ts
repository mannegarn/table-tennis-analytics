// Parts of the head to head page that compare the two players:
// the win chance bar with their record, and the list of matches between them.
// Player A is series 1 (first card, first chart line), player B is series 2.

import type { PlayerEntry } from "@/data/types";
import { el } from "@/lib/dom";
import { formatChance, formatDate, formatExpected, formatScore } from "@/lib/format";
import { winChance } from "@/stats/glicko";
import { GENDER_OWN } from "@/stats/players";
import { eventWithRound } from "@/stats/rounds";
import { chanceText, type DominantEntry, type SurpriseEntry } from "@/stats/surprises";
import type { H2HMatch, H2HRecord } from "./h2h-record";
import { SHOWN } from "./h2h-surprises";

const EXPECTED_FROM = "from the win chances before each match.";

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
        el("span", { className: "chance-pct num", text: formatChance(chanceA) }),
        el("span", { text: a.name }),
      ]),
      el("span", { className: "chance-name series-2" }, [
        el("span", { text: b.name }),
        el("span", { className: "chance-pct num", text: formatChance(chanceB) }),
      ]),
    ]),
    el(
      "div",
      {
        className: "chance-bar",
        attrs: {
          role: "img",
          "aria-label": `Win chance: ${a.name} ${formatChance(chanceA)}, ${b.name} ${formatChance(chanceB)}`,
        },
      },
      [fillA, fillB],
    ),
    el("p", {
      className: "versus-note",
      text: "Worked out from both ratings and how certain they are (±).",
    }),
  ]);
}

function surpriseNote(surprise: SurpriseEntry): HTMLElement {
  return el("p", {
    className: "record-surprise",
    text:
      `Number ${surprise.row.rank} of ${surprise.listSize} on the ${GENDER_OWN[surprise.gender]} surprise list: ` +
      `${chanceText(surprise.row.chance)} if the ratings were right.`,
  });
}

function dominantNote(dominant: DominantEntry): HTMLElement {
  return el("p", {
    className: "record-surprise",
    text:
      `Number ${dominant.row.rank} of ${dominant.listSize} on the ${GENDER_OWN[dominant.gender]} dominant list: ` +
      `${chanceText(dominant.row.fairChance)} if 50/50.`,
  });
}

/** Only for a pair that you can also find on the list below. "Number 252 of 282" says nothing. */
function listNotes(surprise: SurpriseEntry | undefined, dominant: DominantEntry | undefined): HTMLElement[] {
  return [
    ...(surprise && surprise.row.rank <= SHOWN ? [surpriseNote(surprise)] : []),
    ...(dominant && dominant.row.rank <= SHOWN ? [dominantNote(dominant)] : []),
  ];
}

const recordTitle = (): HTMLElement => el("h2", { className: "versus-label", text: "Record against each other" });

/** The record while the matches are on their way: unseen, but as high as most records. */
function emptyRecord(notes: HTMLElement[]): HTMLElement {
  const unseen = el("div", { className: "record-waiting", attrs: { "aria-hidden": "true" } }, [
    el("div", { className: "record-score" }, [el("span", { className: "record-wins num", text: "0" })]),
    el("p", { className: "versus-note", text: `Expected ${formatExpected(1, 1)}, ${EXPECTED_FROM}` }),
    ...notes,
  ]);
  return el("section", { className: "record" }, [recordTitle(), unseen]);
}

function recordBlock(a: PlayerEntry, b: PlayerEntry, record: H2HRecord, listed: HTMLElement[]): HTMLElement {
  const label = recordTitle();
  if (record.matches.length === 0) {
    return el("section", { className: "record" }, [
      label,
      el("p", { className: "record-none", text: "They have not met in a rated match." }),
    ]);
  }

  const notes: string[] = [];
  if (record.expectedA !== null && record.expectedB !== null) {
    notes.push(`Expected ${formatExpected(record.expectedA, record.expectedB)}, ${EXPECTED_FROM}`);
  }
  if (record.draws > 0) {
    notes.push(
      `${record.draws} ${record.draws === 1 ? "match has" : "matches have"} no winner recorded and ` +
        `${record.draws === 1 ? "is" : "are"} not counted.`,
    );
  }

  return el("section", { className: "record" }, [
    label,
    el(
      "div",
      {
        className: "record-score",
        attrs: { role: "img", "aria-label": `${a.name} ${record.winsA}, ${b.name} ${record.winsB}` },
      },
      [
        el("span", { className: "record-wins num series-1", text: String(record.winsA) }),
        el("span", { className: "record-dash", text: "–" }),
        el("span", { className: "record-wins num series-2", text: String(record.winsB) }),
      ],
    ),
    notes.length > 0 ? el("p", { className: "versus-note", text: notes.join(" ") }) : null,
    ...listed,
  ]);
}

export interface VersusPanel {
  element: HTMLElement;
  /** Fill in the record, once the matches are here. */
  showRecord: (record: H2HRecord) => void;
}

/** Win chance and record side by side (stacked on a phone). The win chance shows at once. */
export function versusPanel(
  a: PlayerEntry,
  b: PlayerEntry,
  surprise?: SurpriseEntry,
  dominant?: DominantEntry,
): VersusPanel {
  const waiting = emptyRecord(listNotes(surprise, dominant));
  return {
    element: el("div", { className: "versus panel" }, [chanceBar(a, b), waiting]),
    showRecord: (record) => waiting.replaceWith(recordBlock(a, b, record, listNotes(surprise, dominant))),
  };
}

function matchRow(a: PlayerEntry, b: PlayerEntry, match: H2HMatch): HTMLElement {
  const aWon = match.result === "W";
  const winner = match.result === "D" ? null : aWon ? a : b;
  const series = aWon ? "series-1" : "series-2";
  // The winner's games come first.
  const score = formatScore(match.score, match.result === "L");
  const winnerChance = match.chanceA === null || winner === null ? null : aWon ? match.chanceA : 1 - match.chanceA;
  // Judged on the shown number, so "50%" is never called an upset.
  const upset = winnerChance !== null && Math.round(winnerChance * 100) < 50;

  const where = `${formatDate(match.date)} · ${eventWithRound(match)}`;
  return el("li", { className: `h2h-match${winner ? ` ${series}` : ""}` }, [
    el("div", { className: "h2h-winner" }, [
      el("span", { className: "h2h-dot", attrs: { "aria-hidden": "true" } }),
      el("span", { className: "h2h-winner-name", text: winner ? `${winner.name} won` : "No winner recorded" }),
      score ? el("span", { className: "h2h-score num", text: score }) : null,
    ]),
    el("span", { className: "h2h-event", text: where }),
    el("span", { className: "h2h-chance" }, [
      winnerChance === null ? null : el("span", { text: `Winner's chance before: ${formatChance(winnerChance)}` }),
      upset ? el("span", { className: "h2h-upset", text: "Upset" }) : null,
    ]),
  ]);
}

/** Every match between the two, newest first. */
export function matchesPanel(a: PlayerEntry, b: PlayerEntry, record: H2HRecord): HTMLElement {
  const count = record.matches.length;
  return el("section", { className: "h2h-matches panel" }, [
    el("h2", { text: count === 1 ? "Their 1 match" : `All ${count} matches, newest first` }),
    el(
      "ol",
      { className: "h2h-list" },
      record.matches.map((match) => matchRow(a, b, match)),
    ),
  ]);
}
