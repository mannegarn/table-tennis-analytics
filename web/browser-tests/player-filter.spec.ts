// The Filters of the Ratings page in the header (.page-head) of every page with player lists.

import type { Page } from "@playwright/test";
import { expect, leaderboard, listTab, smash, test } from "./site";

const LISTS = [
  "",
  "consistency",
  "records",
  "years",
  "recent",
  "best",
  "finals",
  "events?league=WTT+%2B+ITTF&in=WTT+Champions&list=titles",
  `event?id=${smash.event_sk}&list=upsets`,
  "h2h",
];
const men = (page: Page) => page.locator(".board-men");
const filters = (page: Page) => page.locator(".page-head .filter-btn").first();

for (const path of LISTS) {
  test(`${path || "ratings"} puts Filters in the page header, never in a column heading`, async ({ page }) => {
    await page.goto(path);
    await expect(filters(page)).toBeVisible();
    await expect(page.locator(".board-head .filter-btn")).toHaveCount(0);
  });
}

test("a list keeps the players who fit, each at their own place, and the filter stays for other tabs", async ({
  page,
}) => {
  await page.goto("best");
  const count = men(page).locator(".count > span").first();
  const all = Number((await count.textContent())?.match(/\d+/)?.[0]);
  await filters(page).click();
  await page.locator(".filter-sheet").getByRole("button", { name: "Left-handed" }).click();
  await expect(count).toHaveText(new RegExp(`^\\d+ of ${all} players$`));
  await expect(page).toHaveURL(/[?&]hand=Left/);
  await expect(filters(page)).toHaveAccessibleName("Filters, 1 on");

  const hands = new Map(leaderboard.men.players.map((player) => [player.player_sk, player.hand]));
  const links = men(page).locator(".rows a[href*='player=']");
  const shown = await links.evaluateAll((found) =>
    found.map((link) => new URL((link as HTMLAnchorElement).href).searchParams.get("player") ?? ""),
  );
  expect(shown.length).toBeGreaterThan(3);
  expect(shown.map((sk) => hands.get(sk))).toEqual(shown.map(() => "Left"));

  await page.locator(".filter-sheet").getByRole("button", { name: "Close filters" }).click();
  await page.getByRole("button", { name: "Strongest" }).click();
  await expect(count).toHaveText(/ of /);
  await page.reload();
  await expect(count).toHaveText(/ of /);
});

test("with nobody left it says so, and one button clears the filters", async ({ page }) => {
  await page.goto("records?list=upsets&min=2&age=1-2");
  await expect(men(page)).toContainText("Nobody on this list matches the filters.");
  await men(page).getByRole("button", { name: "Clear filters" }).click();
  await expect(men(page).locator(".rows > li").nth(3)).toBeVisible();
  await expect(page).not.toHaveURL(/age=/);
});

test("opening the menu does not draw the list again", async ({ page }) => {
  await page.goto("best");
  await men(page)
    .locator(".rows > li")
    .first()
    .evaluate((line) => line.setAttribute("data-same", ""));
  await filters(page).click();
  await expect(page.locator(".filter-sheet[open]")).toContainText("Men: ");
  await expect(men(page).locator("[data-same]")).toHaveCount(1);
});

for (const path of ["./", "best"]) {
  test(`the grip is a filter, although penholders have no list of their own (${path})`, async ({ page }) => {
    const grips = new Map(leaderboard.men.players.map((player) => [player.player_sk, player.grip]));
    await page.goto(path);
    await filters(page).click();
    await page.locator(".filter-sheet").getByRole("button", { name: "Penhold" }).click();
    await expect(page).toHaveURL(/[?&]grip=Penhold/);
    const links = men(page).locator(".rows a[href*='player=']");
    await expect(links.first()).toBeVisible();
    const shown = await links.evaluateAll((found) =>
      found.map((link) => new URL((link as HTMLAnchorElement).href).searchParams.get("player") ?? ""),
    );
    expect(new Set(shown.map((sk) => grips.get(sk)))).toEqual(new Set(["Penhold"]));
  });
}

test("switching to a tab without player filters hides the header button and closes the sheet", async ({
  page,
  isMobile,
}) => {
  await page.goto(`event?id=${smash.event_sk}&list=upsets`);
  await expect(filters(page)).toBeVisible();
  if (!isMobile) {
    // On desktop the filter panel is non-modal, so visitors can switch tabs while it is open.
    await filters(page).click();
    await expect(page.locator(".filter-sheet[open]")).toBeVisible();
  }
  await listTab(page, "Singles").click();
  await expect(filters(page)).toBeHidden();
  await expect(page.locator(".filter-sheet[open]")).toHaveCount(0);
});

test("headers without other controls keep lead text to the left half and place Filters under it on wide screens", async ({
  page,
  isMobile,
}) => {
  test.skip(isMobile, "Desktop two-column header layout.");
  for (const path of ["consistency", "finals"]) {
    await page.goto(path);
    await expect(filters(page)).toBeVisible();
    await page.evaluate(() => document.fonts.ready);
    const rects = await page.evaluate(() => {
      const head = document.querySelector(".page-head")?.getBoundingClientRect();
      const lead = document.querySelector(".page-head .lead")?.getBoundingClientRect();
      const btn = document.querySelector(".page-head .filter-btn")?.getBoundingClientRect();
      if (!head || !lead || !btn) return null;
      return {
        head: { left: head.left, width: head.width },
        lead: { left: lead.left, right: lead.right, bottom: lead.bottom, width: lead.width },
        btn: { left: btn.left, top: btn.top },
      };
    });
    expect(rects, path).not.toBeNull();
    if (!rects) continue;
    // Lead stays within the left half of the header, and Filters sits left-aligned below it.
    expect(rects.lead.right, `${path} lead stays in left half`).toBeLessThanOrEqual(
      rects.head.left + rects.head.width * 0.5,
    );
    expect(Math.abs(rects.btn.left - rects.lead.left), `${path} Filters left edge`).toBeLessThanOrEqual(2);
    expect(rects.btn.top, `${path} Filters below lead`).toBeGreaterThanOrEqual(rects.lead.bottom);
  }
});
