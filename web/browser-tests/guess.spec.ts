import { existsSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test } from "./site";

test.skip(
  !existsSync(resolve(import.meta.dirname, "../html/guess.html")),
  "The game is off the site for now (web/README.md).",
);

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
});

test("Guess the winner: the address gives a friend the game, not your guesses", async ({ page, context }) => {
  await page.goto("guess?game=test1");
  const title = await page.locator(".guess-match h2").textContent();
  await page.locator(".guess-side").first().click();
  await expect(page.locator(".guess-answer")).toHaveText(/^(Right|Wrong)/);
  const friend = await context.newPage();
  await friend.goto(page.url());
  await expect(friend.getByText("Match 1 of 10")).toBeVisible();
  await expect(friend.locator(".guess-match h2")).toHaveText(title ?? "");
  await expect(friend.locator(".guess-answer")).toHaveText("Pick the player you think won.");
});

for (const size of [
  { width: 390, height: 664 },
  { width: 1280, height: 660 },
]) {
  test(`Guess the winner: the next button is in view at ${size.width} by ${size.height}`, async ({ page }) => {
    await page.setViewportSize(size);
    await page.goto("guess?game=test1");
    await page.locator(".guess-side").first().click();
    await expect(page.getByRole("button", { name: "Next match" })).toBeInViewport({ ratio: 1 });
  });
}

test("Guess the winner: the answer does not move the page", async ({ page }) => {
  await page.goto("guess?game=test1");
  const second = page.locator(".guess-side").nth(1);
  await expect(second).toBeVisible();
  const before = await second.boundingBox();
  await second.click();
  await expect(page.locator(".guess-answer")).toHaveText(/^(Right|Wrong)/);
  expect(await second.boundingBox()).toEqual(before);
});
