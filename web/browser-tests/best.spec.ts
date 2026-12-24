import { expect, test } from "./site";

test("Best against: a list is one tap away, stays in the address, and Back returns to it", async ({ page }) => {
  await page.goto("best");
  await page.getByRole("button", { name: "Finals" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Win rates in finals");
  await expect(page).toHaveURL(/best\?list=finals$/);
  // Two groups of buttons, but one choice.
  await expect(page.locator('.best-choice [aria-pressed="true"]')).toHaveText(["Finals"]);

  const first = page.locator(".best-men .fact-row").first();
  const name = await first.locator(".flag-name").textContent();
  await first.click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(name ?? "");
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Win rates in finals");
});

test("Best against: only left-handers have the list of differences", async ({ page }) => {
  await page.goto("best");
  const differences = page.getByRole("heading", { name: "Much better against left-handers than right-handers" });
  await expect(differences).toBeVisible();
  await page.getByRole("button", { name: "Defenders" }).click();
  await expect(differences).toHaveCount(0);
  await expect(page.locator(".info-hint")).toContainText("choppers");
});

test("Best against: a small screen shows the men or the women", async ({ page, isMobile }) => {
  await page.goto("best?list=chinese-players&show=women");
  await expect(page.locator(".best-women .fact-row")).toHaveCount(10);
  await expect(page.locator(".best-women")).toBeVisible();
  await expect(page.locator(".best-men")).toBeVisible({ visible: !isMobile });
  if (!isMobile) return;
  await page.getByRole("button", { name: "Men", exact: true }).click();
  await expect(page.locator(".best-men")).toBeVisible();
  await expect(page.locator(".best-women")).toBeHidden();
  await expect(page).toHaveURL(/best\?list=chinese-players$/);
});

for (const width of [1280, 1024, 900, 768, 390, 360]) {
  test(`Best against: another choice does not move the buttons at ${width}px`, async ({ page, isMobile }) => {
    test.skip(isMobile, "The computer test covers every width.");
    await page.setViewportSize({ width, height: 800 });
    await page.goto("best");
    const button = page.getByRole("button", { name: "Defenders" });
    const before = await button.boundingBox();
    for (const name of ["Chinese players", "Deciding sets", "Penholders"]) {
      await page.getByRole("button", { name }).click();
      expect(await button.boundingBox()).toEqual(before);
    }
  });
}

for (const width of [1440, 1280, 1100, 1024, 900, 860, 768]) {
  test(`Ratings: every page link is in view at ${width}px`, async ({ page, isMobile }) => {
    test.skip(isMobile, "Phones scroll the links sideways.");
    await page.setViewportSize({ width, height: 800 });
    await page.goto("");
    const links = page.locator(".topnav:not(.topnav-about)");
    await expect(page.locator(".show-toggle")).toBeVisible();
    expect(await links.evaluate((row) => row.scrollWidth - row.clientWidth)).toBeLessThanOrEqual(0);
  });
}
