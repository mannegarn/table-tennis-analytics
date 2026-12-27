// Win rates of one player: per competition, per round, and in team events.

import { infoHint, infoPair, infoPanel } from "@/components/info-panel";
import type { HistoryPoint } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDates, formatPercent } from "@/lib/format";
import { finalsLink } from "./finals-link";
import type { MatchFilter } from "./match-filter";
import { byLeague, byRound, byTeam, FINALS_ROW, longestStreak, played, type RateRow } from "./player-record";

/** record: how to show "20 W / 5 L", for a row that opens its matches. */
function rateList(rows: RateRow[], record = (_row: RateRow, text: string): Node => el("span", { text })): HTMLElement {
  return el(
    "ul",
    { className: "rate-list" },
    rows.map((row) => {
      const total = played(row);
      const percent = total > 0 ? (100 * row.wins) / total : 0;
      const fill = el("i");
      fill.style.width = `${percent}%`;
      return el("li", {}, [
        el("span", { className: "rate-label", text: row.label }),
        el("span", { className: "rate-pct num", text: total > 0 ? formatPercent(percent) : "–" }),
        el("span", { className: "rate-bar", attrs: { "aria-hidden": "true" } }, [fill]),
        el("span", { className: "rate-note" }, [
          record(
            row,
            [`${row.wins} W`, row.draws > 0 ? `${row.draws} D` : null, `${row.losses} L`].filter(Boolean).join(" / "),
          ),
        ]),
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

/** Only this player's own singles matches. A line opens its matches: in the list below, or for finals on their page. */
export function singlesRates(
  playerSk: string,
  points: HistoryPoint[],
  openMatches: (filter: Partial<MatchFilter>) => void,
): HTMLElement | null {
  const leagues = byLeague(points);
  const rounds = byRound(points);
  if (leagues.length === 0) return null;
  const opens =
    (key: "league" | "round") =>
    ({ label }: RateRow, text: string): Node => {
      const button = el("button", {
        className: "rate-link",
        text,
        attrs: { type: "button", title: "See these matches", "aria-label": `${label}: ${text}, see these matches` },
      });
      button.addEventListener("click", () => openMatches({ [key]: label }));
      return button;
    };
  const roundRecord = (row: RateRow, text: string): Node =>
    row.label === FINALS_ROW ? finalsLink(playerSk, text) : opens("round")(row, text);
  const inTeams = points.some((p) => p.team);
  const lead = ["This player's own singles matches.", inTeams ? "Those played in team events count too." : ""];
  return infoPanel("Singles win rate", [
    el("p", { className: "pl-lead", text: [...lead, "Open a line to see its matches."].filter(Boolean).join(" ") }),
    infoPair([
      el("div", {}, [el("h3", { text: "By competition" }), rateList(leagues, opens("league"))]),
      rounds.length > 0
        ? el("div", {}, [
            el("h3", { text: inTeams ? "By round, without team events" : "By round" }),
            rateList(rounds, roundRecord),
          ])
        : null,
    ]),
    streakLine(points),
  ]);
}

/** Own singles in team events (purple) next to the team's result (orange). */
export function teamRates(points: HistoryPoint[]): HTMLElement | null {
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
  return infoPanel(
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
