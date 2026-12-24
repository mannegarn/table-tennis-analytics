import { expect, first, pickPlayer, second, test } from "./site";

test("two players from the search box are compared", async ({ page }) => {
  await page.goto("h2h");
  await pickPlayer(page, first);
  await expect(page.locator(".chart canvas")).toBeVisible();
  await pickPlayer(page, second);
  await expect(page.locator(".card")).toHaveCount(2);
  await expect(page.locator(".versus")).toContainText("If they met now");
  const address = new URL(page.url()).searchParams;
  expect([address.get("player"), address.get("compare")]).toEqual([first.player_sk, second.player_sk]);
});

test("a pair in the address opens", async ({ page }) => {
  await page.goto(`h2h?player=${first.player_sk}&compare=${second.player_sk}`);
  await expect(page.locator(".card")).toHaveCount(2);
  await expect(page.locator(".versus")).toBeVisible();
  await expect(page.locator(".record-waiting")).toHaveCount(0);
});

test("with one player, a most met opponent is one tap away", async ({ page }) => {
  // A slow download: the row is there first, and the opponents come in later.
  await page.route("**/history/**", async (route) => {
    await new Promise((done) => setTimeout(done, 400));
    await route.continue();
  });
  await page.goto(`h2h?player=${first.player_sk}`);
  const rival = page.locator(".rival").first();
  await expect(rival).toContainText(/\d+–\d+$/);
  // The faded end says that there are more. Without it, a phone seems to show only one.
  const row = page.locator(".rival-row");
  const hidden = await row.evaluate((node) => node.scrollWidth - node.clientWidth);
  if (hidden > 4) await expect(row).toHaveClass(/has-more/);
  await rival.click();
  await expect(page.locator(".card")).toHaveCount(2);
  await expect(page.locator(".rival")).toHaveCount(0);
  await expect(page.locator(".h2h-match").first()).toBeVisible();
});

test("a notable match-up opens that pair", async ({ page }) => {
  await page.goto("h2h");
  await page.getByRole("button", { name: "Most dominant" }).click();
  await page.locator(".sp-row").first().click();
  await expect(page.locator(".sp-row").first()).toHaveAttribute("aria-current", "true");
  await expect(page.locator(".h2h-match").first()).toBeVisible();
});

test("the same player twice in the address counts once", async ({ page }) => {
  await page.goto(`h2h?player=${first.player_sk}&compare=${first.player_sk}`);
  await expect(page.locator(".card")).toHaveCount(1);
  await expect(page.locator(".versus")).toHaveCount(0);
});

test("the old graphs address still works", async ({ page }) => {
  await page.goto(`graphs.html?player=${first.player_sk}`);
  await expect(page).toHaveURL(new RegExp(`/h2h(\\.html)?\\?player=${first.player_sk}`));
  await expect(page.locator(".card")).toContainText(first.name);
});
