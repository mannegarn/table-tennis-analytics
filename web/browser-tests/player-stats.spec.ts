// The Stats tab: consistency, serve and receive, and the table brands. And the ratings with their places on the Overview.

import type { BestData, HistoryFile } from "@/data/types";
import { countOf, formatPercent, formatWhole } from "@/lib/format";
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
  const { standings, consistency } = history;
  if (!standings) throw new Error(`No ratings for ${first.name}.`);
  await expect(panel.locator("tbody tr:not(.standing-group)")).toHaveCount(
    Object.keys(standings).length + (consistency ? 1 : 0),
  );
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

test("consistency shows in Ratings and ranks on Overview and as a panel on Stats", async ({ page }) => {
  const { consistency } = history;
  if (!consistency?.place || !consistency.of) {
    throw new Error(`No ranked consistency for ${first.name}.`);
  }

  await page.goto(`player?player=${first.player_sk}`);
  const ranks = page.locator(".info-panel", { hasText: "Ratings and ranks" });
  const row = ranks.locator("tr", { has: page.getByRole("link", { name: "Consistency", exact: true }) });
  await expect(row).toContainText(consistency.ratio.toFixed(2));
  await expect(row).toContainText(`#${formatWhole(consistency.place)} of ${formatWhole(consistency.of)}`);
  await expect(row.locator("td").last()).toHaveText("–");
  await expect(row.getByRole("link", { name: "Consistency", exact: true })).toHaveAttribute("href", /consistency$/);

  await page.goto(`player?player=${first.player_sk}&tab=stats`);
  const panel = page.locator(".info-panel", {
    has: page.getByRole("heading", { level: 2, name: "Consistency", exact: true }),
  });
  await expect(panel.locator(".consistency-ratio")).toHaveText(consistency.ratio.toFixed(2));
  await expect(panel).toContainText(
    `Match error ${consistency.rmse.toFixed(2)} vs ${consistency.expected_rmse.toFixed(2)} expected over ${countOf(consistency.matches, "match", "matches")} (both ±100 or less).`,
  );
  const rankLink = panel.getByRole("link", {
    name: `#${formatWhole(consistency.place)} of ${formatWhole(consistency.of)} men`,
  });
  await expect(rankLink).toHaveAttribute("href", /consistency$/);
  await expect(panel.getByRole("link", { name: "How consistency works" })).toHaveAttribute(
    "href",
    /how-it-works#consistency$/,
  );

  const cards = panel.locator(".compare-cards li");
  await expect(cards).toHaveCount(2);
  const favCard = cards.first();
  await expect(favCard).toContainText("As favourite");
  await expect(favCard).toContainText(formatPercent((100 * consistency.fav_won) / consistency.fav_played));
  await expect(favCard).toContainText(`${consistency.fav_won} W / ${consistency.fav_played - consistency.fav_won} L`);
  await expect(favCard).toContainText(`Expected ${consistency.fav_expected.toFixed(1)} wins`);

  const dogCard = cards.last();
  await expect(dogCard).toContainText("As underdog");
  if (consistency.dog_played >= 5) {
    await expect(dogCard).toContainText(formatPercent((100 * consistency.dog_won) / consistency.dog_played));
    await expect(dogCard).toContainText(`${consistency.dog_won} W / ${consistency.dog_played - consistency.dog_won} L`);
    await expect(dogCard).toContainText(`Expected ${consistency.dog_expected.toFixed(1)} wins`);
  } else {
    await expect(dogCard).toContainText(`${consistency.dog_won} of ${consistency.dog_played} won`);
    await expect(dogCard).toContainText("Too few to compare.");
  }

  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(0);
});

test("consistency handles unranked players, small role samples, and steady/streaky verdicts", async ({ page }) => {
  const mocked: HistoryFile = {
    player_sk: first.player_sk,
    points: [],
    consistency: {
      ratio: 0.91,
      raw_ratio: 0.89,
      rmse: 0.31,
      expected_rmse: 0.35,
      matches: 18,
      fav_won: 13,
      fav_played: 15,
      fav_expected: 11.8,
      dog_won: 1,
      dog_played: 3,
      dog_expected: 0.9,
    },
  };
  await page.route(`**/data/history/${first.player_sk}.json*`, (route) => route.fulfill({ json: mocked }));
  await page.goto(`player?player=${first.player_sk}`);
  const ranks = page.locator(".info-panel", { hasText: "Ratings and ranks" });
  const row = ranks.locator("tr", { has: page.getByRole("link", { name: "Consistency", exact: true }) });
  await expect(row).toContainText("0.91");
  await expect(row).toContainText("No rank");

  await page.goto(`player?player=${first.player_sk}&tab=stats`);
  const panel = page.locator(".info-panel", {
    has: page.getByRole("heading", { level: 2, name: "Consistency", exact: true }),
  });
  await expect(panel.locator(".consistency-ratio")).toHaveClass(/is-steady/);
  await expect(panel).toContainText("More consistent than expected");
  await expect(panel).toContainText("Unranked (needs 30 matches and activity in the last year)");
  await expect(panel.locator(".compare-cards li").last()).toContainText("1 of 3 won");
  await expect(panel.locator(".compare-cards li").last()).toContainText("Too few to compare.");

  mocked.consistency = { ...mocked.consistency!, ratio: 1.09 };
  await page.reload();
  await expect(panel.locator(".consistency-ratio")).toHaveClass(/is-streaky/);
  await expect(panel).toContainText("More streaky than expected");
});
