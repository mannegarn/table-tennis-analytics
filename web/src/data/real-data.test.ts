// Checks the real JSON files in public/data/ against schema.ts, and that they fit
// together. Those files are not in git: `make web-data` makes them. Without them
// these tests are skipped, except on GitHub, where they must be there.

import { existsSync, readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import type { z } from "zod";
import {
  aboutSchema,
  bestSchema,
  eventSchema,
  finalsSchema,
  guessSchema,
  historySchema,
  leaderboardSchema,
  recentSchema,
  recordsSchema,
  surprisesSchema,
} from "./schema";

const DATA = resolve(import.meta.dirname, "../../public/data");
const present = existsSync(resolve(DATA, "leaderboard.json"));

/** The checked file, or an error that names the file and the first wrong fields. */
function read<S extends z.ZodType>(file: string, schema: S): z.infer<S> {
  const result = schema.safeParse(JSON.parse(readFileSync(resolve(DATA, file), "utf8")));
  if (result.success) return result.data;
  const problems = result.error.issues.slice(0, 5).map((issue) => `${issue.path.join(".")}: ${issue.message}`);
  throw new Error(`${file} does not match src/data/schema.ts:\n  ${problems.join("\n  ")}`);
}

describe.skipIf(!present && !process.env.CI)("the files from make web-data", () => {
  it("leaderboard.json has the right shape, and lists players by rating", () => {
    const data = read("leaderboard.json", leaderboardSchema);
    for (const gender of ["men", "women"] as const) {
      const ratings = data[gender].players.map((p) => p.rating);
      expect(ratings.length).toBeGreaterThan(0);
      expect(ratings).toEqual([...ratings].sort((a, b) => b - a));
    }
  });

  it("about.json, recent.json and surprises.json have the right shape", () => {
    expect(read("about.json", aboutSchema).events.length).toBeGreaterThan(0);
    expect(read("recent.json", recentSchema).matches).toBeGreaterThan(0);
    expect(read("surprises.json", surprisesSchema).men.length).toBeGreaterThan(0);
  });

  it("records.json runs to today, and the chances of a title fit its matches", () => {
    const records = read("records.json", recordsSchema);
    const board = read("leaderboard.json", leaderboardSchema);
    for (const gender of ["men", "women"] as const) {
      const { number_ones, titles, highest } = records[gender];
      expect(number_ones.at(-1)?.to).toBe(records.to);
      const best = board[gender].players.find((p) => p.player_sk === highest.player.player_sk);
      // Not always the same: this one needs a ± of 100 or less, a peak on the Ratings page does not.
      expect(best?.peak_rating).toBeGreaterThanOrEqual(highest.rating);
      expect(titles.length).toBeGreaterThan(0);
      for (const title of titles) {
        expect(title.wins.at(-1)?.round).toBe("F");
        const product = title.wins.reduce((chance, win) => chance * win.chance, 1);
        expect(product).toBeCloseTo(title.chance, 3);
      }
    }
  });

  it("records.json has every match of a winning streak, as in the history of the player", () => {
    const records = read("records.json", recordsSchema);
    for (const streak of [...records.men.streaks, ...records.women.streaks]) {
      const { player, wins, matches, ended_by } = streak;
      expect(matches.length, player.name).toBe(wins);
      expect(matches[0]?.date).toBe(streak.from);
      expect(matches.at(-1)?.date).toBe(streak.to);
      const { points } = read(`history/${player.player_sk}.json`, historySchema);
      const facts = (p: (typeof points)[number]) => [p.opponent_sk, p.date, p.event, p.score, p.expected_win].join();
      const shown = [...matches, ...(ended_by ? [ended_by] : [])];
      const start = points.findIndex(
        (_, i) => points.slice(i, i + wins).length === wins && points.slice(i, i + wins).every((p) => p.result === "W"),
      );
      const played = points.slice(start, start + shown.length);
      expect(shown.map((m) => [m.opponent.player_sk, m.date, m.event, m.score, m.chance].join())).toEqual(
        played.map(facts),
      );
      expect(points[start + wins]?.result).toBe(ended_by?.result);
    }
  });

  it("guess.json has enough matches for a game, and every player in them", () => {
    const { players, matches } = read("guess.json", guessSchema);
    for (const gender of ["men", "women"]) {
      expect(matches.filter((m) => m.gender === gender).length).toBeGreaterThan(50);
    }
    for (const { a, b, chance_a } of matches) {
      expect(players[a]?.player_sk).toBe(a);
      expect(players[b]?.player_sk).toBe(b);
      expect(Math.round(chance_a * 100)).not.toBe(50);
    }
  });

  it("best.json has ordered lists, each with enough matches and a player for every row", () => {
    const { players, lists, left_hander_gaps } = read("best.json", bestSchema);
    for (const gender of ["men", "women"] as const) {
      for (const list of Object.values(lists)) {
        const { qualified, rows } = list[gender];
        expect(rows.length).toBe(Math.min(qualified, 10));
        const rates = rows.map((row) => row.rate);
        expect(rates).toEqual([...rates].sort((a, b) => b - a));
        for (const row of rows) {
          expect(row.played).toBeGreaterThanOrEqual(list.minimum);
          expect(row.rate).toBeCloseTo((100 * row.won) / row.played, 0);
          expect(players[row.player]?.player_sk).toBe(row.player);
        }
      }
      expect(left_hander_gaps[gender].length).toBeGreaterThan(0);
      for (const { player, rate, other_rate } of left_hander_gaps[gender]) {
        expect(rate).toBeGreaterThan(other_rate);
        expect(players[player]?.player_sk).toBe(player);
      }
    }
  });

  it("finals.json has the newest final first, and a player for every winner and loser", () => {
    const { players, finals } = read("finals.json", finalsSchema);
    expect(finals.length).toBeGreaterThan(0);
    const dates = finals.map((final) => final.date);
    expect(dates).toEqual([...dates].sort().reverse());
    for (const { winner, loser } of finals) {
      expect(players[winner]?.player_sk).toBe(winner);
      expect(players[loser]?.player_sk).toBe(loser);
    }
  });

  it("every event in about.json has a file, and it says the same", () => {
    const { events, latest_match_date } = read("about.json", aboutSchema);
    const { finals } = read("finals.json", finalsSchema);
    const files = readdirSync(resolve(DATA, "events"));
    expect(files.sort()).toEqual(events.map((e) => `${e.event_sk}.json`).sort());
    /** The finals of all event files, written as in finals.json. */
    const found: string[] = [];
    for (const { men, women, ...facts } of events) {
      const event = read(`events/${facts.event_sk}.json`, eventSchema);
      expect(event, facts.name).toMatchObject(facts);
      expect([event.men.length, event.women.length], facts.name).toEqual([men, women]);
      expect(event.in_progress, facts.name).toBe(facts.end > (latest_match_date ?? ""));
      const { players, titles } = event;
      const used = new Set<number>();
      for (const gender of ["men", "women"] as const) {
        for (const [date, round, team, winner, loser, , score] of event[gender]) {
          used.add(winner).add(loser);
          if (round !== "F" || team) continue;
          found.push([facts.event_sk, date, players[winner]?.player_sk, players[loser]?.player_sk, score].join());
          // One final gives one winner: the same as in the title.
          if (titles[gender]) expect(titles[gender], facts.name).toMatchObject({ winner, loser });
        }
        if (titles[gender]) used.add(titles[gender].winner).add(titles[gender].loser);
      }
      // Everyone in the list is in a match or a title, and the other way round.
      expect(
        [...used].sort((a, b) => a - b),
        facts.name,
      ).toEqual(players.map((_, i) => i));
    }
    const names = new Map(events.map((e) => [e.event_sk, e.name]));
    const withoutEvent = found.map((line) => {
      const [sk = "", ...rest] = line.split(",");
      return [names.get(sk), ...rest].join();
    });
    expect(withoutEvent.sort()).toEqual(finals.map((f) => [f.event, f.date, f.winner, f.loser, f.score].join()).sort());
  }, 60_000);

  it("every event that a page links to has a file", () => {
    const events = new Map(read("about.json", aboutSchema).events.map((e) => [e.event_sk, e.name]));
    const records = read("records.json", recordsSchema);
    const linked = [
      ...read("recent.json", recentSchema).titles,
      ...[records.men, records.women].flatMap(({ titles, streaks }) => [
        ...titles,
        ...streaks.flatMap((s) => s.matches),
      ]),
    ];
    for (const { event, event_sk } of linked) expect(events.get(event_sk), event).toBe(event);
  });

  it("every listed player has a history file with the right shape", () => {
    const data = read("leaderboard.json", leaderboardSchema);
    const files = new Set(readdirSync(resolve(DATA, "history")));
    const allFinals = read("finals.json", finalsSchema).finals;
    const events = new Map(read("about.json", aboutSchema).events.map((e) => [e.event_sk, e.name]));
    for (const player of [...data.men.players, ...data.women.players]) {
      const file = `${player.player_sk}.json`;
      expect(files.has(file), `history/${file} for ${player.name}`).toBe(true);
      const history = read(`history/${file}`, historySchema);
      expect(history.player_sk).toBe(player.player_sk);
      // Drawn matches count as played, so this is the same sum as on the page.
      expect(history.points.length).toBe(player.matches);
      const wrongEvent = history.points.find((p) => events.get(p.event_sk) !== p.event);
      expect(wrongEvent, `event of a match of ${player.name}`).toBeUndefined();
      // Draws are left out of Win %, here and under "Singles win rate".
      const decided = player.wins + player.losses;
      expect(player.win_pct, `win % of ${player.name}`).toBeCloseTo(decided > 0 ? (100 * player.wins) / decided : 0, 0);
      for (const { played, won, expected, other_played, other_won } of Object.values(history.clutch ?? {})) {
        expect(won).toBeLessThanOrEqual(played);
        expect(expected).toBeLessThan(played);
        expect(other_won).toBeLessThanOrEqual(other_played);
      }
      // The player page shows finals twice, under "By round" and under "Clutch". Both open the Finals page.
      const finals = history.points.filter((p) => !p.team && p.round === "F");
      expect(history.clutch?.finals?.played ?? 0, `finals of ${player.name}`).toBe(finals.length);
      expect(history.clutch?.finals?.won ?? 0).toBe(finals.filter((p) => p.result === "W").length);
      const listed = allFinals.filter((f) => f.winner === player.player_sk || f.loser === player.player_sk);
      expect(listed.map((f) => [f.date, f.event].join()).sort()).toEqual(
        finals.map((p) => [p.date, p.event].join()).sort(),
      );
    }
  }, 60_000);
});
