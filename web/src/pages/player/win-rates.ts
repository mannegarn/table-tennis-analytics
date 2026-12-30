// Win rates of one player: matches, sets and points, per competition, per round, and in team events.

import { infoHint, infoPair, infoPanel } from "@/components/info-panel";
import type { Panel } from "@/components/page-tabs";
import type { HistoryFile, HistoryPoint } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatDates, formatPercent, formatWhole } from "@/lib/format";
import { recordText } from "@/stats/players";
import { finalsLink } from "./finals-link";
import { matchesLink, type OpenMatches } from "./matches-link";
import {
  byKind,
  byLeague,
  byRound,
  byTable,
  byTeam,
  byUnit,
  FINALS_ROW,
  longestStreak,
  MATCHES_ROW,
  played,
  type RateRow,
} from "./player-record";

/** record: how to show "20 W / 5 L / 1 D", for a row that opens its matches. */
function rateList(rows: RateRow[], record = (_row: RateRow, text: string): Node => el("span", { text })): HTMLElement {
  return el(
    "ul",
    { className: "rate-list" },
    rows.map((row) => {
      const { wins, losses, percent } = row;
      const fill = el("i");
      fill.style.width = `${percent ?? 0}%`;
      return el("li", {}, [
        el("span", { className: "rate-label", text: row.label }),
        el("span", { className: "rate-pct num", text: percent === null ? "–" : formatPercent(percent) }),
        el("span", { className: "rate-bar", attrs: { "aria-hidden": "true" } }, [fill]),
        el("span", { className: "rate-note" }, [record(row, recordText({ matches: played(row), wins, losses }))]),
      ]);
    }),
  );
}

/** "Longest winning streak: 22 matches, 12 Sept – 20 Oct 2023. Ended by Felix LEBRUN." */
function streakLine(points: HistoryPoint[]): HTMLElement | null {
  const streak = longestStreak(points);
  if (!streak) return null;
  const { wins, from, to, endedBy } = streak;
  return el("p", { className: "streak-line" }, [
    el("span", { text: "Longest winning streak: " }),
    el("b", { text: `${wins} matches` }),
    el("span", { text: `, ${formatDates(from, to)}. ${endedBy ? `Ended by ${endedBy}.` : "Not ended yet."}` }),
  ]);
}

/** "Points are known for 308 of 351 matches." Null if all are known. */
function pointsKnown(all: number, known: number): HTMLElement | null {
  if (known >= all) return null;
  const text =
    known > 0
      ? `Points are known for ${formatWhole(known)} of ${countOf(all, "match", "matches")}.`
      : "Points are not known for these matches.";
  return el("p", { className: "rate-about", text });
}

/** Only this player's own singles matches. A line opens its matches: in the list of all matches, or for finals on their page. */
export function singlesRates({ player_sk, points, totals }: HistoryFile, openMatches: OpenMatches): Panel {
  const leagues = byLeague(points);
  const rounds = byRound(points);
  if (leagues.length === 0) return null;
  const opens =
    (key: "league" | "round") =>
    ({ label }: RateRow, text: string): Node =>
      matchesLink(label, text, () => openMatches({ [key]: label }));
  const roundRecord = (row: RateRow, text: string): Node =>
    row.label === FINALS_ROW ? finalsLink(player_sk, text) : opens("round")(row, text);
  const totalRecord = ({ label }: RateRow, text: string): Node =>
    label === MATCHES_ROW ? matchesLink(label, text, () => openMatches({})) : el("span", { text });
  const inTeams = points.some((p) => p.team);
  const lead = ["This player's own singles matches.", inTeams ? "Those played in team events count too." : ""];
  return () =>
    infoPanel(
      "Singles win rate",
      [
        el("p", {
          className: "pl-lead",
          text: [...lead, "Open an underlined record to see its matches."].filter(Boolean).join(" "),
        }),
        infoPair([
          el("div", {}, [
            el("h3", { text: "Matches, sets and points" }),
            rateList(byUnit(points, totals), totalRecord),
            pointsKnown(points.length, totals?.points?.matches ?? 0),
            el("h3", { text: "By competition" }),
            rateList(leagues, opens("league")),
          ]),
          rounds.length > 0
            ? el("div", {}, [
                el("h3", { text: inTeams ? "By round, without team events" : "By round" }),
                rateList(rounds, roundRecord),
              ])
            : null,
        ]),
        streakLine(points),
      ],
      { className: "singles-rates" },
    );
}

/** Against left-handers and so on. A line opens its matches. */
export function kindRates(points: HistoryPoint[], openMatches: OpenMatches): Panel {
  const rows = byKind(points);
  if (rows.length === 0) return null;
  return () =>
    infoPanel("Win rate by type of opponent", [
      rateList(rows, ({ label }, text) => matchesLink(label, text, () => openMatches({ kind: label }))),
      infoHint(
        "Open a line to see its matches. An opponent can count in more than one line. For many players it is not known how they play, so they are missing from those lines.",
      ),
    ]);
}

/** Per brand of the table. The expected rate is beside it, as some brands are only at the strongest events. */
export function tableRates(points: HistoryPoint[], openMatches: OpenMatches): Panel {
  const rows = byTable(points);
  if (rows.length < 2) return null; // One brand has nothing to compare with.
  return () =>
    infoPanel("Win rate by table brand", [
      el(
        "ul",
        { className: "rate-list table-rates" },
        rows.map((row) => {
          const { label, wins, losses, percent, expected } = row;
          const fill = el("i");
          fill.style.width = `${percent ?? 0}%`;
          const mark = el("i", { className: "compare-mark" });
          mark.style.left = `${expected}%`;
          const record = recordText({ matches: played(row), wins, losses });
          return el("li", {}, [
            el("span", { className: "rate-label" }, [
              el("span", { text: label }),
              el("small", { text: `Expected ${formatPercent(expected)}` }),
            ]),
            el("span", { className: "rate-pct num", text: formatPercent(percent ?? 0) }),
            el("span", { className: "compare-bar", attrs: { "aria-hidden": "true" } }, [
              el("span", { className: "rate-bar" }, [fill]),
              mark,
            ]),
            el("span", { className: "rate-note" }, [matchesLink(label, record, () => openMatches({ table: label }))]),
          ]);
        }),
      ),
      infoHint(
        "Only for WTT events. Expected (the thin line) comes from the win chances before these matches. With few matches a difference is mostly luck.",
      ),
    ]);
}

/** Own singles in team events (purple) next to the team's result (orange). */
export function teamRates(points: HistoryPoint[]): Panel {
  const { own, team, unknown } = byTeam(points);
  if (own.length === 0) return null;
  const column = (kind: "own" | "team", title: string, note: string, rows: RateRow[]): HTMLElement =>
    el("div", { className: `rates-${kind}` }, [
      el("h3", { className: "rate-key", text: title }),
      el("p", { className: "rate-about", text: note }),
      rateList(rows),
    ]);
  const notes = [
    "A player can win their own match while the team loses. Team result only covers team matches this player played singles in, and counts each one once.",
    team.some((row) => row.draws > 0) ? "A draw (D) does not count as a win." : null,
    unknown > 0 ? `The team result is not known for ${unknown} team ${unknown === 1 ? "match" : "matches"}.` : null,
  ];
  return () =>
    infoPanel(
      "Win rate in team events",
      [
        infoPair([
          column("own", "Own singles matches", "Did this player win their match?", own),
          column("team", "Team result", "Did the team win the whole match?", team),
        ]),
        infoHint(notes.filter(Boolean).join(" ")),
      ],
      { className: "team-rates" },
    );
}
