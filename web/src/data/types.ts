// The types of the JSON files. Every field, with its meaning, is in schema.ts.

import type { z } from "zod";
import type * as schema from "./schema";

export type Gender = z.infer<typeof schema.genderSchema>;

export type Player = z.infer<typeof schema.playerSchema>;
export type GenderBoard = z.infer<typeof schema.genderBoardSchema>;
export type LeaderboardData = z.infer<typeof schema.leaderboardSchema>;
/** The same as it is in the file: one list per field of a player. leaderboard-file.ts turns it into LeaderboardData. */
export type LeaderboardFile = Omit<LeaderboardData, Gender> & Record<Gender, BoardFile>;
type BoardFile = Omit<GenderBoard, "players"> & { players: { [Field in keyof Player]: Player[Field][] } };

export type MonthBoard = z.infer<typeof schema.monthBoardSchema>;
export type MonthData = z.infer<typeof schema.monthSchema>;

/** A listed player plus which list they are on. Made in the browser (stats/players.ts), not in the JSON. */
export interface PlayerEntry extends Player {
  gender: Gender;
  /** Rank on the default leaderboard (active, 5+ matches), or null if unranked. */
  defaultRank?: number | null;
}

/** Every listed player by player_sk. */
export type Players = ReadonlyMap<string, PlayerEntry>;

export type HistoryPoint = z.infer<typeof schema.historyPointSchema>;
export type HistoryFile = z.infer<typeof schema.historySchema>;
export type Standing = z.infer<typeof schema.standingSchema>;
export type ClutchCount = z.infer<typeof schema.clutchCountSchema>;
export type ServePoints = z.infer<typeof schema.servePointsSchema>;
export type PlayerConsistency = z.infer<typeof schema.playerConsistencySchema>;

export type SurpriseRow = z.infer<typeof schema.surpriseRowSchema>;
export type SurprisesData = z.infer<typeof schema.surprisesSchema>;

export type AboutEvent = z.infer<typeof schema.aboutEventSchema>;
export type Accuracy = z.infer<typeof schema.accuracySchema>;
export type AboutData = z.infer<typeof schema.aboutSchema>;

export type LeagueStrength = z.infer<typeof schema.leagueStrengthSchema>;
export type LeaguesData = z.infer<typeof schema.leaguesSchema>;

export type RecentRecord = z.infer<typeof schema.recentRecordSchema>;
export type RecentPlayer = RecentRecord["player"];
export type RecentUpset = z.infer<typeof schema.recentUpsetSchema>;
export type RecentTitle = z.infer<typeof schema.recentTitleSchema>;
export type RecentData = z.infer<typeof schema.recentSchema>;

export type NumberOne = z.infer<typeof schema.numberOneSchema>;
export type RecordTitle = z.infer<typeof schema.recordTitleSchema>;
export type RecordStreak = z.infer<typeof schema.recordStreakSchema>;
export type RecordsData = z.infer<typeof schema.recordsSchema>;

export type GuessMatch = z.infer<typeof schema.guessMatchSchema>;
export type GuessData = z.infer<typeof schema.guessSchema>;

export type BestRow = z.infer<typeof schema.bestRowSchema>;
export type BestData = z.infer<typeof schema.bestSchema>;

export type Final = z.infer<typeof schema.finalSchema>;
export type FinalsData = z.infer<typeof schema.finalsSchema>;

/** Matches, wins and losses of a player in one year. */
export type YearPlayer = z.infer<typeof schema.yearPlayerSchema>;
export type PlayerTitles = z.infer<typeof schema.playerTitlesSchema>;
export type YearData = z.infer<typeof schema.yearSchema>;
export type YearsData = z.infer<typeof schema.yearsSchema>;
export type SeriesData = z.infer<typeof schema.seriesSchema>;
export type SeriesPlayer = z.infer<typeof schema.seriesPlayerSchema>;

/** One event with its matches. AboutEvent is one line of the list of all events. */
export type EventData = z.infer<typeof schema.eventSchema>;

export type ConsistencyRow = z.infer<typeof schema.consistencyRowSchema>;
export type ConsistencyData = z.infer<typeof schema.consistencySchema>;

export type DistributionKind = z.infer<typeof schema.distributionKindSchema>;
export type DistributionSeries = z.infer<typeof schema.distributionSeriesSchema>;
export type DistributionsData = z.infer<typeof schema.distributionsSchema>;
