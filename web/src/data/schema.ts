// The shape of every JSON file written by app/export_web_data.py (`make web-data`).
//
// This is the only place that describes the data. types.ts takes its types from
// here, and real-data.test.ts checks the real files against it, so a change in the
// Python export that the pages do not know about fails a test.
//
// Every object is strict: a field that is not listed here fails too. That also
// keeps private data out, such as an exact birth date.
//
// Only types.ts and the tests may import this file. Zod is a check for us, and
// visitors should not have to download it.

import { z } from "zod";

/** ISO date, e.g. "2026-11-05". */
const isoDate = z.iso.date();
const count = z.number().int().nonnegative();
/** A month, e.g. "2024-05". */
const yearMonth = z.string().regex(/^\d{4}-(0[1-9]|1[0-2])$/);
/** 0 to 1. */
const chance = z.number().min(0).max(1);
/** 0 to 100. */
const percent = z.number().min(0).max(100);
/** Text, not a number: the ID can be larger than JavaScript numbers hold exactly. */
const playerSk = z.string().regex(/^\d+$/);
/** The points of every set of a match, e.g. "11-8 9-11 11-5". */
const setPoints = z.string().regex(/^\d+-\d+( \d+-\d+)*$/);
/** flagcdn code of a country, e.g. "de" or "gb-eng". */
const countryCode = z.string().regex(/^[a-z]{2}(-[a-z]+)?$/);

/** Text, as playerSk is. */
const eventSk = z.string().regex(/^\d+$/);

export const genderSchema = z.enum(["men", "women"]);

// ---------- leaderboard.json ----------
// In the file each field of the players is a list of its own. This is the shape after
// leaderboard-file.ts has put them together.

export const playerSchema = z.strictObject({
  rank: count,
  player_sk: playerSk,
  name: z.string().min(1),
  org: z.string().nullable(),
  country: z.string(),
  /** e.g. "Asia", "Europe", "Neutral / Other" or "Unknown". */
  continent: z.string(),
  flag_url: z.url().nullable(),
  /** null when the player has no photo. The page shows a placeholder instead. */
  photo_url: z.url().nullable(),
  rating: z.number(),
  rd: z.number(),
  trend: z.number(),
  peak_rating: z.number(),
  peak_date: isoDate.nullable(),
  matches: count,
  wins: count,
  losses: count,
  win_pct: percent,
  style: z.string(),
  grip: z.string(),
  hand: z.string(),
  age: count.nullable(),
  last_match_date: isoDate.nullable(),
});

export const genderBoardSchema = z.strictObject({
  latest_match_date: isoDate.nullable(),
  /** Highest rating first. */
  players: z.array(playerSchema),
});

export const leaderboardSchema = z.strictObject({
  snapshot: z.strictObject({
    marts_built_at_utc: z.string().nullable().optional(),
    last_collected_at_utc: z.string().nullable().optional(),
    exported_at_utc: z.string().optional(),
  }),
  min_matches: count,
  trend_days: count,
  /** Every past month with a file in months/, the oldest first. */
  months: z.array(yearMonth),
  men: genderBoardSchema,
  women: genderBoardSchema,
});

// ---------- months/<YYYY-MM>.json ----------

/**
 * One list per field: the first item of every list is the first player, highest rating
 * first. That is less than half the size of one object per player. Names, photos and
 * countries are in leaderboard.json. No ages: the age at many month ends would give
 * away the month of birth.
 */
export const monthBoardSchema = z.strictObject({
  player_sk: z.array(playerSk),
  rating: z.array(z.number()),
  rd: z.array(z.number()),
  trend: z.array(z.number()),
  /** The highest rating up to then. */
  peak_rating: z.array(z.number()),
  peak_date: z.array(isoDate),
  matches: z.array(count),
  wins: z.array(count),
  losses: z.array(count),
  win_pct: z.array(percent),
  last_match_date: z.array(isoDate),
});

/** The ratings as they stood at the end of a month. */
export const monthSchema = z.strictObject({
  month: yearMonth,
  /** The last day of the month. */
  end: isoDate,
  men: monthBoardSchema,
  women: monthBoardSchema,
});

/** The ratings of two players just before their match, in whole numbers. The first one is the player the
    data is about, or the winner. */
