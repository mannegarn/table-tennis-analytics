// Sums for the player details page, all from one player's history file.
// Pure functions, tested in player-record.test.ts.

import type { ClutchCount, HistoryFile, HistoryPoint } from "@/data/types";
import { leagueOf } from "@/stats/leagues";
import { isKind, KIND_NAMES, OPPONENT_KINDS } from "@/stats/match-kinds";
import { type Opponent, opponents } from "@/stats/opponents";
import { MAX_SURE_RD } from "@/stats/players";
import { fairCoinChance } from "@/stats/surprises";

/** Fewest matches with a winner before a pair can be a stand-out match-up. */
export const MIN_MEETINGS = 3;

/** Shorter winning streaks are not worth a line. */
const MIN_STREAK = 5;

/** Matches won in a row. */
export interface Streak {
  wins: number;
  from: string;
  to: string;
  /** Opponent of the first match after it that was not won. Null while it still runs. */
  endedBy: string | null;
}

/** The longest one, or the first of them if there are more. The Records page counts the same
    way (longest_streaks in app/lib/records.py), and a browser test compares the two. */
export function longestStreak(points: HistoryPoint[]): Streak | null {
  let best: Streak | null = null;
  let from = 0;
  for (let i = 0; i <= points.length; i++) {
    if (points[i]?.result === "W") continue;
    const [first, last] = [points[from], points[i - 1]];
    if (first?.date && last?.date && i - from > (best?.wins ?? MIN_STREAK - 1)) {
      best = { wins: i - from, from: first.date, to: last.date, endedBy: points[i]?.opponent ?? null };
    }
    from = i + 1;
  }
  return best;
}

export interface RateRow {
  label: string;
  wins: number;
  losses: number;
  /** Matches without a winner: some singles in World Cup groups, and team matches. */
  draws: number;
  /** Null without a match to count. */
  percent: number | null;
}

/** The same rows twice: the player's own singles, and how their team did. */
export interface TeamRates {
  own: RateRow[];
  team: RateRow[];
  /** Team matches with no known result, left out of `team`. */
  unknown: number;
}

export interface Highlights {
  dominant: Opponent | null;
  toughest: Opponent | null;
  better: Opponent | null;
  worse: Opponent | null;
  upsetWin: HistoryPoint | null;
  upsetLoss: HistoryPoint | null;
}

const percentOf = (wins: number, all: number): number | null => (all > 0 ? (100 * wins) / all : null);

/** A player's own matches. As on every page, a draw does not count in the win %. */
function rateRow(label: string, points: HistoryPoint[]): RateRow {
  const count = (result: HistoryPoint["result"]): number => points.filter((p) => p.result === result).length;
  const [wins, losses] = [count("W"), count("L")];
  return { label, wins, losses, draws: count("D"), percent: percentOf(wins, wins + losses) };
}

/** The line of byUnit that opens all matches. */
export const MATCHES_ROW = "Matches";

/** Matches, sets and points won and lost. Without sets or points if they are not known for any match. */
export function byUnit(points: HistoryPoint[], totals: HistoryFile["totals"]): RateRow[] {
  const units = [
    { label: "Sets", total: totals?.sets },
    { label: "Points", total: totals?.points },
  ];
  return [
    rateRow(MATCHES_ROW, points),
    ...units.flatMap(({ label, total }) =>
      total
        ? [
            {
              label,
              wins: total.won,
              losses: total.lost,
              draws: 0,
              percent: percentOf(total.won, total.won + total.lost),
            },
          ]
        : [],
    ),
  ];
}

/** Against left-handers, penholders, defenders and Chinese players. Without the ones never met. */
export function byKind(points: HistoryPoint[]): RateRow[] {
  return OPPONENT_KINDS.map((kind) =>
    rateRow(
      KIND_NAMES[kind],
      points.filter((point) => isKind(point, kind)),
    ),
  ).filter((row) => played(row) > 0);
}

/** A row with the win rate that the win chances before its matches give. */
export interface TableRow extends RateRow {
  expected: number;
}

/** Fewest matches with a winner on a table brand before its win rate says something. */
const MIN_ON_TABLE = 5;

