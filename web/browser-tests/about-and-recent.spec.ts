import { expect, test } from "./site";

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
  await page.getByRole("button", { name: "Show the competitions in World Table Tennis" }).click();
  await expect(page.locator(".league-group.is-open .competition-row").first()).toBeVisible();
});

test("Last 30 days: an upset opens the two players side by side", async ({ page }) => {
  await page.goto("recent");
  await page.locator("#upsets a").first().click();
  await expect(page.locator(".card")).toHaveCount(2);
  await expect(page.locator(".versus")).toBeVisible();
});