const ratingsBefore = z.tuple([z.int(), z.int()]);

// ---------- history/<player_sk>.json ----------

/** One match in a player's rating history. */
export const historyPointSchema = z.strictObject({
  date: isoDate.nullable(),
  /** Rating and RD after this match. */
  rating: z.number(),
  rd: z.number(),
  delta: z.number(),
  result: z.enum(["W", "L", "D"]),
  /** This player's sets first, e.g. "3-1". */
  score: z.string().nullable(),
  opponent: z.string(),
  opponent_org: z.string().nullable(),
  opponent_sk: playerSk,
  event: z.string(),
  /** The event has a file and a page of its own (events/<event_sk>.json). */
  event_sk: eventSk,
  /** Source ID, e.g. "wtt". Names are in src/stats/leagues.ts. */
  league: z.string(),
  /** The tournament series, as in about.json: "WTT Champions". */
  competition: z.string(),
  /** A singles match inside a team match, e.g. in the Bundesliga. */
  team: z.boolean(),
  /** A code, e.g. "SF". Names are in src/stats/rounds.ts. */
  round: z.string().nullable(),
  expected_win: chance.nullable(),
  /** The higher of the two players' RDs before this match. */
  match_rd: z.number().nullable(),
  before: ratingsBefore,
  /** Only on a singles match inside a team match. The same number for all singles of one team match. */
  team_match: count.optional(),
  /** Did this player's team win that team match? D is a draw, null is not known. */
  team_result: z.enum(["W", "L", "D"]).nullable().optional(),
  /** The lists of the page "Best against" that this match counts for. Left out without any. */
  kinds: z.array(z.enum(["left_handers", "choppers", "chinese", "finals", "deciders"])).optional(),
  /** Sets that reached 10-10: how many this player won, and how many there were. Left out without any. */
  deuce: z.tuple([count, count.positive()]).optional(),
  /** The points of every set, this player's first, e.g. "11-8 9-11 11-5 11-7". Left out when not known. */
  sets: setPoints.optional(),
  /** The brand of the table, e.g. "DHS". Only known for WTT events. */
  table: z.string().min(1).optional(),
});

/** Finals, deciding sets or sets at deuce of one player (app/lib/clutch.py). */
export const clutchCountSchema = z.strictObject({
  played: count.positive(),
  won: count,
  /** Wins of an average player with the same win chances before the match. */
  expected: z.number().nonnegative(),
  /** The rest, to compare with: other rounds, other matches or other sets. */
  other_played: count,
  other_won: count,
});

const wonOfPlayed = z.tuple([count, count.positive()]);

/** Points on serve and when receiving, in the matches with a point-by-point record (app/lib/serve_points.py). */
export const servePointsSchema = z.strictObject({
  matches: count.positive(),
  /** Points won, then points played. */
  serve: wonOfPlayed,
  receive: wonOfPlayed,
  /** Percent of all points of the men or women that the one who serves wins. */
  average: percent,
});

/** All sets or points of one player (app/lib/unit_totals.py). Not the sum of `sets` of the matches:
    some T.League deciding sets start at 6-6, and only points really played count here. */
const unitTotalSchema = z.strictObject({
  /** How many matches this is from. The points of some matches are not known. */
  matches: count.positive(),
  won: count,
  lost: count,
});

/** How closely one player's results follow the win chances before their matches (app/lib/consistency.py). */
export const playerConsistencySchema = z.strictObject({
  ratio: z.number().nonnegative(),
  raw_ratio: z.number().nonnegative(),
  rmse: z.number().nonnegative(),
  expected_rmse: z.number().nonnegative(),
  matches: count.positive(),
  fav_won: count,
  fav_played: count,
  fav_expected: z.number().nonnegative(),
  dog_won: count,
  dog_played: count,
  dog_expected: z.number().nonnegative(),
  place: count.positive().optional(),
  of: count.positive().optional(),
});

