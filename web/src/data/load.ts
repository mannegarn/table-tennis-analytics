// The one place that downloads data. A page never calls fetch() itself, so a
// move to an API or another server only changes this file (and the preload
// lines in the HTML pages). Shapes: types.ts.

import { formatLongMonth } from "@/lib/format";
import { readLeaderboardFile } from "./leaderboard-file";
import type {
  AboutData,
  BestData,
  ConsistencyData,
  DistributionsData,
  EventData,
  FinalsData,
  GuessData,
  HistoryFile,
  LeaderboardData,
  LeaderboardFile,
  LeaguesData,
  MonthData,
  RecentData,
  RecordsData,
  SeriesData,
  SurprisesData,
  YearsData,
} from "./types";

let dataVersion: string | null = null;
const historyCache = new Map<string, Promise<HistoryFile>>();
// Histories that have arrived, for code that cannot wait (peekHistory).
const historyReady = new Map<string, HistoryFile>();
const monthCache = new Map<string, Promise<MonthData>>();

/** URL of a file in web/public/data/, which `make web-data` writes. */
export function dataUrl(file: string): string {
  return `${import.meta.env.BASE_URL}data/${file}`;
}

/** URL with ?v=<exported_at_utc> so deploys never mix files from two snapshots. */
export function versionedDataUrl(file: string, version: string | null = dataVersion): string {
  const base = dataUrl(file);
  if (!version) return base;
  return `${base}?v=${encodeURIComponent(version)}`;
}

/** Update the active snapshot version; clears cached histories and months if the snapshot changed. */
export function setDataVersion(version: string | null): void {
  const next = version && version.trim() !== "" ? version.trim() : null;
  if (next !== dataVersion) {
    dataVersion = next;
    historyCache.clear();
    historyReady.clear();
    monthCache.clear();
  }
}

/** ifMissing is the answer when the server has no such file. Without it, that is an error too. */
async function fetchJson<T>(url: string, errorMessage: string, ifMissing?: T): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url);
  } catch {
    throw new Error(errorMessage);
  }
  if (ifMissing !== undefined) {
    // GitHub Pages says 404 for a file it does not have. The servers of Vite send the start page.
    const isPage = response.headers.get("content-type")?.startsWith("text/html");
    if (response.status === 404 || isPage) return ifMissing;
  }
  if (!response.ok) {
    throw new Error(errorMessage);
  }
  try {
    return (await response.json()) as T;
  } catch {
    // The connection broke off half way, or something else came back, such as the login page of a hotel.
    // The browser's own error is about JSON, and a visitor would read it.
    throw new Error(errorMessage);
  }
}

export async function loadLeaderboard(): Promise<LeaderboardData> {
  const file = await fetchJson<LeaderboardFile>(
    dataUrl("leaderboard.json"),
    "Could not load the ratings right now. Please try again.",
  );
  setDataVersion(file.snapshot?.exported_at_utc ?? null);
  return readLeaderboardFile(file);
}

/** The ratings at the end of a past month, e.g. "2024-05". Each month is downloaded once per snapshot version. */
export function loadMonth(month: string): Promise<MonthData> {
  let request = monthCache.get(month);
  if (!request) {
    request = fetchJson<MonthData>(
      versionedDataUrl(`months/${encodeURIComponent(month)}.json`),
      `Could not load the ratings of ${formatLongMonth(month)} right now.`,
    );
    // Forget a failed download, so a later try can succeed.
    request.catch(() => monthCache.delete(month));
    monthCache.set(month, request);
  }
  return request;
}

/** The most surprising head-to-head records (head to head page). */
export function loadSurprises(version: string | null = dataVersion): Promise<SurprisesData> {
  return fetchJson<SurprisesData>(
    versionedDataUrl("surprises.json", version),
    "Could not load the match-ups right now.",
  );
}

