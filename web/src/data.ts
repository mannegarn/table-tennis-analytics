import type { HistoryFile, LeaderboardData, PlayerEntry, SurprisesData } from "./types";

/** URL of a file in web/public/data/, which `make web-data` writes. */
export function dataUrl(file: string): string {
  return `${import.meta.env.BASE_URL}data/${file}`;
}

export async function loadLeaderboard(): Promise<LeaderboardData> {
  const response = await fetch(dataUrl("leaderboard.json"));
  if (!response.ok) {
    throw new Error(
      `Could not load leaderboard.json (HTTP ${response.status}). Run "make web-data" first.`,
    );
  }
  return (await response.json()) as LeaderboardData;
}

/** The most surprising head-to-head records (head to head page). */
export async function loadSurprises(): Promise<SurprisesData> {
  const response = await fetch(dataUrl("surprises.json"));
  if (!response.ok) {
    throw new Error(
      `Could not load surprises.json (HTTP ${response.status}). Run "make web-data" first.`,
    );
  }
  return (await response.json()) as SurprisesData;
}

/** Men and women in one list, each tagged with their gender. */
export function allPlayers(data: LeaderboardData): PlayerEntry[] {
  return [
    ...data.men.players.map((p): PlayerEntry => ({ ...p, gender: "men" })),
    ...data.women.players.map((p): PlayerEntry => ({ ...p, gender: "women" })),
  ];
}

const historyCache = new Map<string, Promise<HistoryFile>>();

/** One player's rating history. Each file is downloaded once per visit. */
export function loadHistory(playerSk: string): Promise<HistoryFile> {
  let request = historyCache.get(playerSk);
  if (!request) {
    request = fetch(dataUrl(`history/${encodeURIComponent(playerSk)}.json`)).then(
      async (response) => {
        if (!response.ok) {
          throw new Error(`Could not load the rating history (HTTP ${response.status}).`);
        }
        return (await response.json()) as HistoryFile;
      },
    );
    // Forget failed requests so a later try can succeed.
    request.catch(() => historyCache.delete(playerSk));
    historyCache.set(playerSk, request);
  }
  return request;
}

/** Link to the head to head page for one or two players. */
export function h2hUrl(playerSk: string, compareSk?: string): string {
  const params = new URLSearchParams({ player: playerSk });
  if (compareSk) params.set("compare", compareSk);
  return `${import.meta.env.BASE_URL}h2h.html?${params.toString()}`;
}
