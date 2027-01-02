import { afterEach, describe, expect, it, vi } from "vitest";
import {
  loadConsistency,
  loadDistributions,
  loadEvent,
  loadHistory,
  loadLeaderboard,
  loadMonth,
  loadSurprises,
  peekHistory,
  setDataVersion,
  versionedDataUrl,
} from "./load";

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
            months: [],
            men: { latest_match_date: null, players: { player_sk: [] } },
            women: { latest_match_date: null, players: { player_sk: [] } },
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

  it("downloads a preloaded history once and has it ready for the click", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation(() => Promise.resolve(jsonResponse({ player_sk: "preloaded", points: [] })));

    expect(peekHistory("preloaded")).toBeNull();
    const preload = loadHistory("preloaded"); // Hover.
    expect(peekHistory("preloaded")).toBeNull(); // Still on its way.
    await preload;
    expect(peekHistory("preloaded")).toEqual({ player_sk: "preloaded", points: [] });
    await loadHistory("preloaded"); // Click.
    expect(fetchMock).toHaveBeenCalledTimes(1);

    setDataVersion("2026-12-08 08:00 UTC"); // A new snapshot: old copies are dropped.
    expect(peekHistory("preloaded")).toBeNull();
  });

  it("tries again after a failed preload", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(new Response("Down", { status: 503 }))
      .mockResolvedValueOnce(jsonResponse({ player_sk: "retried", points: [] }));

    await expect(loadHistory("retried")).rejects.toThrow("Could not load the matches");
    await expect(loadHistory("retried")).resolves.toEqual({ player_sk: "retried", points: [] });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("says there is no such event, and does not call that a failed download", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(new Response("Not found", { status: 404 }))
      .mockResolvedValueOnce(new Response("<!doctype html>", { headers: { "content-type": "text/html" } }))
      .mockResolvedValueOnce(new Response("Down", { status: 503 }))
      .mockResolvedValueOnce(jsonResponse({ event_sk: "12" }));

    expect(await loadEvent("")).toBeNull();
    expect(await loadEvent("../leaderboard")).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
    expect(await loadEvent("12")).toBeNull();
    expect(await loadEvent("12")).toBeNull();
    await expect(loadEvent("12")).rejects.toThrow("Could not load this event right now");
    expect(await loadEvent("12")).toEqual({ event_sk: "12" });
    expect(fetchMock.mock.calls.at(-1)?.[0]).toBe("/data/events/12.json");
  });

  it("says it in plain words when only half of a file came in, and tries again", async () => {
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(new Response('{"player_sk": "half", "poi'))
      .mockResolvedValueOnce(jsonResponse({ player_sk: "half", points: [] }));

    await expect(loadHistory("half")).rejects.toThrow(/^Could not load/);
    await expect(loadHistory("half")).resolves.toEqual({ player_sk: "half", points: [] });
  });

  it("downloads a past month once, and again after a failed try or a new snapshot", async () => {
    const may = { month: "2024-05" };
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(new Response("Down", { status: 503 }))
      .mockImplementation(() => Promise.resolve(jsonResponse(may)));

    await expect(loadMonth("2024-05")).rejects.toThrow("Could not load the ratings of May 2024 right now.");
    await expect(loadMonth("2024-05")).resolves.toEqual(may);
    await loadMonth("2024-05");
    expect(fetchMock).toHaveBeenCalledTimes(2);

    setDataVersion("2026-12-08 08:00 UTC");
    await loadMonth("2024-05");
    expect(String(fetchMock.mock.calls.at(-1)?.[0])).toBe("/data/months/2024-05.json?v=2026-12-08%2008%3A00%20UTC");
  });

  it("shows plain visitor-facing errors without developer CLI instructions", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("Not found", { status: 404 }));

    await expect(loadLeaderboard()).rejects.toThrow("Could not load the ratings right now");
    await expect(loadLeaderboard()).rejects.not.toThrow("make web-data");
    await expect(loadSurprises()).rejects.not.toThrow("make web-data");
    await expect(loadHistory("123")).rejects.toThrow("Could not load the matches right now");
    await expect(loadConsistency()).rejects.toThrow("Could not load consistency right now. Please try again.");
    await expect(loadDistributions()).rejects.toThrow("Could not load the distributions right now. Please try again.");
  });

  it("loads consistency.json and distributions.json from /data/", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(jsonResponse({ active_days: 365, men: [], women: [] }))
      .mockResolvedValueOnce(jsonResponse({ active_days: 365, men: {}, women: {} }));

    await loadConsistency();
    await loadDistributions();

    expect(fetchMock.mock.calls.map(([arg]) => String(arg))).toEqual([
      "/data/consistency.json",
      "/data/distributions.json",
    ]);
  });
});
