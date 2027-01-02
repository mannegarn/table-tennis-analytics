import type { Locator, Page } from "@playwright/test";
import type { HistoryFile } from "@/data/types";
import { expect, first, leaderboard, readData, scrollTable, tablePlace, test } from "./site";

const address = `player?player=${first.player_sk}`;
const tab = (page: Page, name: string): Locator => page.getByRole("tab", { name, exact: true });
const chosen = (page: Page): Locator => page.getByRole("tab", { selected: true });
const heading = (page: Page, name: string | RegExp): Locator => page.getByRole("heading", { level: 2, name });
const scrollTop = (page: Page): Promise<number> => page.evaluate(() => Math.round(window.scrollY));
/** As a wheel or a finger does it, without a tap. */
const scrollTo = (page: Page, y: number): Promise<void> => page.evaluate((top) => window.scrollTo(0, top), y);

async function openPlayer(page: Page, query = ""): Promise<void> {
  await page.goto(`${address}${query}`);
  await expect(page.locator(".page-tabs-body h2").first()).toBeVisible();
}

test("each tab shows its own panels and has its own address, and Back leaves the player", async ({ page }) => {
  await page.goto("about");
  await openPlayer(page);
  await expect(page.getByRole("tab")).toHaveText(["Overview", "Matches", "Opponents", "Stats"]);
  await expect(page.locator(".chart canvas")).toBeVisible();
  await expect(heading(page, "Singles win rate")).toBeVisible();
  await expect(heading(page, "Last 5 matches")).toBeVisible();
  await expect(heading(page, "Ratings and ranks")).toBeVisible();
  await expect(page.getByRole("tabpanel").locator(".pl-table tbody tr")).toHaveCount(5);

  await tab(page, "Matches").click();
  await expect(heading(page, `All ${first.matches} rated matches`)).toBeVisible();
  await expect(page.locator(".chart")).toBeHidden();
  await expect(page).toHaveURL(/&tab=matches$/);

  await tab(page, "Opponents").click();
  await expect(heading(page, "Stand-out match-ups")).toBeVisible();
  await expect(heading(page, "Opponents")).toBeVisible();
  await expect(page).toHaveURL(/&tab=opponents$/);

  await tab(page, "Stats").click();
  await expect(heading(page, "Clutch")).toBeVisible();
  await expect(page).toHaveURL(/&tab=stats$/);
  await page.reload();
  await expect(heading(page, "Clutch")).toBeVisible();

  await tab(page, "Overview").click();
  await expect(page).toHaveURL(new RegExp(`player=${first.player_sk}$`));
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("About PingPongStats");
});

test("a tab is drawn when it is first opened", async ({ page }) => {
  await openPlayer(page, "&tab=stats");
  await expect(page.locator(".pl-table, .matchup, .chart")).toHaveCount(0);
  await tab(page, "Overview").click();
  await expect(page.locator(".chart canvas")).toBeVisible();
});

test("the arrows, Home and End change the tab", async ({ page }) => {
  await openPlayer(page);
  await tab(page, "Overview").focus();
  for (const [key, name] of [
    ["ArrowRight", "Matches"],
    ["End", "Stats"],
    ["ArrowRight", "Overview"],
    ["ArrowLeft", "Stats"],
    ["Home", "Overview"],
  ] as const) {
    await page.keyboard.press(key);
    await expect(chosen(page)).toHaveText(name);
    await expect(tab(page, name)).toBeFocused();
  }
  // The Tab key goes on into the panels, not to the other three.
  await page.keyboard.press("Tab");
  await expect(page.getByRole("tablist").locator(":focus")).toHaveCount(0);
});

test("a change of tab leaves the page where it is, and from further down it starts at the top", async ({ page }) => {
  await openPlayer(page);
  await expect(page.locator(".chart canvas")).toBeVisible();
  const row = page.getByRole("tablist");
  const box = await row.boundingBox();
  if (!box) throw new Error("There are no tabs.");
  // The tabs are a little under the top bar, and not stuck to it yet.
  const near = Math.round(box.y) - 150;
  await scrollTo(page, near);
  for (const name of ["Stats", "Opponents", "Matches", "Overview"]) {
    await tab(page, name).click();
    await expect(chosen(page)).toHaveText(name);
    expect(await scrollTop(page), name).toBe(near);
  }

  await scrollTo(page, near + 900);
  await expect(row).toBeInViewport(); // It stays under the top bar.
  const stuck = await row.boundingBox();
  await tab(page, "Opponents").click();
  await expect(heading(page, "Stand-out match-ups")).toBeInViewport();
  expect((await row.boundingBox())?.y).toBeCloseTo(stuck?.y ?? 0, 0);
  const title = await heading(page, "Stand-out match-ups").boundingBox();
  expect(title?.y).toBeGreaterThan((stuck?.y ?? 0) + (stuck?.height ?? 0));
});

test("on a low screen the tabs scroll away", async ({ page }) => {
  await page.setViewportSize({ width: 800, height: 380 });
  await openPlayer(page, "&tab=opponents");
  await scrollTo(page, 900);
  await expect(page.getByRole("tablist")).not.toBeInViewport();
});

