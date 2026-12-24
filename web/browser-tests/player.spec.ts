import { expect, first, pickPlayer, test } from "./site";

const rows = ".scroll-box tbody tr";

test("a player from the search box opens with every match", async ({ page }) => {
  await page.goto("player");
  await pickPlayer(page, first);
  await expect(page.getByRole("heading", { level: 1 })).toContainText(first.name);
  await expect(page.locator(".chart canvas")).toBeVisible();
  await expect(page.getByRole("heading", { name: `All ${first.matches} rated matches` })).toBeVisible();
  await expect(page.locator(rows)).toHaveCount(first.matches);
});

test("the chart shows the match under the mouse", async ({ page }) => {
  await page.goto(`player?player=${first.player_sk}`);
  const chart = page.locator(".chart canvas").first();
  await expect(chart).toBeVisible();
  await expect(async () => {
    await chart.hover({ position: { x: 150, y: 120 } });
    await expect(page.locator(".tt-player")).toHaveText(first.name, { timeout: 500 });
  }).toPass();
  await expect(page.locator(".tt")).toContainText(/(Won|Lost|Drew) .* vs .*Rating [\d,.]+ \(/);
});

test("First to last turns the list round", async ({ page }) => {
  await page.goto(`player?player=${first.player_sk}`);
  const newest = await page.locator(rows).first().textContent();
  await page.getByRole("button", { name: "First to last" }).click();
  await expect(page.locator(rows).last()).toHaveText(newest ?? "");
  await expect(page).toHaveURL(/order=first/);
});

test("an unknown player gets the search box", async ({ page }) => {
  await page.goto("player?player=1");
  await expect(page.getByText("That player is not on the list.")).toBeVisible();
});

test.describe("without the match history", () => {
  test.use({ allowErrors: true });

  test('it says so, and "Try again" works', async ({ page }) => {
    await page.route("**/data/history/**", (route) => route.abort());
    await page.goto(`player?player=${first.player_sk}`);
    await expect(page.locator(".status")).toContainText("Could not load the rating history");
    await page.unroute("**/data/history/**");
    await page.getByRole("button", { name: "Try again" }).click();
    await expect(page.locator(rows)).toHaveCount(first.matches);
  });
});
