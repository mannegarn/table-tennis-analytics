// Shared by the browser tests. Import test and expect from here, not from Playwright:
// this version also fails a test when the page logs an error or misses a file.

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { test as base, expect, type Page } from "@playwright/test";
import type { AboutData, AboutEvent, LeaderboardData, Player } from "@/data/types";
import { isActive } from "@/stats/players";

export { expect };

const PIXEL = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
  "base64",
);

export const test = base.extend<{ allowErrors: boolean }>({
  /** Set to true with test.use() where the test breaks a download on purpose. */
  allowErrors: [false, { option: true }],
  page: async ({ page, allowErrors }, use) => {
    // Photos and flags come from other sites. A test must not depend on those.
    await page.route(
      (url) => url.hostname !== "localhost",
      (route) =>
        route.fulfill({ body: PIXEL, contentType: "image/png", headers: { "access-control-allow-origin": "*" } }),
    );
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(String(error)));
    page.on("console", (message) => {
      if (message.type() === "error") errors.push(message.text());
    });
    page.on("response", (response) => {
      if (response.status() >= 400) errors.push(`${response.status()} ${response.url()}`);
    });
    await use(page);
    if (!allowErrors) expect(errors).toEqual([]);
  },
});

export const readData = <T>(file: string): T =>
  JSON.parse(readFileSync(resolve(import.meta.dirname, "../public/data", file), "utf8")) as T;

export const events = readData<AboutData>("about.json").events;
/** The newest finished Grand Smash: singles of men and women, so no test names an event. */
export const smash = events.find((e) => e.competition === "Grand Smash" && e.men > 100 && e.women > 100) as AboutEvent;

const oneEvent = {
  query: `?id=${smash.event_sk}`,
  label: "Event",
  heading: smash.name,
  data: `events/${smash.event_sk}.json`,
};

/**
 * The pages, with the file each one cannot do without. nav is the link in the top bar. A page
 * with partOf has no link of its own there: nav is the page it belongs to. A page that shows
 * nothing without an ID in the address has it in query, and a name for its tests in label.
 */
export const PAGES: {
  path: string;
  query?: string;
  label?: string;
  nav: string;
  heading: string;
  data: string;
  partOf?: true;
}[] = [
  { path: "", nav: "Ratings", heading: "Table tennis player ratings", data: "leaderboard.json" },
  { path: "h2h", nav: "Head to head", heading: "Head to head", data: "leaderboard.json" },
  { path: "player", nav: "Players", heading: "Players", data: "leaderboard.json" },
  { path: "countries", nav: "Countries", heading: "Countries by strength", data: "leaderboard.json" },
  { path: "leagues", nav: "Leagues", heading: "Leagues by strength", data: "leagues.json" },
  { path: "best", nav: "Best against", heading: "Best against left-handers", data: "best.json" },
  { path: "recent", nav: "Last 30 days", heading: "Last 30 days", data: "recent.json" },
  { path: "records", nav: "Records", heading: "Records", data: "records.json" },
  { path: "finals", nav: "Records", heading: "Finals", data: "finals.json", partOf: true },
  { path: "guess", nav: "Game", heading: "Guess the winner", data: "guess.json" },
  { path: "about", nav: "About", heading: "About PingPongStats", data: "about.json" },
  { path: "event", nav: "About", partOf: true, ...oneEvent },
];

export const leaderboard = readData<LeaderboardData>("leaderboard.json");

/** The two highest rated active men with many matches, so no test names a player who may drop out. */
export const [first, second] = leaderboard.men.players.filter(
  (p) => p.matches >= 50 && isActive(p, leaderboard.men.latest_match_date),
) as [Player, Player];

/** Type a name in the player search box and take the first suggestion. */
export async function pickPlayer(page: Page, player: Player): Promise<void> {
  await page.getByRole("combobox", { name: "Search for a player" }).fill(player.name);
  await page.getByRole("option", { name: player.name }).first().click();
}
