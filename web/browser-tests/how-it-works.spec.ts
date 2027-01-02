// The page "How the ratings work": the links to its parts from the "i" of each list, and the way back.

import type { Page } from "@playwright/test";
import { RATING_PARTS } from "@/stats/rating-parts";
import { expect, loadLines, PAGES, test } from "./site";

const more = (page: Page) => page.locator(".list-info-more a");
const openInfo = (page: Page) => page.locator(".info-btn").filter({ visible: true }).first().click();

/** A list, the part that explains it, and what the way back says. */
const LISTS = [
  ["", "ratings", "the ratings"],
  ["countries", "ratings", "Countries"],
  ["leagues", "ratings", "Leagues"],
  ["consistency", "consistency", "consistency"],
  ["records?list=upsets", "win-chance", "the records"],
  ["years?list=titles", "matches", "the best of the year"],
  ["years?list=fallers", "ratings", "the best of the year"],
  ["recent?list=risers", "ratings", "the last 30 days"],
  ["finals", "matches", "the winners"],
  ["h2h", "win-chance", "Head to head"],
  ["best?list=defenders", "opponents", "Best against"],
  ["best?list=deciding-sets", "pressure", "Best against"],
  ["best?list=serving", "serve-rating", "Best against"],
  ["best?list=points", "points-rating", "Best against"],
] as const;

for (const [path, part, name] of LISTS) {
  test(`the "i" of /${path} opens the part that explains it, and there is a way back`, async ({ page }) => {
    await page.goto(path);
    await openInfo(page);
    await expect(more(page)).toHaveText(`How the ratings work: ${RATING_PARTS[part]}`);
    const from = page.url();
    await more(page).click();
    await expect(page).toHaveURL(new RegExp(`/how-it-works#${part}$`));
    const tile = page.locator(`#${part}`);
    await expect(tile.getByRole("heading")).toBeInViewport();
    await expect(tile.getByRole("listitem").first()).toBeVisible(); // The link opened it.
    await expect(page.locator(".tile [open]")).toHaveCount(1);
    const back = page.getByRole("link", { name: `Back to ${name}`, exact: true });
    await expect(back).toBeInViewport({ ratio: 1 });
    await back.click();
    await expect(page).toHaveURL(from);
    await expect(page.locator(".list-info")).toBeHidden();
  });
}

test("the way back finds the list at the same place", async ({ page }) => {
  await page.goto("records?list=titles&show=men");
  const lines = page.locator(".board-men .open-line");
  await loadLines(page, lines, 60);
  await lines.nth(55).scrollIntoViewIfNeeded();
  const place = await page.evaluate(() => Math.round(scrollY));
  expect(place).toBeGreaterThan(1000);
  await openInfo(page);
  await more(page).click();
  await page.getByRole("link", { name: "Back to the records" }).click();
  await expect.poll(() => page.evaluate(() => Math.round(scrollY))).toBe(place);
});

test("every part that a link can open is on the page, once", async ({ page }) => {
  await page.goto("how-it-works");
  for (const [part, title] of Object.entries(RATING_PARTS)) {
    await expect(page.locator(`#${part}`)).toHaveCount(1);
    await expect(page.locator(`#${part}`).getByRole("heading").first()).toHaveText(title);
  }
});

test("a tile opens its bullet points and closes them again", async ({ page }) => {
  await page.goto("how-it-works");
  await expect(page.locator(".tile [open]")).toHaveCount(0);
  const tile = page.locator("#points-rating");
  const bullet = tile.getByText("Points are not known for every match.");
  await expect(bullet).toBeHidden();
  await tile.locator("summary").click();
  await expect(bullet).toBeVisible();
  await tile.locator("summary").click();
  await expect(bullet).toBeHidden();
  await tile.getByRole("link", { name: "See the list: Points-rating" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Highest points-rating");
});

for (const [name, words] of [
  ["Serve-rating", "Adjusted rating: the points-rating, changed by the points on their own serve."],
  ["Receive-rating", "Adjusted rating: the points-rating, changed by the points when receiving."],
  ["Opponent-rating", "Rating: only matches against left-handers."],
  ["Ratings under pressure", "Rating: only finals. Mostly luck."],
] as const) {
  test(`${name}: "See the list" opens the ratings, not the win rates`, async ({ page }) => {
    await page.goto("how-it-works");
    await page.getByRole("link", { name: `See the list: ${name}` }).click();
    await expect(page.locator(".list-intro")).toHaveText(words);
  });
}

test("without a page to go back to, the end of the page leads to the ratings", async ({ page }) => {
  for (const from of [null, "coverage"]) {
    if (from) {
      await page.goto(from);
      await page.evaluate((url) => location.assign(url), "how-it-works");
    } else {
      await page.goto("how-it-works");
    }
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("How the ratings work");
    await expect(page.getByRole("link", { name: /^Back to / })).toHaveCount(0);
  }
  await page.getByRole("link", { name: "See the ratings" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(PAGES[0]?.heading ?? "");
});

test("the way back opened in a new tab is a normal link", async ({ page, context, isMobile }) => {
  test.skip(isMobile, "A phone has no Ctrl.");
  await page.goto("countries");
  await openInfo(page);
  await more(page).click();
  const opened = context.waitForEvent("page");
  await page.getByRole("link", { name: "Back to Countries" }).click({ modifiers: ["ControlOrMeta"] });
  await expect(await opened).toHaveURL(/\/countries$/);
  await expect(page).toHaveURL(/\/how-it-works#ratings$/);
});
