import type { RecentData } from "@/data/types";
import { expect, first, test } from "./site";

test("About: a search is kept in the address and after a reload", async ({ page }) => {
  await page.goto("about");
  await page.getByRole("searchbox").fill("Bundesliga 2024");
  await expect(page).toHaveURL(/q=Bundesliga\+2024/);
  const summary = page.locator(".event-summary");
  await expect(summary).toContainText("found, with");
  const before = await summary.textContent();
  await page.reload();
  await expect(summary).toHaveText(before ?? "");
});

test("About: Details opens the competitions of a league", async ({ page }) => {
  await page.goto("about");
  await page.getByRole("button", { name: "Show the competitions in WTT + ITTF" }).click();
  await expect(page.locator(".league-group.is-open .competition-row").first()).toBeVisible();
});

test("About: the event list loads more rows as you scroll and resets on search", async ({ page }) => {
  await page.goto("about");
  const box = page.locator(".event-table .scroll-box");
  const rows = box.locator("tbody tr");
  await expect(rows).toHaveCount(40);
  await expect(box.locator(".scroll-sentinel")).toHaveCount(1);
  await box.evaluate((el) => {
    el.scrollTop = el.scrollHeight;
  });
  await expect.poll(() => rows.count()).toBeGreaterThan(40);
  await page.getByRole("searchbox").fill("KTTP");
  await expect(rows).toHaveCount(7);
  await expect(box.locator(".scroll-sentinel")).toHaveCount(0);
});

test("Records: a title opens to show each win, and a win opens the two players", async ({ page }) => {
  await page.goto("records");
  const title = page.locator("#titles details").first();
  await expect(title.locator("ol")).toBeHidden();
  await title.locator("summary").click();
  await expect(title.locator("ol")).toContainText("Final");
  await title.locator("ol a").first().click();
  await expect(page.locator(".card")).toHaveCount(2);
});

test("Records: the number one of now is the one on the Ratings page", async ({ page }) => {
  await page.goto("records");
  await expect(page.locator("#number-one a").filter({ hasText: first.name })).toContainText(/since/i);
});

test("Records: a winning streak is the same on the page of the player", async ({ page }) => {
  await page.goto("records");
  const streak = page.locator("#streaks details").first();
  const wins = Number.parseInt((await streak.locator("strong").textContent()) ?? "", 10);
  await streak.locator("summary").click();
  await expect(streak.locator("li:not(.is-end)")).toHaveCount(wins);
  await streak.locator(".details-link").click();
  await expect(page.locator(".streak-line b")).toHaveText(`${wins} matches`);
});

test("Records: a streak opens below its line, and a match opens the two players", async ({ page }) => {
  await page.goto("records");
  const streak = page.locator("#streaks details").first();
  const summary = streak.locator("summary");
  await expect(streak.locator(".scroll-box")).toBeHidden();
  await summary.scrollIntoViewIfNeeded();
  const before = await summary.boundingBox();
  await summary.click();
  await expect(streak.locator(".scroll-box")).toBeVisible();
  expect(await summary.boundingBox()).toEqual(before);
  await streak.locator("li a").last().click();
  await expect(page.locator(".card")).toHaveCount(2);
});

test("Last 30 days: the titles stay in line, also with gaps and long names", async ({ page }) => {
  await page.route("**/data/recent.json", async (route) => {
    const response = await route.fetch();
    const data: RecentData = await response.json();
    const title = data.titles.find((t) => t.men && t.women);
    if (!title?.men) throw new Error("No event with both titles in recent.json");
    const { winner } = title.men;
    data.titles = [
      title,
      { ...title, iso: null, event: "A very long name of an event that needs more than one line on every screen" },
      { ...title, men: null },
      { ...title, women: null },
      { ...title, men: { ...title.men, winner: { ...winner, photo_url: null, flag_url: null } } },
      { ...title, men: { ...title.men, winner: { ...winner, name: "Alexandre-Konstantinos VAN DER PAPADOPOULOS" } } },
    ];
    await route.fulfill({ json: data });
  });
  await page.goto("recent");
  await expect(page.locator(".title-list li")).toHaveCount(6);
  /** The different left edges of all parts that match, in whole pixels. */
  const edges = (selector: string): Promise<number[]> =>
    page
      .locator(`.title-list ${selector}`)
      .evaluateAll((parts) => [...new Set(parts.map((part) => Math.round(part.getBoundingClientRect().x)))]);
  for (const part of ["b", ".is-men .avatar", ".is-men .flag-name > span", ".is-women .avatar", ".is-women small"]) {
    expect(await edges(part), part).toHaveLength(1);
  }
  // The name of the event and of both winners start at the same height, or each has its own line.
  const wide = (page.viewportSize()?.width ?? 0) >= 1020;
  const tops = await page
    .locator(".title-list li")
    .first()
    .locator("b, .flag-name > span")
    .evaluateAll((parts) => new Set(parts.map((part) => Math.round(part.getBoundingClientRect().y))).size);
  expect(tops).toBe(wide ? 1 : 3);
});

test("Last 30 days: an upset opens the two players side by side", async ({ page }) => {
  await page.goto("recent");
  await page.locator("#upsets a").first().click();
  await expect(page.locator(".card")).toHaveCount(2);
  await expect(page.locator(".versus")).toBeVisible();
});