test("Back from the two players returns to the same tab, choice and place", async ({ page }) => {
  const year = readData<HistoryFile>(`history/${first.player_sk}.json`).points.at(-1)?.date?.slice(0, 4);
  await openPlayer(page, `&tab=matches&year=${year}`);
  const box = page.locator(".scroll-box");
  await scrollTo(page, 200);
  await scrollTable(box, 700);
  const before = await tablePlace(box);
  await box
    .locator(".m-sets a")
    .nth(12)
    .evaluate((link: HTMLElement) => link.click());
  await expect(page.locator(".card")).toHaveCount(2);
  await page.goBack();
  await expect(chosen(page)).toHaveText("Matches");
  await expect(heading(page, new RegExp(`of ${first.matches} rated matches`))).toBeVisible();
  await expect.poll(() => tablePlace(box)).toEqual(before);
});

test("Back from an event returns to the last matches", async ({ page }) => {
  await openPlayer(page);
  const event = page.locator(".pl-table .m-event a").first();
  await event.scrollIntoViewIfNeeded();
  const before = await scrollTop(page);
  await event.click();
  await expect(page).toHaveURL(/event\?id=/);
  await expect(page.locator(".list-tabs .board").first()).toBeVisible();
  await page.goBack();
  await expect(chosen(page)).toHaveText("Overview");
  await expect.poll(() => scrollTop(page)).toBeCloseTo(before, -1);
});

test("the link under the last matches opens all of them, and Back returns to it", async ({ page }) => {
  await openPlayer(page);
  await expect(page.locator(".chart canvas")).toBeVisible();
  const link = page.getByRole("link", { name: `All ${first.matches} matches` });
  await link.scrollIntoViewIfNeeded();
  const before = await scrollTop(page);
  await link.click();
  await expect(chosen(page)).toHaveText("Matches");
  await expect(heading(page, `All ${first.matches} rated matches`)).toBeInViewport();
  await page.goBack();
  await expect(chosen(page)).toHaveText("Overview");
  await expect.poll(() => scrollTop(page)).toBe(before);
  await page.goForward();
  await expect(chosen(page)).toHaveText("Matches");
  // Also when the page was loaded again in between, as after a look at another page.
  await page.reload();
  await expect(heading(page, `All ${first.matches} rated matches`)).toBeVisible();
  await page.goBack();
  await expect(chosen(page)).toHaveText("Overview");
  await expect(page.locator(".chart canvas")).toBeVisible();
  await expect.poll(() => scrollTop(page)).toBe(before);
});

test("matches are added while you scroll, and Ctrl+F finds them all", async ({ page }) => {
  await openPlayer(page, "&tab=matches");
  const rows = page.locator(".scroll-box tbody tr");
  await expect(rows).toHaveCount(40);
  await scrollTable(page.locator(".scroll-box"), "end");
  await expect.poll(() => rows.count()).toBeGreaterThan(40);
  await page.keyboard.press("Control+f");
  await expect(rows).toHaveCount(first.matches);
});

/** Somebody with this many matches. */
const withMatches = (count: number): string => {
  const found = [...leaderboard.men.players, ...leaderboard.women.players].find(({ matches }) => matches === count);
  if (!found) throw new Error(`Nobody with ${count} matches`);
  return `player?player=${found.player_sk}`;
};

for (const count of [1, 7]) {
  test(`with ${count} of them there are no tabs, and every match is on the page`, async ({ page }) => {
    await page.goto(withMatches(count));
    await expect(page.locator(".pl-table tbody tr")).toHaveCount(count);
    await expect(page.getByRole("tab")).toHaveCount(0);
    await expect(page.locator(".status")).toHaveText(count === 7 ? [""] : []);
    for (const panel of await page.locator(".info-panel").all()) await expect(panel).not.toHaveText(/^[^.]{0,30}$/);
  });
}

test("a tab without anything in it is not there, and its address opens Overview", async ({ page }) => {
  const history = readData<HistoryFile>(`history/${first.player_sk}.json`);
  delete history.clutch;
  delete history.serves;
  delete history.consistency;
  history.points = history.points.map(({ table: _, ...point }) => ({ ...point, team: false }));
  await page.route(`**/data/history/${first.player_sk}.json*`, (route) => route.fulfill({ json: history }));
  await openPlayer(page, "&tab=stats");
  await expect(page.getByRole("tab")).toHaveText(["Overview", "Matches", "Opponents"]);
  await expect(chosen(page)).toHaveText("Overview");
  await expect(page).toHaveURL(new RegExp(`player=${first.player_sk}$`));
});

test.describe("when the code of the chart is gone", () => {
  test.use({ allowErrors: true });

  for (const [name, path] of [
    ["the player page", address],
    ["Head to head", `h2h?player=${first.player_sk}`],
  ] as const) {
    test(`${name} says so, and offers to reload`, async ({ page }) => {
      await page.route("**/assets/chart-*.js", (route) => route.fulfill({ status: 404 }));
      await page.goto(path);
      const status = page.locator(".chart-panel .status");
      await expect(status).toContainText("Could not load the chart. Reload the page.");
      await page.unroute("**/assets/chart-*.js");
      await status.getByRole("button", { name: "Reload" }).click();
      await expect(page.locator(".chart canvas")).toBeVisible();
    });
  }

  test("the pop-up says so too", async ({ page }) => {
    await page.route("**/assets/chart-*.js", (route) => route.fulfill({ status: 404 }));
    await page.goto("?show=men");
    await page.locator(".board-men .rows .rating").first().click();
    const popup = page.getByRole("dialog");
    await expect(popup).toContainText("Could not load the chart. Reload the page.");
    await expect(popup.getByRole("button", { name: "Reload" })).toBeVisible();
  });
});
