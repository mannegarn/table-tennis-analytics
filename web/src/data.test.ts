import { afterEach, describe, expect, it, vi } from "vitest";
import { loadHistory, loadLeaderboard, loadSurprises, setDataVersion, versionedDataUrl } from "./data";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

describe("data loaders and cache-busting", () => {
  afterEach(() => {
    setDataVersion(null);
    vi.restoreAllMocks();
  });

  it("appends ?v=<exported_at_utc> when a snapshot version is set", () => {
    expect(versionedDataUrl("surprises.json", null)).toBe("/data/surprises.json");
    expect(versionedDataUrl("surprises.json", "2026-12-07 18:45 UTC")).toBe(
      "/data/surprises.json?v=2026-12-07%2018%3A45%20UTC",
    );
  });

  it("captures exported_at_utc from leaderboard.json and versions downstream fetches", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url.includes("leaderboard.json")) {
        return Promise.resolve(
          jsonResponse({
            snapshot: { exported_at_utc: "2026-12-07 19:00 UTC" },
            min_matches: 5,
            trend_days: 90,
            men: { latest_match_date: null, players: [] },
            women: { latest_match_date: null, players: [] },
          }),
        );
      }
      if (url.includes("surprises.json")) {
        return Promise.resolve(jsonResponse({ min_meetings: 5, men: [], women: [] }));
      }
      return Promise.resolve(jsonResponse({ player_sk: "123", points: [] }));
    });

    await loadLeaderboard();
    await loadSurprises();
    await loadHistory("123");

    const urls = fetchMock.mock.calls.map(([arg]) => String(arg));
    expect(urls[0]).toBe("/data/leaderboard.json");
    expect(urls[1]).toBe("/data/surprises.json?v=2026-12-07%2019%3A00%20UTC");
    expect(urls[2]).toBe("/data/history/123.json?v=2026-12-07%2019%3A00%20UTC");
  });

  it("shows plain visitor-facing errors without developer CLI instructions", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("Not found", { status: 404 }));

    await expect(loadLeaderboard()).rejects.toThrow("Could not load the ratings right now");
    await expect(loadLeaderboard()).rejects.not.toThrow("make web-data");
    await expect(loadSurprises()).rejects.not.toThrow("make web-data");
    await expect(loadHistory("123")).rejects.toThrow("Could not load the rating history right now");
  });
});