/** Every event and league season, with its number of matches. */
export function loadAbout(): Promise<AboutData> {
  return fetchJson<AboutData>(dataUrl("about.json"), "Could not load this page right now. Please try again.");
}

/** How strong each competition is (Leagues page). */
export function loadLeagues(): Promise<LeaguesData> {
  return fetchJson<LeaguesData>(dataUrl("leagues.json"), "Could not load the leagues right now. Please try again.");
}

/** Titles, rises and upsets of the last 30 days. */
export function loadRecent(): Promise<RecentData> {
  return fetchJson<RecentData>(dataUrl("recent.json"), "Could not load the last 30 days right now. Please try again.");
}

/** Number ones, unlikely titles, upsets and streaks of all years. */
export function loadRecords(): Promise<RecordsData> {
  return fetchJson<RecordsData>(dataUrl("records.json"), "Could not load the records right now. Please try again.");
}

/** Real matches for the game "Guess the winner". */
export function loadGuess(): Promise<GuessData> {
  return fetchJson<GuessData>(dataUrl("guess.json"), "Could not load the game right now. Please try again.");
}

/** The best win rates against left-handers, in finals and so on. */
export function loadBest(): Promise<BestData> {
  return fetchJson<BestData>(dataUrl("best.json"), "Could not load the lists right now. Please try again.");
}

/** Every singles final. */
export function loadFinals(): Promise<FinalsData> {
  return fetchJson<FinalsData>(dataUrl("finals.json"), "Could not load the finals right now. Please try again.");
}

/** The best of each year. */
export function loadYears(): Promise<YearsData> {
  return fetchJson<YearsData>(dataUrl("years.json"), "Could not load the years right now. Please try again.");
}

/** How closely active players' results follow the win chances before their matches. */
export function loadConsistency(): Promise<ConsistencyData> {
  return fetchJson<ConsistencyData>(
    dataUrl("consistency.json"),
    "Could not load consistency right now. Please try again.",
  );
}

/** Distributions of ratings and consistency for men and women. */
export function loadDistributions(): Promise<DistributionsData> {
  return fetchJson<DistributionsData>(
    dataUrl("distributions.json"),
    "Could not load the distributions right now. Please try again.",
  );
}

/** The best players of one tournament series. file: its name in about.json. */
export function loadSeries(file: string): Promise<SeriesData> {
  return fetchJson<SeriesData>(
    dataUrl(`series/${file}.json`),
    "Could not load the best players right now. Please try again.",
  );
}

/** One event with its matches, or null if there is no event with this ID. */
export async function loadEvent(eventSk: string): Promise<EventData | null> {
  if (!/^\d+$/.test(eventSk)) return null;
  return fetchJson<EventData | null>(
    dataUrl(`events/${eventSk}.json`),
    "Could not load this event right now. Please try again.",
    null,
  );
}

const historyKey = (playerSk: string, version: string | null): string => `${version ?? ""}:${playerSk}`;

/** A history that is already here (e.g. preloaded on hover), or null. */
export function peekHistory(playerSk: string, version: string | null = dataVersion): HistoryFile | null {
  return historyReady.get(historyKey(playerSk, version)) ?? null;
}

/** One player's rating history. Each file is downloaded once per snapshot version. */
export function loadHistory(playerSk: string, version: string | null = dataVersion): Promise<HistoryFile> {
  const cacheKey = historyKey(playerSk, version);
  let request = historyCache.get(cacheKey);
  if (!request) {
    request = fetchJson<HistoryFile>(
      versionedDataUrl(`history/${encodeURIComponent(playerSk)}.json`, version),
      "Could not load the matches right now. Please try again.",
    );
    request.then(
      (history) => {
        // Skip answers that arrive after the snapshot changed.
        if (historyCache.get(cacheKey) === request) historyReady.set(cacheKey, history);
      },
      // Forget failed requests so a later try can succeed.
      () => historyCache.delete(cacheKey),
    );
    historyCache.set(cacheKey, request);
  }
  return request;
}