/** One rating or win rate of a player, and the place on its list (app/lib/standings.py). */
export const standingSchema = z.strictObject({
  /** Left out if there is no rating of this kind yet. */
  rating: z.int().optional(),
  rd: count.optional(),
  /** Instead of the ±: how far it is from the match-rating or the points-rating. */
  change: z.int().optional(),
  /** Percent won. */
  rate: percent.optional(),
  /** Only for who is on the list: the places by rating and by win rate, and how many are on it. */
  place: count.positive().optional(),
  rate_place: count.positive().optional(),
  of: count.positive().optional(),
});

export const historySchema = z.strictObject({
  player_sk: playerSk,
  /** Oldest first. */
  points: z.array(historyPointSchema),
  /** Only the kinds this player has played, and left out without any. */
  clutch: z
    .strictObject({ finals: clutchCountSchema, deciders: clutchCountSchema, deuce: clutchCountSchema })
    .partial()
    .optional(),
  /** Left out with too few points to say something. */
  serves: servePointsSchema.optional(),
  /** The match-rating, set-rating and points-rating, and every list of best.json the player is on. */
  standings: z
    .partialRecord(
      z.enum([
        "match",
        "sets",
        "points",
        "serve",
        "receive",
        "left_handers",
        "choppers",
        "chinese",
        "finals",
        "deciders",
        "deuce",
      ]),
      standingSchema,
    )
    .optional(),
  totals: z.strictObject({ sets: unitTotalSchema, points: unitTotalSchema }).partial().optional(),
  /** Left out with too few counted matches. */
  consistency: playerConsistencySchema.optional(),
});

// ---------- surprises.json ----------

/**
 * One pair on the surprise list. Player A is the one who did better than
 * Glicko-2 expected, even if they lost more matches.
 */
export const surpriseRowSchema = z.strictObject({
  /** 1 is the rarest record on that gender's list. */
  rank: count,
  a_sk: playerSk,
  a_name: z.string(),
  b_sk: playerSk,
  b_name: z.string(),
  /** Matches with a winner. */
  meetings: count,
  wins_a: count,
  wins_b: count,
  /** Matches with no winner, left out of the sums. */
  no_winner: count,
  expected_a: z.number(),
  expected_b: z.number(),
  /** If Glicko-2 were right, the chance of a record at least this one-sided. */
  chance,
  z: z.number().nullable(),
  last_meeting: isoDate.nullable(),
});

export const surprisesSchema = z.strictObject({
  min_meetings: count,
  men: z.array(surpriseRowSchema),
  women: z.array(surpriseRowSchema),
});

// ---------- about.json ----------

/** One event with senior singles matches. */
export const aboutEventSchema = z.strictObject({
  event_sk: eventSk,
  name: z.string(),
  /** Source ID, e.g. "wtt" or "ttbl". Names and flags are in src/stats/leagues.ts. */
  league: z.string(),
  /** e.g. "WTT Grand Smash" or "Champions League". */
  competition: z.string(),
  /** A league season runs to its planned end, which can be in the future. */
  start: isoDate,
  end: isoDate,
  city: z.string().nullable(),
  country: z.string().nullable(),
  /** Host country. */
  iso: countryCode.nullable(),
  /** Senior singles matches. */
  men: count,
  women: count,
});

/** Matches grouped by the favourite's win chance, e.g. from 70 to 80%. */
const accuracyBandSchema = z.strictObject({
  from: percent,
  to: percent,
  matches: count,
  /** Average win chance of the favourites, in %. */
  expected: percent,
  /** How often they won, in %. */
  won: percent,
});

export const accuracySchema = z.strictObject({
  matches: count,
  expected: percent,
  won: percent,
  /** Matches with no favourite or no winner. */
  left_out: count,
  bands: z.array(accuracyBandSchema),
});

/** The rated matches of one year, of the men or the women. */
export const yearCoverageSchema = z.strictObject({
  year: count,
  first: isoDate,
  last: isoDate,
  matches: count,
  /** Those with the points of each set. */
  set_scores: count,
  /** Those with a record of every point, which says who served. */
  every_point: count,
});

export const aboutSchema = z.strictObject({
  latest_match_date: isoDate.nullable(),
  /** Oldest first. */
  years: z.strictObject({ men: z.array(yearCoverageSchema), women: z.array(yearCoverageSchema) }),
  rated_players: z.strictObject({ men: count, women: count }),
  accuracy: accuracySchema,
  /** The file of each tournament series, by its name: "WTT Champions" is in series/wtt-champions.json. */
  series: z.record(z.string(), z.string().regex(/^[a-z0-9-]+$/)),
  /** Newest first. */
  events: z.array(aboutEventSchema),
});

