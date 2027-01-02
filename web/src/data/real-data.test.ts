// Checks the real JSON files in public/data/ against schema.ts, and that they fit
// together. Those files are not in git: `make web-data` makes them. Without them
// these tests are skipped, except on GitHub, where they must be there.

import { existsSync, readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import type { z } from "zod";
import { readLeaderboardFile } from "./leaderboard-file";
import {
  aboutSchema,
  bestSchema,
  consistencySchema,
  distributionsSchema,
  eventSchema,
  finalsSchema,
  guessSchema,
  historySchema,
  leaderboardSchema,
  leaguesSchema,
  monthSchema,
  recentSchema,
  recordsSchema,
  seriesSchema,
  surprisesSchema,
  yearsSchema,
} from "./schema";
import type { LeaderboardData, LeaderboardFile } from "./types";

const DATA = resolve(import.meta.dirname, "../../public/data");
const present = existsSync(resolve(DATA, "leaderboard.json"));

/** The checked file, or an error that names the file and the first wrong fields. */
function read<S extends z.ZodType>(file: string, schema: S): z.infer<S> {
  const result = schema.safeParse(JSON.parse(readFileSync(resolve(DATA, file), "utf8")));
  if (result.success) return result.data;
  const problems = result.error.issues.slice(0, 5).map((issue) => `${issue.path.join(".")}: ${issue.message}`);
  throw new Error(`${file} does not match src/data/schema.ts:\n  ${problems.join("\n  ")}`);
}

/** The players, put together from the lists in the file. A list with another length gives a player with a hole. */
function readLeaderboard(): LeaderboardData {
  const file = JSON.parse(readFileSync(resolve(DATA, "leaderboard.json"), "utf8")) as LeaderboardFile;
  for (const gender of ["men", "women"] as const) {
    const lengths = new Set(Object.values(file[gender].players).map((list) => list.length));
    expect(lengths.size).toBe(1);
  }
  return leaderboardSchema.parse(readLeaderboardFile(file));
}

/** "11-8 9-11 11-5" gives [2, 1]. */
function setsWon(sets: string): [number, number] {
  const won = sets.split(" ").map((set) => {
    const [own, other] = set.split("-").map(Number) as [number, number];
    return own > other;
  });
  return [won.filter(Boolean).length, won.filter((own) => !own).length];
}

describe.skipIf(!present && !process.env.CI)("the files from make web-data", () => {
  it("leaderboard.json has the right shape, and lists players by rating", () => {
    const data = readLeaderboard();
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

  it("the files of the tournament series count the same matches, events and titles as the other pages", () => {
    const { series, events } = read("about.json", aboutSchema);
    const { finals } = read("finals.json", finalsSchema);
    expect(Object.keys(series).sort()).toEqual([...new Set(events.map((e) => e.competition))].sort());
    for (const [name, file] of Object.entries(series)) {
      const found = read(`series/${file}.json`, seriesSchema);
      expect(found.name).toBe(name);
      const own = events.filter((e) => e.competition === name);
      const names = new Set(own.map((e) => e.name));
      for (const gender of ["men", "women"] as const) {
        const { titles, players } = found[gender];
        // Two players per match.
        const matches = own.reduce((sum, e) => sum + e[gender], 0);
        expect(players.reduce((sum, p) => sum + p.matches, 0)).toBe(2 * matches);
        const won = titles.reduce((sum, { won: list }) => sum + list.length, 0);
        expect(won).toBe(finals.filter((f) => f.gender === gender && names.has(f.event)).length);
        for (const { player, wins, losses, events: played, matches: all } of players) {
          expect(found.players[player]).toBeDefined();
          expect(wins + losses).toBeLessThanOrEqual(all);
          expect(played).toBeLessThanOrEqual(own.filter((e) => e[gender] > 0).length);
        }
        // A line opens the Matches tab with this series chosen, which counts them again.
        for (const { player, matches: all, wins, events: played } of players.slice(0, 3)) {
          const points = read(`history/${player}.json`, historySchema).points.filter((p) => p.competition === name);
          expect([points.length, points.filter((p) => p.result === "W").length]).toEqual([all, wins]);
          expect(new Set(points.map((p) => p.event_sk)).size).toBe(played);
        }
      }
    }
  });

  it("years.json counts the same matches and titles as the player pages and finals.json", () => {
    const { min_matches, players, years } = read("years.json", yearsSchema);
    const { finals } = read("finals.json", finalsSchema);
    const names = years.map(({ year }) => year);
    expect(names).toEqual([...names].sort().reverse());
    // Most players are there in more than one year.
    const histories = new Map<string, z.infer<typeof historySchema>["points"]>();
    const pointsOf = (player: string) => {
      const points = histories.get(player) ?? read(`history/${player}.json`, historySchema).points;
      histories.set(player, points);
      return points;
    };
    for (const { year, men, women, finals: count } of years) {
      expect(finals.filter((f) => f.date.startsWith(year)).length).toBe(count);
      for (const lists of [men, women]) {
        const ordered = (values: number[]) => expect(values).toEqual([...values].sort((a, b) => b - a));
        ordered(lists.titles.map(({ won }) => won.length));
        expect(new Set(lists.players.map(({ player }) => player)).size).toBe(lists.players.length);
        for (const { player, won, finals: played } of lists.titles) {
          const own = finals.filter((f) => f.date.startsWith(year) && [f.winner, f.loser].includes(player));
          expect(own.length).toBe(played);
          expect(own.filter((f) => f.winner === player).map((f) => f.event)).toEqual(won.map((f) => f.event));
          for (const { loser } of won) expect(players[loser]).toBeDefined();
        }
        // A line opens the Matches tab with this year chosen, which counts them again.
        for (const { player, matches, wins, losses, before, after } of lists.players) {
          expect(players[player]).toBeDefined();
          expect(matches).toBeGreaterThanOrEqual(min_matches);
          const own = pointsOf(player).filter((p) => p.date?.startsWith(year));
          const count = (result: "W" | "L") => own.filter((p) => p.result === result).length;
          expect([own.length, count("W"), count("L")]).toEqual([matches, wins, losses]);
          if (before === undefined || after === undefined) continue;
          // Up or down, from the rating after the last match before this year.
          const earlier = pointsOf(player).filter((p) => p.date && p.date < year);
          expect(earlier.at(-1)?.rating).toBeCloseTo(before, 0);
          expect(own.at(-1)?.rating).toBeCloseTo(after, 0);
        }
      }
    }
  }, 60_000);

  it("leagues.json fits together, and has the competitions of about.json", () => {
    const leagues = read("leagues.json", leaguesSchema);
    const known = new Set(read("about.json", aboutSchema).events.map((e) => e.competition));
    for (const gender of ["men", "women"] as const) {
      expect(leagues[gender].length).toBeGreaterThan(0);
      const names = leagues[gender].map((row) => `${row.league} ${row.competition}`);
      expect(new Set(names).size).toBe(names.length);
      for (const row of leagues[gender]) {
        expect(known).toContain(row.competition);
        expect(row.matches).toBeGreaterThanOrEqual(leagues.min_matches);
        expect(row.matches).toBeLessThanOrEqual(row.played);
        expect(row.lowest).toBeLessThanOrEqual(row.average);
        expect(row.average).toBeLessThanOrEqual(row.highest);
      }
    }
  });

  it("records.json runs to today, and the chances of a title fit its matches", () => {
    const records = read("records.json", recordsSchema);
    const board = readLeaderboard();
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

  // The game is off the site for now, and so is its data (web/README.md).
  it.skipIf(!existsSync(resolve(DATA, "../../html/guess.html")))(
    "guess.json has enough matches for a game, and every player in them",
    () => {
      const { players, matches } = read("guess.json", guessSchema);
      for (const gender of ["men", "women"]) {
        expect(matches.filter((m) => m.gender === gender).length).toBeGreaterThan(50);
      }
      for (const { a, b, chance_a } of matches) {
        expect(players[a]?.player_sk).toBe(a);
        expect(players[b]?.player_sk).toBe(b);
        expect(Math.round(chance_a * 100)).not.toBe(50);
      }
    },
  );

  it("best.json has ordered lists, each with enough matches and a player for every row", () => {
    const { players, lists } = read("best.json", bestSchema);
    for (const gender of ["men", "women"] as const) {
      for (const list of Object.values(lists)) {
        const rows = list[gender];
        expect(rows.length).toBeGreaterThan(0);
        const rates = rows.map((row) => row.rate);
        expect(rates).toEqual([...rates].sort((a, b) => b - a));
        for (const row of rows) {
          expect(row.played).toBeGreaterThanOrEqual(list.minimum);
          expect(row.rate).toBeCloseTo((100 * row.won) / row.played, 0);
          expect(players[row.player]?.player_sk).toBe(row.player);
        }
      }
    }
  });

  it("best.json has the highest set-rating and points-rating first", () => {
    const { players, units } = read("best.json", bestSchema);
    for (const { men, women } of Object.values(units)) {
      for (const rows of [men, women]) {
        expect(rows.length).toBeGreaterThan(0);
        const ratings = rows.map((row) => row.rating);
        expect(ratings).toEqual([...ratings].sort((a, b) => b - a));
        for (const { player } of rows) expect(players[player]?.player_sk).toBe(player);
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

  it("consistency.json is ordered most consistent first and matches the player histories", () => {
    const data = read("consistency.json", consistencySchema);
    for (const gender of ["men", "women"] as const) {
      const rows = data[gender];
      expect(rows.length).toBeGreaterThan(0);
      const ratios = rows.map((row) => row.ratio);
      expect(ratios).toEqual([...ratios].sort((a, b) => a - b));
      for (const row of rows) {
        expect(data.players[row.player]?.player_sk).toBe(row.player);
        expect(row.matches).toBeGreaterThanOrEqual(data.min_matches);
        expect(row.fav_won).toBeLessThanOrEqual(row.fav_played);
        expect(row.dog_won).toBeLessThanOrEqual(row.dog_played);
        expect(row.fav_played + row.dog_played).toBeLessThanOrEqual(row.matches);
      }
      // Top rows must agree with the summary written into each player's history file.
      for (const [index, row] of rows.slice(0, 5).entries()) {
        const { player, ...stats } = row;
        const history = read(`history/${player}.json`, historySchema);
        expect(history.consistency, `consistency of ${player}`).toEqual({
          ...stats,
          place: index + 1,
          of: rows.length,
        });
      }
    }
  });

  it("distributions.json has sorted values and matching counts for every series", () => {
    const data = read("distributions.json", distributionsSchema);
    for (const gender of ["men", "women"] as const) {
      for (const [kind, series] of Object.entries(data[gender])) {
        expect(series.values.length, `${gender}.${kind}`).toBe(series.n);
        expect(series.n, `${gender}.${kind}`).toBeGreaterThan(0);
        expect(
          series.values.every((value, i) => i === 0 || value >= (series.values[i - 1] ?? Number.NEGATIVE_INFINITY)),
          `${gender}.${kind} sorted`,
        ).toBe(true);
        expect(series.min, `${gender}.${kind} min`).toBeLessThanOrEqual(series.median);
        expect(series.median, `${gender}.${kind} max`).toBeLessThanOrEqual(series.max);
        expect(series.min).toBeLessThanOrEqual(series.mean);
        expect(series.mean).toBeLessThanOrEqual(series.max);
        expect(series.min).toBeCloseTo(series.values[0] ?? 0, 3);
        expect(series.max).toBeCloseTo(series.values.at(-1) ?? 0, 3);
      }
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
        for (const [date, round, team, winner, loser, , score, , , , , sets] of event[gender]) {
          used.add(winner).add(loser);
          if (sets) expect(setsWon(sets).join("-"), facts.name).toBe(score);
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
      ...[records.men, records.women].flatMap(({ titles }) => titles),
      ...read("years.json", yearsSchema).years.flatMap(({ men, women }) =>
        [...men.titles, ...women.titles].flatMap(({ won }) => won),
      ),
    ];
    for (const { event, event_sk } of linked) expect(events.get(event_sk), event).toBe(event);
  });

  it("every past month has a file, with players of the list of today by rating", () => {
    const board = readLeaderboard();
    const { months } = board;
    expect(months.length).toBeGreaterThan(0);
    expect(months).toEqual([...new Set(months)].sort());
    expect(readdirSync(resolve(DATA, "months")).sort()).toEqual(months.map((month) => `${month}.json`));
    const latest = [board.men.latest_match_date ?? "", board.women.latest_match_date ?? ""].sort().at(-1) ?? "";
    const today = {
      men: new Set(board.men.players.map((p) => p.player_sk)),
      women: new Set(board.women.players.map((p) => p.player_sk)),
    };
    for (const month of months) {
      const data = read(`months/${month}.json`, monthSchema);
      expect(data.month).toBe(month);
      // The last day of that month, and the month is over.
      expect(data.end).toBe(
        new Date(Date.UTC(Number(month.slice(0, 4)), Number(month.slice(5)), 0)).toISOString().slice(0, 10),
      );
      expect(data.end < latest).toBe(true);
      for (const gender of ["men", "women"] as const) {
        const { player_sk, rating, last_match_date, peak_rating, matches, wins, losses } = data[gender];
        expect(player_sk.length).toBeGreaterThan(0);
        for (const list of Object.values(data[gender])) expect(list.length).toBe(player_sk.length);
        expect(player_sk.every((sk) => today[gender].has(sk))).toBe(true);
        expect(rating.every((value, i) => i === 0 || value <= (rating[i - 1] ?? 0))).toBe(true);
        expect(rating.every((value, i) => value <= (peak_rating[i] ?? 0))).toBe(true);
        expect(matches.every((played, i) => (wins[i] ?? 0) + (losses[i] ?? 0) <= played)).toBe(true);
        expect(last_match_date.every((date) => date <= data.end)).toBe(true);
      }
    }
  }, 60_000);

  it("the number one of every past month is the number one on Records", () => {
    const records = read("records.json", recordsSchema);
    const { months } = readLeaderboard();
    for (const month of months) {
      const data = read(`months/${month}.json`, monthSchema);
      for (const gender of ["men", "women"] as const) {
        const { player_sk, matches, last_match_date } = data[gender];
        // The default list, as in stats/players.ts: 5 or more matches, the last one within 365 days.
        const yearBefore = new Date(Date.parse(data.end) - 365 * 24 * 60 * 60 * 1000).toISOString().slice(0, 10);
        const first = player_sk.find((_, i) => (matches[i] ?? 0) >= 5 && (last_match_date[i] ?? "") >= yearBefore);
        const spell = records[gender].number_ones.find(({ from, to }) => from <= data.end && data.end <= to);
        expect(first, `number one of the ${gender} in ${month}`).toBe(spell?.player.player_sk);
      }
    }
  }, 60_000);

  it("a past month says the same as the matches in the histories up to then", () => {
    const { months } = readLeaderboard();
    for (const month of [months[0], months[Math.floor(months.length / 2)], months.at(-1)]) {
      const data = read(`months/${month}.json`, monthSchema);
      for (const { player_sk, rating, peak_rating, matches, wins, last_match_date } of [data.men, data.women]) {
        player_sk.slice(0, 100).forEach((sk, i) => {
          const points = read(`history/${sk}.json`, historySchema).points.filter((p) => p.date && p.date <= data.end);
          expect(points.length, `matches of ${sk} up to ${month}`).toBe(matches[i]);
          expect(points.filter((p) => p.result === "W").length).toBe(wins[i]);
          expect(points.at(-1)?.rating).toBe(rating[i]);
          expect(points.at(-1)?.date).toBe(last_match_date[i]);
          expect(Math.max(...points.map((p) => p.rating))).toBe(peak_rating[i]);
        });
      }
    }
  }, 60_000);

  it("every listed player has a history file with the right shape", () => {
    const data = readLeaderboard();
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
      const wrongSets = history.points.find((p) => p.sets && setsWon(p.sets).join("-") !== p.score);
      expect(wrongSets, `sets of a match of ${player.name}`).toBeUndefined();
      for (const [won, played] of [history.serves?.serve, history.serves?.receive].flatMap((c) => (c ? [c] : []))) {
        expect(won).toBeLessThan(played);
      }
      // The same sets as in the scores, and points of no more matches than were played.
      const scores = history.points.flatMap((p) => (p.score ? [p.score.split("-").map(Number)] : []));
      const [won, lost] = [0, 1].map((side) => scores.reduce((sum, score) => sum + (score[side] ?? 0), 0));
      expect([history.totals?.sets?.won ?? 0, history.totals?.sets?.lost ?? 0], `sets of ${player.name}`).toEqual([
        won,
        lost,
      ]);
      expect(history.totals?.points?.matches ?? 0).toBeLessThanOrEqual(player.matches);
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
      // The player page shows finals twice, under "By round" and under "Clutch". Both open the page Winners.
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
