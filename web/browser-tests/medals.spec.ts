// Who won a title has a gold medal, on every page with titles.

import { expect, test } from "./site";

for (const [path, line] of [
  ["recent", ".fact-row"],
  ["records?list=titles", ".fact-row"],
  ["finals?list=newest", ".fact-row"],
] as const) {
  test(`every title on ${path} has a gold medal`, async ({ page }) => {
    await page.goto(path);
    const lines = page.locator(".board-men").locator(line);
    await expect(lines.first()).toBeVisible();
    await expect(lines.first().locator(".flag-name .medal.is-gold")).toBeVisible();
    expect(await lines.locator(".medal.is-gold").count()).toBe(await lines.count());
  });
}

test("an upset is not a title", async ({ page }) => {
  await page.goto("records?list=upsets");
  await expect(page.locator(".board-men .fact-row").first()).toBeVisible();
  await expect(page.locator(".medal")).toHaveCount(0);
});

test("the finals of one player have gold for a won one and silver for a lost one", async ({ page }) => {
  await page.goto("finals");
  await page.locator(".board-men .fact-row").first().click();
  await expect(page.locator(".is-won").first()).toBeVisible();
  const count = (of: string): Promise<number> => page.locator(of).count();
  expect(await count(".is-won .medal.is-gold")).toBe(await count(".fact-row.is-won"));
  expect(await count(".is-lost .medal.is-silver")).toBe(await count(".fact-row.is-lost"));
});