// ---------- leagues.json ----------

const rating = z.number().positive();

/** One competition of the last 365 days. Only matches with two sure ratings count. */
export const leagueStrengthSchema = z.strictObject({
  /** Source ID, e.g. "wtt" or "ttbl". Names and flags are in src/stats/leagues.ts. */
  league: z.string(),
  /** As in about.json. */
  competition: z.string(),
  /** Matches that count, out of all rated ones that were played. */
  matches: count,
  played: count,
  players: count,
  /** Average rating of the two players before a match, over all matches. */
  match_average: rating,
  /** Each player once, with their average rating there. */
  average: rating,
  lowest: rating,
  highest: rating,
});

export const leaguesSchema = z.strictObject({
  from: isoDate,
  to: isoDate,
  /** Highest ± of a rating that counts as sure. */
  max_rd: z.number(),
  /** Fewest matches for a place on the list. */
  min_matches: count,
  /** Strongest matches first. */
  men: z.array(leagueStrengthSchema),
  women: z.array(leagueStrengthSchema),
});

// ---------- recent.json ----------

/** Just enough of a player for a name, flag and photo. */
export const recentPlayerSchema = playerSchema.pick({ player_sk: true, name: true, flag_url: true, photo_url: true });

/** What one player did in a period: the last 30 days, or a year. The page makes the lists from these. */
const periodRecord = {
  matches: count,
  wins: count,
  losses: count,
  /** The rating before the first match of the period and after the last. Only if it was sure before. */
  before: z.number().optional(),
  after: z.number().optional(),
};

/** One player with enough matches in the last 30 days. */
export const recentRecordSchema = z.strictObject({ player: recentPlayerSchema, ...periodRecord });

export const recentUpsetSchema = z.strictObject({
  winner: recentPlayerSchema,
  loser: recentPlayerSchema,
  /** The winner's chance before the match. */
  chance,
  before: ratingsBefore,
  /** Winner's sets first, e.g. "3-1". */
  score: z.string().nullable(),
  date: isoDate,
  event: z.string(),
});

const recentFinalSchema = z.strictObject({
  winner: recentPlayerSchema,
  loser: recentPlayerSchema,
  /** null after a walkover or an injury. */
  score: z.string().nullable(),
  /** The winner's chance. Both are left out for a final that was not played to the end. */
  chance: chance.optional(),
  before: ratingsBefore.optional(),
});

export const recentTitleSchema = z.strictObject({
  event: z.string(),
  event_sk: eventSk,
  start: isoDate,
  end: isoDate,
  city: z.string().nullable(),
  /** Host country. */
  iso: countryCode.nullable(),
  men: recentFinalSchema.nullable(),
  women: recentFinalSchema.nullable(),
});

const recentListsSchema = z.strictObject({
  /** Everyone with min_matches or more. */
  players: z.array(recentRecordSchema),
  upsets: z.array(recentUpsetSchema),
});

export const recentSchema = z.strictObject({
  from: isoDate,
  to: isoDate,
  days: count,
  max_rd: z.number(),
  /** For a place under wins, risers and fallers. */
  min_matches: count,
  /** The highest win chance for a place under upsets. */
  max_upset_chance: chance,
  matches: count,
  players: count,
  men: recentListsSchema,
  women: recentListsSchema,
  /** Newest event first. */
  titles: z.array(recentTitleSchema),
});

// ---------- records.json ----------

/** An unbroken time as number one, worked out on the last day of each month. */
export const numberOneSchema = z.strictObject({
  player: recentPlayerSchema,
  from: isoDate,
  to: isoDate,
  months: count,
});

export const recordTitleSchema = z.strictObject({
  player: recentPlayerSchema,
  event: z.string(),
  event_sk: eventSk,
  /** Day of the final. */
  date: isoDate,
  /** The chances of all wins below times each other. */
  chance,
  /** One of the biggest titles, and one of the WTT series. A Grand Smash is both. */
  major: z.boolean(),
  wtt: z.boolean(),
  /** Every knock-out and qualifying match, the final last. */
  wins: z.array(
    z.strictObject({
      round: z.string(),
      loser: recentPlayerSchema,
      score: z.string().nullable(),
      chance,
      before: ratingsBefore,
    }),
  ),
});

