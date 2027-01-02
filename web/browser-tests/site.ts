// Shared by the browser tests. Import test and expect from here, not from Playwright:
// this version also fails a test when the page logs an error or misses a file.

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { test as base, expect, type Locator, type Page } from "@playwright/test";
import { readLeaderboardFile } from "@/data/leaderboard-file";
import type { AboutData, AboutEvent, LeaderboardFile, Player, YearsData } from "@/data/types";
import { usualYear } from "@/pages/years/usual-year";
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
export const smash = events.find(
  (e) => e.competition === "WTT Grand Smash" && e.men > 100 && e.women > 100,
) as AboutEvent;

export const leaderboard = readLeaderboardFile(readData<LeaderboardFile>("leaderboard.json"));

/** The two highest rated active men with many matches, so no test names a player who may drop out. */
export const [first, second] = leaderboard.men.players.filter(
  (p) => p.matches >= 50 && isActive(p, leaderboard.men.latest_match_date),
) as [Player, Player];

/** The year that "By year" opens with. */
export const thisYear = usualYear(readData<YearsData>("years.json").years);

const oneEvent = {
  query: `?id=${smash.event_sk}`,
  label: "Event",
  heading: smash.name,
  data: `events/${smash.event_sk}.json`,
};
const onePlayer = {
  query: `?player=${first.player_sk}`,
  label: "Player",
  heading: first.name,
  data: "leaderboard.json",
};

const RATINGS_PAGE = "How the ratings work";
const spread = { heading: "Rating distributions", data: "distributions.json" };

/**
 * The pages, with the file each one cannot do without. nav is the link or drop-down in the top bar, and tab
 * the small tab under it, for a group with more than one page. A page about one thing has
 * neither of its own: it has its ID in query, a name for its tests in label, and nav and tab
 * are those of the page it belongs to.
 */
export const PAGES: {
  path: string;
  query?: string;
  label?: string;
  nav: string;
  tab?: string;
  /** Its name in the menu of About, which is a pane on the left and not a row of small tabs. */
  inPane?: string;
  heading: string;
  data: string;
}[] = [
  { path: "", nav: "Ratings", tab: "Players", heading: "Table tennis player ratings", data: "leaderboard.json" },
  { path: "countries", nav: "Ratings", tab: "Countries", heading: "Countries by strength", data: "leaderboard.json" },
  { path: "leagues", nav: "Ratings", tab: "Leagues", heading: "Leagues by strength", data: "leagues.json" },
  { path: "consistency", nav: "Ratings", tab: "Consistency", heading: "Player consistency", data: "consistency.json" },
  { path: "distributions", nav: "Ratings", tab: "Distributions", ...spread },
  { path: "player", nav: "Ratings", tab: "Players", ...onePlayer },
  { path: "h2h", nav: "Head to head", heading: "Head to head", data: "leaderboard.json" },
  { path: "records", nav: "Stats", tab: "All time", heading: "Records", data: "records.json" },
  { path: "years", nav: "Stats", tab: "By year", heading: `Best of ${thisYear}`, data: "years.json" },
  { path: "recent", nav: "Stats", tab: "Last 30 days", heading: "Last 30 days", data: "recent.json" },
  { path: "best", nav: "Stats", tab: "Best against", heading: "Best against left-handers", data: "best.json" },
  { path: "finals", nav: "Stats", tab: "Winners", heading: "Winners", data: "finals.json" },
  { path: "events", nav: "Stats", tab: "Events", heading: "Events", data: "about.json" },
  { path: "event", nav: "Stats", tab: "Events", ...oneEvent },
  { path: "about", nav: "About", inPane: "Project", heading: "About PingPongStats", data: "about.json" },
  { path: "how-it-works", nav: "About", inPane: RATINGS_PAGE, heading: RATINGS_PAGE, data: "about.json" },
  { path: "coverage", nav: "About", inPane: "Data", heading: "What is covered", data: "about.json" },
];

/** The links in the top bar. */
export const topBar = (page: Page): Locator => page.getByRole("navigation", { name: "Pages", exact: true });
/** A tab of a page with more than one list (src/components/list-tabs.ts). */
export const listTab = (page: Page, name: string): Locator =>
  page.getByRole("group", { name: "Lists on this page" }).getByRole("button", { name, exact: true });
/** The button that turns a list round, in the heading of the list you see (the men's, if both show). */
export const turnButton = (page: Page): Locator => page.locator(".board:not(.is-back) .is-in-head").first();
/** Scroll on until a list has drawn this many lines. */
export async function loadLines(page: Page, lines: Locator, count: number): Promise<void> {
  await expect(async () => {
    await page.evaluate(() => scrollTo(0, document.body.scrollHeight));
    expect(await lines.count()).toBeGreaterThanOrEqual(count);
  }).toPass({ intervals: [50] }); // Each try draws 50 lines, and a list can have 1,400.
}

/** Open a drop-down of the top bar, if its small tabs do not show yet. */
export async function openMenu(page: Page, name: string): Promise<void> {
  const button = topBar(page).getByRole("button", { name, exact: true });
  if ((await button.getAttribute("aria-expanded")) === "false") await button.click();
}
/** The small tabs under the top bar. */
export const smallTabs = (page: Page): Locator => page.locator(".subnav").getByRole("navigation", { name: / pages$/ });
/** The menu of About that you see: in the pane, or on a wide screen beside its pages. */
export const aboutMenu = (page: Page): Locator => page.locator(".about-panel").filter({ visible: true });
/** About in the top bar, where it opens the pane. */
export const menuButton = (page: Page): Locator => topBar(page).getByRole("button", { name: "About" });
/** Open the pane of About, if it is not open. */
export async function openAbout(page: Page): Promise<void> {
  if ((await aboutMenu(page).count()) === 0) await menuButton(page).click();
}

/**
 * Scroll a long table to this far below its top, or to its end. On a phone the page scrolls, and
 * elsewhere the table in its own box (src/components/scroll-table.ts).
 */
export const scrollTable = (box: Locator, to: number | "end"): Promise<void> =>
  box.evaluate((node, place) => {
    const inBox = getComputedStyle(node).overflowY === "auto";
    const top = place === "end" ? node.scrollHeight : place;
    if (inBox) node.scrollTop = top;
    else window.scrollTo({ top: node.getBoundingClientRect().top + window.scrollY + top, behavior: "instant" });
  }, to);

/** How far the page and the table are scrolled. */
export const tablePlace = (box: Locator): Promise<number[]> =>
  box.evaluate((node) => [Math.round(window.scrollY), Math.round(node.scrollTop)]);

/** Type a name in the player search box and take the first suggestion. */
export async function pickPlayer(page: Page, player: Player): Promise<void> {
  await page.getByRole("combobox", { name: "Search for a player" }).fill(player.name);
  await page.getByRole("option", { name: player.name }).first().click();
}
