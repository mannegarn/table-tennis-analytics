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

test("the numbers on the top 3 balls are dark", async ({ page }) => {
  // The build once loaded the stylesheets in another order than "npm run dev" and made them light red.
  await page.goto("?show=men");
  await expect(page.locator(`${rows}.rank-1 .rank`)).toHaveCSS("color", "rgb(61, 23, 0)");
  await expect(page.locator(`${rows}.rank-2 .rank`)).toHaveCSS("color", "rgb(42, 29, 59)");
});