/** The matches of it are in the history of the player: longestStreak() in pages/records/streaks.ts. */
export const recordStreakSchema = z.strictObject({
  player: recentPlayerSchema,
  /** Rated matches in a row that were all won, or all lost. */
  length: count,
  from: isoDate,
  to: isoDate,
  /** The opponent in the match that ended it. null while it still runs. */
  ended_by: playerSchema.pick({ player_sk: true, name: true }).nullable(),
});

const recordListsSchema = z.strictObject({
  highest: z.strictObject({ player: recentPlayerSchema, rating: z.number(), date: isoDate }),
  /** Oldest first. */
  number_ones: z.array(numberOneSchema),
  titles: z.array(recordTitleSchema),
  upsets: z.array(recentUpsetSchema),
  /** Of wins, the longest first. */
  streaks: z.array(recordStreakSchema),
  losing_streaks: z.array(recordStreakSchema),
});

export const recordsSchema = z.strictObject({
  /** First and last rated match. */
  from: isoDate,
  to: isoDate,
  /** The first month end the number ones are worked out for. */
  number_one_since: isoDate,
  max_rd: z.number(),
  /** The highest win chance for a place under upsets, and the fewest matches for one under streaks. */
  max_upset_chance: chance,
  min_streak: count,
  men: recordListsSchema,
  women: recordListsSchema,
});

// ---------- guess.json ----------

export const guessMatchSchema = z.strictObject({
  id: z.string().regex(/^\d+$/),
  gender: genderSchema,
  event: z.string(),
  /** SF or F. */
  round: z.string(),
  date: isoDate,
  /** The two players. a is the one with the lower ID, so the order gives nothing away. */
  a: playerSk,
  b: playerSk,
  /** Win chance of a before the match. Never 50%, so there is always a favourite. */
  chance_a: chance,
  winner: z.enum(["a", "b"]),
  /** Winner's sets first. */
  score: z.string().nullable(),
});

export const guessSchema = z.strictObject({
  /** Everyone in the matches, by player_sk. */
  players: z.record(playerSk, recentPlayerSchema),
  /** Oldest first. */
  matches: z.array(guessMatchSchema),
});

// ---------- best.json ----------

export const bestRowSchema = z.strictObject({
  player: playerSk,
  /** Matches, sets for deuce, or points for serve and receive. */
  played: count,
  won: count,
  rate: percent,
  /** Matches behind other_rate: against right-handers and so on. */
  other_played: count,
  /** To compare with: against right-handers and so on. In finals, deciding sets and at deuce
      the expected one: the average for players with the same win chances before these matches. */
  other_rate: percent,
  /** A left-hander on the list against left-handers, and so on. */
  own_group: z.literal(true).optional(),
  /** Finals, deciding sets, deuce, and against left-handers and so on: the rating by only those,
      and its ±. Serve and receive: the points-rating plus the change below. */
  rating: z.number().optional(),
  rd: z.number().optional(),
  /** Serve and receive: how far that is from the points-rating, and its ± (app/lib/rating_change.py). */
  change: z.number().optional(),
  change_rd: z.number().optional(),
});

/** One of the best by set-rating or points-rating. */
export const unitRowSchema = z.strictObject({
  player: playerSk,
  rating: z.number(),
  /** Sets or points. */
  played: count.positive(),
  won: count,
});

const unitListSchema = z.strictObject({
  /** Fewest matches for a place on the list. */
  minimum: count,
  /** The best 100, best rating first. */
  men: z.array(unitRowSchema),
  women: z.array(unitRowSchema),
});

export const bestListSchema = z.strictObject({
  /** Fewest matches, sets or points for a place on the list. */
  minimum: count,
  /** Everyone with enough matches, highest win rate first. */
  men: z.array(bestRowSchema),
  women: z.array(bestRowSchema),
});

