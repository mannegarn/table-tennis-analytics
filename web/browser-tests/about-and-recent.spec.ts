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
  await page.getByRole("button", { name: "Show the competitions in World Table Tennis" }).click();
  await expect(page.locator(".league-group.is-open .competition-row").first()).toBeVisible();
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
  const streak = page.locator("#streaks a").first();
  const wins = await streak.locator("strong").textContent();
  await streak.click();
  await expect(page.locator(".streak-line b")).toHaveText(`${Number.parseInt(wins ?? "", 10)} matches`);
});

test("Last 30 days: an upset opens the two players side by side", async ({ page }) => {
  await page.goto("recent");
  await page.locator("#upsets a").first().click();
  await expect(page.locator(".card")).toHaveCount(2);
  await expect(page.locator(".versus")).toBeVisible();
});
