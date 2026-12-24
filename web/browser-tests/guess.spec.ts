import { expect, test } from "./site";

test("Guess the winner: ten guesses give a result, which a reload keeps", async ({ page }) => {
  await page.goto("guess?game=test1");
  for (let i = 1; i <= 10; i++) {
    await expect(page.getByText(`Match ${i} of 10`)).toBeVisible();
    await page.locator(".guess-side").first().click();
    await expect(page.locator(".guess-answer")).toHaveText(/^(Right|Wrong)/);
    await page.getByRole("button", { name: i < 10 ? "Next match" : "See the result" }).click();
  }
  await expect(page.locator(".guess-result li")).toHaveCount(10);
  const title = page.locator(".guess-result h2");
  const before = await title.textContent();
  await page.reload();
  await expect(title).toHaveText(before ?? "");
  await page.getByRole("button", { name: "Ten new matches" }).click();
  await expect(page.getByText("Match 1 of 10")).toBeVisible();
  await expect(page).not.toHaveURL(/picks/);
});

test("Guess the winner: the answer does not move the page", async ({ page }) => {
  await page.goto("guess?game=test1");
  const second = page.locator(".guess-side").nth(1);
  await expect(second).toBeVisible();
  const before = await second.boundingBox();
  await second.click();
  await expect(page.locator(".guess-answer")).toHaveText(/^(Right|Wrong)/);
  expect(await second.boundingBox()).toEqual(before);
});
