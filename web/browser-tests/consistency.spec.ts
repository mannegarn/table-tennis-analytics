// Player consistency page: ascending ratio order, flipping to streaky first, filters and player links.

import type { ConsistencyData } from "@/data/types";
import { countOf } from "@/lib/format";
import { expect, leaderboard, readData, test, turnButton } from "./site";

const data = readData<ConsistencyData>("consistency.json");
const nameOf = (sk: string): string => data.players[sk]?.name ?? "no name";

test("lists players in ascending ratio order with error breakdown and ratio classes", async ({ page }) => {
  await page.goto("consistency?show=men");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Player consistency");
  await expect(page.locator(".board-men .count")).toContainText(`${data.men.length} players`);

  const lines = page.locator(".board-men .rows > li");
  await expect(lines.locator(".flag-name")).toHaveText(data.men.slice(0, 50).map(({ player }) => nameOf(player)));

  const [first] = data.men;
  if (!first) throw new Error("no men on consistency list");
  const top = lines.first();
  await expect(top.locator(".rank")).toHaveText("1");
  await expect(top.locator(".fact-value strong")).toHaveText(first.ratio.toFixed(2));
  await expect(top.locator(".fact-who")).toContainText(
    `Error ${first.rmse.toFixed(2)} vs ${first.expected_rmse.toFixed(2)} expected`,
  );
  await expect(top.locator(".fact-who")).toContainText(countOf(first.matches, "match", "matches"));
  if (first.ratio < 0.95) await expect(top.locator("a.fact-row")).toHaveClass(/\bis-steady\b/);
});

test("turning the order shows the most streaky players first with true ranks and ?dir=up", async ({ page }) => {
  await page.goto("consistency?show=men");
  await expect(turnButton(page)).toHaveText("most consistent first");
  await turnButton(page).click();

  await expect(page).toHaveURL(/[?&]dir=up/);
  await expect(turnButton(page)).toHaveText("most streaky first");

  const reversed = [...data.men].reverse();
  const lines = page.locator(".board-men .rows > li");
  await expect(lines.locator(".flag-name")).toHaveText(reversed.slice(0, 50).map(({ player }) => nameOf(player)));

  const [streakiest] = reversed;
  if (!streakiest) throw new Error("no men on consistency list");
  const top = lines.first();
  await expect(top.locator(".rank")).toHaveText(String(data.men.length));
  await expect(top.locator(".fact-value strong")).toHaveText(streakiest.ratio.toFixed(2));
  if (streakiest.ratio > 1.05) await expect(top.locator("a.fact-row")).toHaveClass(/\bis-streaky\b/);
});

test("filters in the header work and preserve original ranks", async ({ page }) => {
  const hands = new Map(leaderboard.men.players.map((player) => [player.player_sk, player.hand]));
  const expected = data.men
    .map((row, index) => ({ player: row.player, rank: String(index + 1) }))
    .filter(({ player }) => hands.get(player) === "Left");
  expect(expected.length).toBeGreaterThan(3);

  await page.goto("consistency?show=men");
  await expect(page.locator(".board-head .filter-btn")).toHaveCount(0);
  await page.locator(".page-head .filter-btn").click();
  await page.locator(".filter-sheet").getByRole("button", { name: "Left-handed" }).click();

  await expect(page).toHaveURL(/[?&]hand=Left/);
  await expect(page.locator(".board-men .count > span").first()).toHaveText(
    `${expected.length} of ${data.men.length} players`,
  );

  const lines = page.locator(".board-men .rows > li");
  await expect(lines.locator(".flag-name")).toHaveText(expected.slice(0, 50).map(({ player }) => nameOf(player)));
  await expect(lines.locator(".rank")).toHaveText(expected.slice(0, 50).map(({ rank }) => rank));
});

test("minimum rating filter lets visitors view top streaky players", async ({ page }) => {
  const ratings = new Map(leaderboard.men.players.map((player) => [player.player_sk, Math.round(player.rating)]));
  const eliteStreaky = [...data.men]
    .map((row, index) => ({ player: row.player, rank: String(index + 1) }))
    .reverse()
    .filter(({ player }) => (ratings.get(player) ?? 0) >= 2000);
  expect(eliteStreaky.length).toBeGreaterThan(3);

  await page.goto("consistency?show=men&dir=up");
  await page.locator(".page-head .filter-btn").click();
  const slider = page.locator(".filter-sheet").getByRole("slider", { name: "Minimum match-rating" });
  await slider.fill("2000");
  await slider.dispatchEvent("input");

  await expect(page).toHaveURL(/[?&]rating=2000/);
  await expect(page.locator(".page-head .filter-btn")).toHaveAccessibleName("Filters, 1 on");
  await expect(page.locator(".board-men .count > span").first()).toHaveText(
    `${eliteStreaky.length} of ${data.men.length} players`,
  );

  const lines = page.locator(".board-men .rows > li");
  await expect(lines.locator(".flag-name")).toHaveText(eliteStreaky.slice(0, 50).map(({ player }) => nameOf(player)));
  await expect(lines.locator(".rank")).toHaveText(eliteStreaky.slice(0, 50).map(({ rank }) => rank));
});

test("clicking a player row opens their player page", async ({ page }) => {
  const [first] = data.men;
  if (!first) throw new Error("no men on consistency list");

  await page.goto("consistency?show=men");
  await page.locator(".board-men .rows a.fact-row").first().click();

  await expect(page).toHaveURL(new RegExp(`player\\?player=${first.player}(?:&|$)`));
  await expect(page.getByRole("heading", { level: 1 })).toContainText(nameOf(first.player));
});

test("small print opens from the heading and narrow phones have no overflow", async ({ page, isMobile }) => {
  if (isMobile) await page.setViewportSize({ width: 360, height: 780 });
  await page.goto("consistency?show=men");
  await expect(page.locator(".board-men .rows > li").first()).toBeVisible();

  const tooWide = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(tooWide).toBeLessThanOrEqual(0);

  await page.locator(".board-men").getByRole("button", { name: "About this list" }).click();
  const print = page.locator(".list-info");
  await expect(print).toContainText("1.00 is as expected.");
  await expect(print.locator('a[href*="how-it-works#consistency"]')).toBeVisible();
});
