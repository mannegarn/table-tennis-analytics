// The Stats tab: serve and receive, and the table brands. And the ratings with their places on the Overview.

import type { BestData, HistoryFile } from "@/data/types";
import { formatPercent, formatWhole } from "@/lib/format";
import { expect, first, leaderboard, readData, test } from "./site";

const history = readData<HistoryFile>(`history/${first.player_sk}.json`);

test("serve and receive say how many points were won, next to the average", async ({ page }) => {
  const { serves } = history;
  if (!serves) throw new Error("No points on serve for one of the best players.");
  await page.goto(`player?player=${first.player_sk}&tab=stats`);
  const panel = page.locator(".info-panel", { hasText: "Serve and receive" });
  const cards = panel.locator("li");
  await expect(cards).toHaveCount(2);
  for (const [at, [won, played]] of [serves.serve, serves.receive].entries()) {
    await expect(cards.nth(at)).toContainText(formatPercent((100 * won) / played));
    await expect(cards.nth(at)).toContainText(`${formatWhole(won)} of ${formatWhole(played)} points`);
  }
  await expect(cards.first()).toContainText(formatPercent(serves.average));
  await panel.getByRole("link", { name: "The best servers" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Best servers");
});

test("the overview has every rating of the player with its place, and a name opens its list", async ({ page }) => {
  await page.goto(`player?player=${first.player_sk}`);
  const panel = page.locator(".info-panel", { hasText: "Ratings and ranks" });
  const { standings } = history;
  if (!standings) throw new Error(`No ratings for ${first.name}.`);
  await expect(panel.locator("tbody tr:not(.standing-group)")).toHaveCount(Object.keys(standings).length);
  for (const [name, standing] of [
    ["Match-rating", standings.match],
    ["Set-rating", standings.sets],
    ["Points-rating", standings.points],
    ["Serve-rating", standings.serve],
    ["Receive-rating", standings.receive],
  ] as const) {
    if (!standing?.rating || !standing.place || !standing.of) throw new Error(`No ${name} for ${first.name}.`);
    const line = panel.locator("tr", { has: page.getByRole("link", { name }) });
    await expect(line).toContainText(formatWhole(standing.rating));
    await expect(line).toContainText(`#${formatWhole(standing.place)} of ${formatWhole(standing.of)}`);
  }
  await panel.getByRole("link", { name: "Points-rating" }).click();
  const place = page.locator(".board-men .rows > li", { hasText: first.name }).locator(".rank");
  await expect(place).toHaveText(String(standings.points?.place));
});

test("a Chinese player has a place against Chinese players, and the link shows them on that list", async ({ page }) => {
  const own = readData<BestData>("best.json").lists.chinese.men.find((row) => row.own_group && row.rating);
  if (!own) throw new Error("No Chinese player on the list against Chinese players.");
  const place = readData<HistoryFile>(`history/${own.player}.json`).standings?.chinese?.place;
  expect(place).toBeGreaterThan(0);
  await page.goto(`player?player=${own.player}`);
  const line = page.locator(".standings tr", { has: page.getByRole("link", { name: "Chinese players" }) });
  await expect(line).toContainText(`#${place} of `);
  await line.getByRole("link").click();
  const row = page.locator(".board-men .rows > li", { has: page.locator(`a[href*="${own.player}"]`) });
  await expect(row.locator(".rank")).toHaveText(String(place));
});

test("a table brand opens the matches on it, and Back returns", async ({ page }) => {
  await page.goto(`player?player=${first.player_sk}&tab=stats`);
  const line = page.locator(".table-rates li").first();
  const brand = (await line.locator(".rate-label span").textContent()) ?? "";
  const own = history.points.filter(({ table }) => table === brand);
  await line.getByRole("button").click();
  await expect(page).toHaveURL(new RegExp(`tab=matches.*table=${brand.replace(" ", "\\+")}`));
  await expect(page.getByRole("heading", { level: 2 }).filter({ hasText: "rated matches" })).toHaveText(
    `${own.length} of ${history.points.length} rated matches`,
  );
  await page.getByRole("button", { name: `Remove ${brand}` }).click();
  await expect(page).not.toHaveURL(/table=/);
  await page.goBack();
  await expect(page.getByRole("heading", { name: "Win rate by table brand" })).toBeVisible();
});

test("a player without those numbers has none of the panels", async ({ page }) => {
  const bare = leaderboard.women.players.find((p) => {
    if (p.matches < 10 || p.matches > 20) return false;
    const { serves, points } = readData<HistoryFile>(`history/${p.player_sk}.json`);
    return !serves && points.every(({ table }) => !table);
  });
  if (!bare) throw new Error("Every player has them now.");
  await page.goto(`player?player=${bare.player_sk}&tab=stats`);
  await expect(page.locator(".pl-matches, .info-panel").first()).toBeVisible();
  await expect(page.getByText("Serve and receive")).toHaveCount(0);
  await expect(page.getByText("Win rate by table brand")).toHaveCount(0);
});