export const bestSchema = z.strictObject({
  /** The first rated match. */
  from: isoDate,
  /** Everyone listed had a match in this many days. */
  active_days: count,
  /** Everyone on a list, by player_sk. */
  players: z.record(playerSk, recentPlayerSchema),
  lists: z.strictObject({
    left_handers: bestListSchema,
    /** Playing style "Defender". */
    choppers: bestListSchema,
    chinese: bestListSchema,
    finals: bestListSchema,
    deciders: bestListSchema,
    /** Sets that reached 10-10. */
    deuce: bestListSchema,
    /** Points on the own serve, next to those when receiving, and the other way round. */
    serve: bestListSchema,
    receive: bestListSchema,
  }),
  /** The set-rating and the points-rating (app/lib/strongest.py). */
  units: z.strictObject({ sets: unitListSchema, points: unitListSchema }),
});

// ---------- finals.json ----------

/** One singles final. */
export const finalSchema = z.strictObject({
  gender: genderSchema,
  event: z.string(),
  date: isoDate,
  /** player_sk of the two. */
  winner: playerSk,
  loser: playerSk,
  /** The winner's sets first. */
  score: z.string().nullable(),
  /** The winner's chance before the match. */
  chance,
  before: ratingsBefore,
});

export const finalsSchema = z.strictObject({
  /** Day of the first rated match. */
  from: isoDate,
  /** Everyone in a final, by player_sk. */
  players: z.record(playerSk, recentPlayerSchema),
  /** Newest first. */
  finals: z.array(finalSchema),
});

// ---------- years.json ----------

/** One player in one year. */
export const yearPlayerSchema = z.strictObject({ player: playerSk, ...periodRecord });

export const playerTitlesSchema = z.strictObject({
  player: playerSk,
  /** Finals played, won or lost. */
  finals: count,
  /** The won ones, newest first. Never empty. */
  won: z
    .array(
      z.strictObject({
        event: z.string(),
        event_sk: eventSk,
        date: isoDate,
        loser: playerSk,
        /** Winner's sets first. */
        score: z.string().nullable(),
        /** The winner's chance before the match. */
        chance,
        before: ratingsBefore,
      }),
    )
    .min(1),
});

const yearListsSchema = z.strictObject({
  /** Everyone with a title, the most titles first. */
  titles: z.array(playerTitlesSchema),
  /** Everyone with min_matches or more. */
  players: z.array(yearPlayerSchema),
});

export const yearSchema = z.strictObject({
  year: z.string().regex(/^\d{4}$/),
  /** The last rated match of the year so far. */
  to: isoDate,
  matches: count,
  players: count,
  /** Singles finals. */
  finals: count,
  men: yearListsSchema,
  women: yearListsSchema,
});

export const yearsSchema = z.strictObject({
  /** Fewest matches in the year, for every list but the titles. */
  min_matches: count,
  /** Highest ± before the first match of the year, for a rise. */
  max_rd: z.number(),
  /** Everyone on a list, and everyone they beat in a final, by player_sk. */
  players: z.record(playerSk, recentPlayerSchema),
  /** Newest first. */
  years: z.array(yearSchema).min(1),
});

// ---------- series/<name>.json ----------

/** One player in a tournament series, in all its events together. */
export const seriesPlayerSchema = z.strictObject({
  player: playerSk,
  matches: count.positive(),
  wins: count,
  losses: count,
  /** Events with a match of this player. The season of a league is one. */
  events: count.positive(),
});

const seriesListsSchema = z.strictObject({
  /** Everyone with a title, the most titles first. */
  titles: z.array(playerTitlesSchema),
  /** Everyone who played, the most wins first. */
  players: z.array(seriesPlayerSchema),
});

export const seriesSchema = z.strictObject({
  /** As in about.json. */
  name: z.string(),
  /** Fewest matches for the list of win rates. A short series needs fewer. */
  min_matches: count.positive(),
  men: seriesListsSchema,
  women: seriesListsSchema,
  /** Everyone on a list, and everyone they beat in a final, by player_sk. */
  players: z.record(playerSk, recentPlayerSchema),
});

// ---------- events/<event_sk>.json ----------

/** 1 for yes, 0 for no. Short, as a league season has thousands of them. */
const yesOrNo = z.literal([0, 1]);
/** The place of a player in the player list of the same file. The first one is 0. */
const playerPlace = count;

