// Parts of the head to head page that compare the two players:
// the win chance bar with their record, and the list of matches between them.
// Player A is series 1 (first card, first chart line), player B is series 2.

import { matchOdds } from "@/components/match-odds";
import { setPoints } from "@/components/set-points";
import type { Gender, PlayerEntry } from "@/data/types";
import { el } from "@/lib/dom";
import { capitalise, formatChance, formatDate, formatExpected, formatScore } from "@/lib/format";
import { winChance } from "@/stats/glicko";
import { eventWithRound } from "@/stats/rounds";
import type { ListPlace, MatchUpList } from "@/stats/surprises";
import type { H2HMatch, H2HRecord } from "./h2h-record";

function chanceBar(a: PlayerEntry, b: PlayerEntry): HTMLElement {
  const chanceA = winChance(a.rating, a.rd, b.rating, b.rd);
  const chanceB = 1 - chanceA;
  const fillA = el("span", { className: "chance-fill series-1" });
  const fillB = el("span", { className: "chance-fill series-2" });
  fillA.style.flexGrow = String(chanceA);
  fillB.style.flexGrow = String(chanceB);

  return el("section", { className: "chance" }, [
    el("h2", { className: "part-title", text: "Win chance if they met now" }),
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
      text: "From both ratings and how sure each one is (±).",
    }),
  ]);
}

/** 1 -> "", 2 -> "2nd ", 3 -> "3rd ", so that "most surprising" can follow. */
function placeWord(place: number): string {
  if (place === 1) return "";
  const last = place > 10 && place < 14 ? 0 : place % 10;
  return `${place}${["th", "st", "nd", "rd"][last] ?? "th"} `;
}

const LIST_WORDS: Record<MatchUpList, string> = {
  surprising: "most surprising score",
  "one-sided": "most one-sided score",
  played: "most played match-up",
};

/** "3rd most surprising score of the men", for a pair that is on the match-up lists. */
function placeNotes(places: ListPlace[], gender: Gender): HTMLElement[] {
  return places.map(({ list, place }) =>
    el("p", { className: "record-place", text: capitalise(`${placeWord(place)}${LIST_WORDS[list]} of the ${gender}`) }),
  );
}

const recordTitle = (): HTMLElement => el("h2", { className: "part-title", text: "Wins against each other" });

/** "15 – 9" in the colours of the two, and what to know about it. */
function scoreBlock(a: PlayerEntry, b: PlayerEntry, winsA: number, winsB: number, note: string): HTMLElement[] {
  return [
    el(
      "div",
      {
        className: "record-score",
        attrs: { role: "img", "aria-label": `${a.name} ${winsA}, ${b.name} ${winsB}` },
      },
      [
        el("span", { className: "record-wins num series-1", text: String(winsA) }),
        el("span", { className: "record-dash", text: "–" }),
        el("span", { className: "record-wins num series-2", text: String(winsB) }),
      ],
    ),
    el("p", { className: "versus-note", text: note }),
  ];
}

const expectedNote = (own: number, other: number): string =>
  `Expected ${formatExpected(own, other)}, from the win chances before each match.`;

/** The score while the matches are on their way: unseen, but as high as the real one. */
function emptyRecord(a: PlayerEntry, b: PlayerEntry, notes: HTMLElement[]): HTMLElement {
  const unseen = el("div", { className: "record-waiting", attrs: { "aria-hidden": "true" } }, [
    ...scoreBlock(a, b, 0, 0, expectedNote(1, 1)),
    ...notes,
  ]);
  return el("section", { className: "record" }, [recordTitle(), unseen]);
}

function recordNote({ matches, expectedA, expectedB }: H2HRecord): string {
  if (matches.length === 0) return "They have not met in a rated match.";
  return expectedA === null || expectedB === null ? "" : expectedNote(expectedA, expectedB);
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
  /** Where the pair stands on the match-up lists. */
  places: ListPlace[],
): VersusPanel {
  const waiting = emptyRecord(a, b, placeNotes(places, a.gender));
  return {
    element: el("div", { className: "versus panel" }, [chanceBar(a, b), waiting]),
    showRecord: (record) =>
      waiting.replaceWith(
        el("section", { className: "record" }, [
          recordTitle(),
          ...scoreBlock(a, b, record.winsA, record.winsB, recordNote(record)),
          ...placeNotes(places, a.gender),
        ]),
      ),
  };
}

function matchRow(a: PlayerEntry, b: PlayerEntry, match: H2HMatch): HTMLElement {
  const aWon = match.result === "W";
  const winner = match.result === "D" ? null : aWon ? a : b;
  const series = aWon ? "series-1" : "series-2";
  // The winner's sets come first.
  const flip = match.result === "L";
  const { before } = match;
  const score = formatScore(match.score, flip);
  const winnerChance = match.chanceA === null || winner === null ? null : aWon ? match.chanceA : 1 - match.chanceA;
  // Judged on the shown number, so "50%" is never called an upset.
  const upset = winnerChance !== null && Math.round(winnerChance * 100) < 50;

  const where = `${formatDate(match.date)} · ${eventWithRound(match)}`;
  return el("li", { className: `h2h-match${winner ? ` ${series}` : ""}` }, [
    el("div", {}, [
      el("div", { className: "h2h-winner" }, [
        el("span", { className: "h2h-dot", attrs: { "aria-hidden": "true" } }),
        el("span", { className: "h2h-winner-name", text: winner ? `${winner.name} won` : "Draw" }),
        score ? el("span", { className: "h2h-score num", text: score }) : null,
      ]),
      setPoints(match.sets, flip),
    ]),
    el("span", { className: "h2h-event", text: where }),
    el("span", { className: "h2h-chance" }, [
      matchOdds({ before: flip ? [before[1], before[0]] : before, chance: winnerChance }),
      upset ? el("span", { className: "h2h-upset", text: "Upset" }) : null,
    ]),
  ]);
}

/** Why the score has fewer matches than the list. */
function drawsNote(draws: number): HTMLElement | null {
  if (draws === 0) return null;
  const text =
    draws === 1
      ? "1 match was a draw and is not in the score."
      : `${draws} matches were draws and are not in the score.`;
  return el("p", { className: "versus-note", text });
}

/** Every match between the two, newest first. */
export function matchesPanel(a: PlayerEntry, b: PlayerEntry, record: H2HRecord): HTMLElement {
  const count = record.matches.length;
  return el("section", { className: "h2h-matches panel" }, [
    el("h2", {
      className: "part-title",
      text: count === 1 ? "Their only match" : `All ${count} matches, newest first`,
    }),
    el(
      "ol",
      { className: "h2h-list" },
      record.matches.map((match) => matchRow(a, b, match)),
    ),
    drawsNote(record.draws),
  ]);
}
