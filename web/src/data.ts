import { DEFAULT_MIN_MATCHES, isActive } from "./board-view";
import type { AboutData, Gender, GenderBoard, HistoryFile, LeaderboardData, PlayerEntry, RecentData, SurprisesData } from "./types";

let dataVersion: string | null = null;
const historyCache = new Map<string, Promise<HistoryFile>>();
// Histories that have arrived, for code that cannot wait (peekHistory).
const historyReady = new Map<string, HistoryFile>();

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

/** Update the active snapshot version; clears cached histories if the snapshot changed. */
export function setDataVersion(version: string | null): void {
  const next = version && version.trim() !== "" ? version.trim() : null;
  if (next !== dataVersion) {
    dataVersion = next;
    historyCache.clear();
    historyReady.clear();
  }
}

async function fetchJson<T>(url: string, errorMessage: string): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url);
  } catch {
    throw new Error(errorMessage);
  }
  if (!response.ok) {
    throw new Error(errorMessage);
  }
  return (await response.json()) as T;
}

export async function loadLeaderboard(): Promise<LeaderboardData> {
  const data = await fetchJson<LeaderboardData>(
    dataUrl("leaderboard.json"),
    "Could not load the ratings right now. Please try again.",
  );
  setDataVersion(data.snapshot?.exported_at_utc ?? null);
  return data;
}

/** The most surprising head-to-head records (head to head page). */
export function loadSurprises(version: string | null = dataVersion): Promise<SurprisesData> {
  return fetchJson<SurprisesData>(
    versionedDataUrl("surprises.json", version),
    "Could not load notable match-ups right now.",
  );
}

/** Match counts per event (About page). */
export function loadAbout(): Promise<AboutData> {
  return fetchJson<AboutData>(dataUrl("about.json"), "Could not load the league list right now. Please try again.");
}

/** Titles, rises and upsets of the last 30 days. */
export function loadRecent(): Promise<RecentData> {
  return fetchJson<RecentData>(dataUrl("recent.json"), "Could not load the last 30 days right now. Please try again.");
}

function entriesForBoard(board: GenderBoard, gender: Gender): PlayerEntry[] {
  let rank = 0;
  return board.players.map((p): PlayerEntry => {
    const qualified = p.matches >= DEFAULT_MIN_MATCHES && isActive(p, board.latest_match_date);
    return { ...p, gender, defaultRank: qualified ? ++rank : null };
  });
}

/** Men and women in one list, each tagged with their gender and default rank. */
export function allPlayers(data: LeaderboardData): PlayerEntry[] {
  return [...entriesForBoard(data.men, "men"), ...entriesForBoard(data.women, "women")];
}

const historyKey = (playerSk: string, version: string | null): string => `${version ?? ""}:${playerSk}`;

/** A history that is already here (e.g. preloaded on hover), or null. */
export function peekHistory(playerSk: string, version: string | null = dataVersion): HistoryFile | null {
  return historyReady.get(historyKey(playerSk, version)) ?? null;
}

/** One player's rating history. Each file is downloaded once per snapshot version. */
export function loadHistory(
  playerSk: string,
  version: string | null = dataVersion,
): Promise<HistoryFile> {
  const cacheKey = historyKey(playerSk, version);
  let request = historyCache.get(cacheKey);
  if (!request) {
    request = fetchJson<HistoryFile>(
      versionedDataUrl(`history/${encodeURIComponent(playerSk)}.json`, version),
      "Could not load the rating history right now. Please try again.",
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

// Links leave out ".html": GitHub Pages and Vite both find the file without it.

/** Link to a player's details page, or to its search box without a player. */
export function playerUrl(playerSk?: string): string {
  const query = playerSk ? `?${new URLSearchParams({ player: playerSk }).toString()}` : "";
  return `${import.meta.env.BASE_URL}player${query}`;
}

/** Link to the head to head page for one or two players. */
export function h2hUrl(playerSk: string, compareSk?: string): string {
  const params = new URLSearchParams({ player: playerSk });
  if (compareSk) params.set("compare", compareSk);
  return `${import.meta.env.BASE_URL}h2h?${params.toString()}`;
}
