import { DEFAULT_MIN_MATCHES, isActive } from "./board-view";
import type { Gender, GenderBoard, HistoryFile, LeaderboardData, PlayerEntry, SurprisesData } from "./types";

let dataVersion: string | null = null;
const historyCache = new Map<string, Promise<HistoryFile>>();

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

/** One player's rating history. Each file is downloaded once per snapshot version. */
export function loadHistory(
  playerSk: string,
  version: string | null = dataVersion,
): Promise<HistoryFile> {
  const cacheKey = `${version ?? ""}:${playerSk}`;
  let request = historyCache.get(cacheKey);
  if (!request) {
    request = fetchJson<HistoryFile>(
      versionedDataUrl(`history/${encodeURIComponent(playerSk)}.json`, version),
      "Could not load the rating history right now. Please try again.",
    );
    // Forget failed requests so a later try can succeed.
    request.catch(() => historyCache.delete(cacheKey));
    historyCache.set(cacheKey, request);
  }
  return request;
}

/** Link to the head to head page for one or two players. */
export function h2hUrl(playerSk: string, compareSk?: string): string {
  const params = new URLSearchParams({ player: playerSk });
  if (compareSk) params.set("compare", compareSk);
  return `${import.meta.env.BASE_URL}h2h.html?${params.toString()}`;
}