/** Per brand of the table, most matches first. Only WTT events say which table they use. */
export function byTable(points: HistoryPoint[]): TableRow[] {
  const brands = [...new Set(points.flatMap(({ table }) => (table ? [table] : [])))];
  return brands
    .map((brand): TableRow => {
      const own = points.filter(({ table }) => table === brand);
      const decided = own.filter(({ result }) => result !== "D");
      const sum = decided.reduce((all, { expected_win }) => all + (expected_win ?? 0), 0);
      return { ...rateRow(brand, own), expected: percentOf(sum, decided.length) ?? 0 };
    })
    .filter(({ wins, losses }) => wins + losses >= MIN_ON_TABLE)
    .sort((a, b) => played(b) - played(a));
}

export const played = (row: RateRow): number => row.wins + row.losses + row.draws;

/** Matches per competition. Names come from leagues.ts. */
function leagueGroups(points: HistoryPoint[]): Map<string, HistoryPoint[]> {
  const groups = new Map<string, HistoryPoint[]>();
  for (const point of points) {
    const { name } = leagueOf(point.league);
    groups.set(name, [...(groups.get(name) ?? []), point]);
  }
  return groups;
}

/** Wins and losses per competition, most matches first. */
export function byLeague(points: HistoryPoint[]): RateRow[] {
  return [...leagueGroups(points)]
    .map(([name, group]) => rateRow(name, group))
    .filter((row) => played(row) > 0)
    .sort((a, b) => played(b) - played(a));
}

/** The row that opens the finals of the player. */
export const FINALS_ROW = "Finals";

const NAMED_ROUNDS: Record<string, string> = { F: FINALS_ROW, SF: "Semi-finals", QF: "Quarter-finals" };
const OTHER_ROUNDS = "Other rounds";

/** The line of byRound a match is in. Null for a match in a team event. */
export function roundGroup(point: HistoryPoint): string | null {
  return point.team ? null : (NAMED_ROUNDS[point.round ?? ""] ?? OTHER_ROUNDS);
}

/** Wins and losses per round of singles events. Team matches are in byTeam. */
export function byRound(points: HistoryPoint[]): RateRow[] {
  return [...Object.values(NAMED_ROUNDS), OTHER_ROUNDS]
    .map((label) =>
      rateRow(
        label,
        points.filter((p) => roundGroup(p) === label),
      ),
    )
    .filter((row) => played(row) > 0);
}

/** Fewest finals, deciding sets or sets at deuce before a win rate says something. */
export const MIN_CLUTCH = 5;

/** By luck alone, 1 in 10 players would be this many standard deviations off or more. */
const NOT_JUST_LUCK = 1.64;

/** Fewer percentage points than this from expected is as good as equal. */
const AS_EXPECTED = 3;

export type Verdict = "better" | "maybe-better" | "usual" | "maybe-worse" | "worse";

/** The win rate and the expected one in percent, or null with too few to compare. */
export function clutchRate({
  played,
  won,
  expected,
}: ClutchCount): { percent: number; expected: number; verdict: Verdict } | null {
  if (played < MIN_CLUTCH) return null;
  const spread = Math.sqrt(expected * (1 - expected / played));
  const off = spread > 0 ? (won - expected) / spread : 0;
  const side = off > 0 ? "better" : "worse";
  const near = (100 * Math.abs(won - expected)) / played < AS_EXPECTED;
  return {
    percent: (100 * won) / played,
    expected: (100 * expected) / played,
    verdict: Math.abs(off) >= NOT_JUST_LUCK ? side : near ? "usual" : `maybe-${side}`,
  };
}

/** One singles match per team match: with two singles in one, the team still played once. */
function oncePerTeamMatch(points: HistoryPoint[]): HistoryPoint[] {
  return [...new Map(points.filter((p) => p.team_match !== undefined).map((p) => [p.team_match, p])).values()];
}

/**
 * Team events: the player's own singles next to the result of the whole team
 * match. They differ, as a player can win their match while the team loses.
 */
