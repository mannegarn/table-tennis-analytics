// Sums for the player details page, all from one player's history file.
// Pure functions, tested in player-record.test.ts.

import type { HistoryPoint } from "@/data/types";
import { leagueOf } from "@/stats/leagues";
import { fairCoinChance } from "@/stats/surprises";

/** Fewest matches with a winner before a pair can be a stand-out match-up. */
export const MIN_MEETINGS = 3;

/** Highest RD, for both players before the match, for a surprising win or loss.
    Above this a rating is still a rough guess, so its win chance is too. It
    takes about 20 to 30 matches to get below it. */
export const MAX_UPSET_RD = 100;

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
    way (winning_streaks in app/lib/records.py), and a browser test compares the two. */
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
  /** Only a team match can be a draw. It counts as played, but not as won. */
  draws: number;
}

/** The same rows twice: the player's own singles, and how their team did. */
export interface TeamRates {
  own: RateRow[];
  team: RateRow[];
  /** Team matches with no known result, left out of `team`. */
  unknown: number;
}

/** Everything against one opponent. */
export interface Opponent {
  sk: string;
  name: string;
  /** All matches, also those with no winner recorded. */
  matches: number;
  wins: number;
  losses: number;
  /** Wins Glicko-2 expected, from the chance before each match. Null if a chance is missing. */
  expected: number | null;
  /** The chances behind `expected`. */
  chances: number[];
  /** Position of their latest match in the history. Higher is more recent. */
  latest: number;
}

export interface Highlights {
  dominant: Opponent | null;
  toughest: Opponent | null;
  better: Opponent | null;
  worse: Opponent | null;
  upsetWin: HistoryPoint | null;
  upsetLoss: HistoryPoint | null;
}

function rateRow(label: string, points: HistoryPoint[]): RateRow {
  return {
    label,
    wins: points.filter((p) => p.result === "W").length,
    losses: points.filter((p) => p.result === "L").length,
    draws: 0,
  };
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

/** Wins and losses per round of singles events. Team matches are in byTeam. */
export function byRound(points: HistoryPoint[]): RateRow[] {
  const singles = points.filter((p) => !p.team);
  const named = ["F", "SF", "QF"];
  const inRound = (code: string): HistoryPoint[] => singles.filter((p) => p.round === code);
  return [
    rateRow("Finals", inRound("F")),
    rateRow("Semi-finals", inRound("SF")),
    rateRow("Quarter-finals", inRound("QF")),
    rateRow(
      "Other rounds",
      singles.filter((p) => !named.includes(p.round ?? "")),
    ),
  ].filter((row) => played(row) > 0);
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
    return { label, wins: count("W"), losses: count("L"), draws: count("D") };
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

export function opponents(points: HistoryPoint[]): Opponent[] {
  const bySk = new Map<string, Opponent>();
  points.forEach((point, index) => {
    let entry = bySk.get(point.opponent_sk);
    if (!entry) {
      entry = {
        sk: point.opponent_sk,
        name: point.opponent,
        matches: 0,
        wins: 0,
        losses: 0,
        expected: 0,
        chances: [],
        latest: index,
      };
      bySk.set(point.opponent_sk, entry);
    }
    entry.matches += 1;
    entry.latest = index;
    if (point.result === "D") return; // No winner: left out of the sums.
    if (point.result === "W") entry.wins += 1;
    else entry.losses += 1;
    if (point.expected_win === null || entry.expected === null) {
      entry.expected = null;
    } else {
      entry.expected += point.expected_win;
      entry.chances.push(point.expected_win);
    }
  });
  return [...bySk.values()];
}

/**
 * Opponents with the most matches, wins or losses. Only those met at least
 * twice. Ties: the more one-sided record first, then the latest meeting.
 */
export function topOpponents(list: Opponent[], by: "matches" | "wins" | "losses", count: number): Opponent[] {
  const against = (o: Opponent): number => (by === "wins" ? o.losses : by === "losses" ? o.wins : 0);
  return list
    .filter((o) => o.matches >= 2 && o[by] > 0)
    .sort((a, b) => b[by] - a[by] || against(a) - against(b) || b.latest - a.latest)
    .slice(0, count);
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
  const sure = points.filter((p) => p.match_rd !== null && p.match_rd <= MAX_UPSET_RD);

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
