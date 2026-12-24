import { expect, first, test } from "./site";

const rows = ".board-men .row";

test("a sort is kept in the address and after a reload", async ({ page }) => {
  await page.goto("?show=men");
  await page.getByRole("button", { name: /^Sort by Matches/ }).click();
  await expect(page).toHaveURL(/sort=matches/);
  await page.reload();
  await expect(page.getByRole("button", { name: /^Sort by Matches/ })).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(rows)).toHaveCount(20);
});

test("filters in the address are read back", async ({ page }) => {
  const query = "?show=men&top=50&sort=age&hand=Left&min=20";
  await page.goto(query);
  await expect(page.getByRole("button", { name: "Filters, 2 on" })).toBeVisible();
  expect(new URL(page.url()).search).toBe(query);
});

test("the filter menu filters the lists", async ({ page }) => {
  await page.goto("?show=men");
  const count = page.locator(".board-men .count");
  await expect(count).toContainText("active players");
  await page.getByRole("button", { name: "Filters" }).click();
  await page.getByRole("button", { name: "Defender" }).click();
  await expect(count).toContainText("matching players");
  await expect(page).toHaveURL(/style=Defender/);
});

test("a double click on a photo opens the window, and it stays open", async ({ page }) => {
  await page.goto("");
  await page.locator(".row .avatar").first().dblclick({ delay: 20 });
  await page.waitForTimeout(700); // Longer than opening and closing take.
  await expect(page.getByRole("dialog")).toBeVisible();
});

test("a filter value that nobody has is ignored", async ({ page }) => {
  await page.goto("?style=Foo&org=ger");
  await expect(page.locator(".row").first()).toBeVisible();
});

test("a player opens in a window with a chart, and Back closes it", async ({ page }) => {
  await page.goto("?show=men");
  await page.locator(rows).filter({ hasText: first.name }).locator(".rating").click();
  const popup = page.getByRole("dialog", { name: first.name });
  await expect(popup.locator("canvas")).toBeVisible();
  await expect(popup.locator(".pop-match")).toHaveCount(5);
  await page.goBack();
  await expect(popup).toBeHidden();
  await expect(page.locator(rows).first()).toBeVisible();
});

test("Back from Player details returns to the same spot in the list", async ({ page }) => {
  await page.goto("?show=men&top=100");
  const row = page.locator(rows).nth(69);
  await row.scrollIntoViewIfNeeded();
  const before = await page.evaluate(() => window.scrollY);
  expect(before).toBeGreaterThan(1000);
  await row.locator(".rating").click();
  await page.getByRole("dialog").locator(".details-link").click();
  await expect(page).toHaveURL(/player\?player=/);
  await page.goBack();
  await expect(row).toBeInViewport();
  await expect(page.getByRole("dialog")).toBeHidden();
  expect(Math.abs((await page.evaluate(() => window.scrollY)) - before)).toBeLessThan(5);
});

test("the numbers on the top 3 balls are dark", async ({ page }) => {
  // The build once loaded the stylesheets in another order than "npm run dev" and made them light red.
  await page.goto("?show=men");
  await expect(page.locator(`${rows}.rank-1 .rank`)).toHaveCSS("color", "rgb(61, 23, 0)");
  await expect(page.locator(`${rows}.rank-2 .rank`)).toHaveCSS("color", "rgb(42, 29, 59)");
});