export function byTeam(points: HistoryPoint[]): TeamRates {
  const all = points.filter((p) => p.team);
  const leagues = [...leagueGroups(all)].sort((a, b) => b[1].length - a[1].length);
  const groups: [string, HistoryPoint[]][] = [
    ["All team events", all],
    ...(leagues.length > 1 ? leagues : []),
    ["Team finals", all.filter((p) => p.round === "F")],
  ];
  const teamRow = (label: string, group: HistoryPoint[]): RateRow => {
    const count = (result: string): number => oncePerTeamMatch(group).filter((p) => p.team_result === result).length;
    const [wins, losses, draws] = [count("W"), count("L"), count("D")];
    // A team that drew did not win, so here a draw does count.
    return { label, wins, losses, draws, percent: percentOf(wins, wins + losses + draws) };
  };
  const rows = groups
    .map(([label, group]) => ({ own: rateRow(label, group), team: teamRow(label, group) }))
    .filter(({ own, team }) => played(own) + played(team) > 0);
  return {
    own: rows.map((r) => r.own),
    team: rows.map((r) => r.team),
    unknown: oncePerTeamMatch(all).filter((p) => !p.team_result).length,
  };
}

/**
 * If Glicko-2 were right, the chance of a record at least this far from
 * expected, on the same side. Same sum as `record_chance` in app/lib/surprises.py.
 */
export function recordChance(chances: number[], wins: number): number {
  let dist = [1];
  for (const p of chances) {
    const next = new Array<number>(dist.length + 1).fill(0);
    dist.forEach((q, k) => {
      next[k]! += q * (1 - p);
      next[k + 1]! += q * p;
    });
    dist = next;
  }
  const expected = chances.reduce((sum, p) => sum + p, 0);
  const tail = wins >= expected ? dist.slice(wins) : dist.slice(0, wins + 1);
  return Math.min(
    tail.reduce((sum, q) => sum + q, 0),
    1,
  );
}

/** The item with the lowest score. The more recent one wins a tie. */
function lowest<T>(items: T[], score: (item: T) => number, recency: (item: T) => number): T | null {
  const [first] = [...items].sort((a, b) => score(a) - score(b) || recency(b) - recency(a));
  return first ?? null;
}

/** The match-ups that stand out, or null where there is none. */
export function highlights(points: HistoryPoint[], list: Opponent[] = opponents(points)): Highlights {
  const rivals = list.filter((o) => o.wins + o.losses >= MIN_MEETINGS);
  const latest = (o: Opponent): number => o.latest;
  // One-sided: how rare the record would be if every match were 50/50.
  const oneSided = (o: Opponent): number => fairCoinChance(Math.max(o.wins, o.losses), o.wins + o.losses);
  // Surprising: at least one whole win away from what Glicko-2 expected.
  const offBy = (o: Opponent): number => (o.expected === null ? 0 : o.wins - o.expected);
  const rarity = (o: Opponent): number => recordChance(o.chances, o.wins);

  // Judged on the shown percentage, so "50%" is never called a surprise.
  const chance = (p: HistoryPoint): number => p.expected_win ?? 0.5;
  const shown = (p: HistoryPoint): number => Math.round(chance(p) * 100);
  const order = new Map(points.map((p, i) => [p, i]));
  const recency = (p: HistoryPoint): number => order.get(p) ?? 0;
  const sure = points.filter((p) => p.match_rd !== null && p.match_rd <= MAX_SURE_RD);

  const dominant = lowest(
    rivals.filter((o) => o.wins > o.losses),
    oneSided,
    latest,
  );
  const toughest = lowest(
    rivals.filter((o) => o.losses > o.wins),
    oneSided,
    latest,
  );
  return {
    dominant,
    toughest,
    // Someone else than the card before, or both would often show the same person.
    better: lowest(
      rivals.filter((o) => offBy(o) >= 1 && o !== dominant),
      rarity,
      latest,
    ),
    worse: lowest(
      rivals.filter((o) => offBy(o) <= -1 && o !== toughest),
      rarity,
      latest,
    ),
    upsetWin: lowest(
      sure.filter((p) => p.result === "W" && shown(p) < 50),
      chance,
      recency,
    ),
    upsetLoss: lowest(
      sure.filter((p) => p.result === "L" && shown(p) > 50),
      (p) => -chance(p),
      recency,
    ),
  };
}