/**
 * One rated match as a short list, because a league season has over 2,000 of them.
 * pages/event/event-matches.ts gives each part its name.
 */
export const eventMatchSchema = z.tuple([
  /** Date. */
  isoDate,
  /** Round, a code as in the histories. */
  z.string().nullable(),
  /** 1: a singles match inside a team match. */
  yesOrNo,
  /** Winner and loser. After a draw the two in no special order. */
  playerPlace,
  playerPlace,
  /** 1: a draw, so nobody won. */
  yesOrNo,
  /** The winner's sets first, e.g. "3-1". */
  z.string().nullable(),
  /** The winner's chance before the match. */
  chance,
  /** Rating change of the winner, then of the loser. */
  z.number(),
  z.number(),
  /** 1: both ratings had a ± of max_rd or less before the match. */
  yesOrNo,
  /** The points of every set, the winner's first. null when not known. */
  setPoints.nullable(),
  /** The ratings of the winner and the loser just before the match. */
  z.int(),
  z.int(),
]);

const eventTitleSchema = z.strictObject({
  winner: playerPlace,
  loser: playerPlace,
  /** null if the final was not played or not finished. It is then not in the matches. */
  score: z.string().nullable(),
});

export const eventSchema = aboutEventSchema.omit({ men: true, women: true }).extend({
  /** It ends after the newest match in the data, so more matches can come. */
  in_progress: z.boolean(),
  /** Highest ± of a rating that counts as sure. */
  max_rd: z.number(),
  /** Everyone in the matches and titles, once. sure: a ± of max_rd or less before their first match here. */
  players: z.array(recentPlayerSchema.extend({ sure: z.boolean() })),
  /** Winners of the singles. null without a final, or with more than one: then nobody is the winner. */
  titles: z.strictObject({ men: eventTitleSchema.nullable(), women: eventTitleSchema.nullable() }),
  /** Every rated match, the first one first. */
  men: z.array(eventMatchSchema),
  women: z.array(eventMatchSchema),
});

// ---------- consistency.json ----------

/** One active player with enough counted matches on the consistency list (app/lib/consistency.py). */
export const consistencyRowSchema = z.strictObject({
  player: playerSk,
  ratio: z.number().nonnegative(),
  raw_ratio: z.number().nonnegative(),
  rmse: z.number().nonnegative(),
  expected_rmse: z.number().nonnegative(),
  matches: count.positive(),
  fav_won: count,
  fav_played: count,
  fav_expected: z.number().nonnegative(),
  dog_won: count,
  dog_played: count,
  dog_expected: z.number().nonnegative(),
});

export const consistencySchema = z.strictObject({
  active_days: count,
  min_matches: count.positive(),
  max_rd: z.number().positive(),
  prior_variance: z.number().nonnegative(),
  players: z.record(playerSk, recentPlayerSchema),
  men: z.array(consistencyRowSchema),
  women: z.array(consistencyRowSchema),
});

// ---------- distributions.json ----------

export const distributionKindSchema = z.enum([
  "match",
  "sets",
  "points",
  "serve",
  "receive",
  "left_handers",
  "choppers",
  "chinese",
  "finals",
  "deciders",
  "deuce",
  "consistency",
]);

/** Sorted values and summary stats of one rating or consistency distribution (app/lib/distributions.py). */
export const distributionSeriesSchema = z.strictObject({
  values: z.array(z.number()),
  n: count,
  mean: z.number(),
  median: z.number(),
  sd: z.number().nonnegative(),
  min: z.number(),
  max: z.number(),
});

const genderDistributionsSchema = z.strictObject({
  match: distributionSeriesSchema,
  sets: distributionSeriesSchema,
  points: distributionSeriesSchema,
  serve: distributionSeriesSchema,
  receive: distributionSeriesSchema,
  left_handers: distributionSeriesSchema,
  choppers: distributionSeriesSchema,
  chinese: distributionSeriesSchema,
  finals: distributionSeriesSchema,
  deciders: distributionSeriesSchema,
  deuce: distributionSeriesSchema,
  consistency: distributionSeriesSchema,
});

export const distributionsSchema = z.strictObject({
  active_days: count,
  men: genderDistributionsSchema,
  women: genderDistributionsSchema,
});
