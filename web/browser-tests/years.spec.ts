// The best of each year: four panels, each with a list for the men and one for the women.

import type { YearData, YearsData } from "@/data/types";
import { formatWhole } from "@/lib/format";
import { recordText } from "@/stats/players";
import { expect, readData, test, thisYear } from "./site";

const data = readData<YearsData>("years.json");
const yearOf = (name: string) => data.years.find(({ year }) => year === name) as YearData;
const nameOf = (sk: string) => data.players[sk]?.name ?? "no name";
/** Not the one the page opens with. */
const older = data.years.filter(({ year }) => year < thisYear)[1] as YearData;

test("it opens with this year, short lists, and a button for the rest", async ({ page }) => {
  await page.goto("years?show=men");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(`Best of ${thisYear}`);
  await expect(page.locator(".info-panel h2")).toHaveText([
    "Most singles titles",
    "Most wins",
    "Highest win rates",
    "Biggest rating rises",
  ]);
  const { wins } = yearOf(thisYear).men;
  const panel = page.locator("#wins");
  const lines = panel.locator(".board-men li:visible");
  await expect(lines).toHaveCount(5);
  await expect(lines.locator(".flag-name")).toHaveText(wins.slice(0, 5).map(({ player }) => nameOf(player)));
  await panel.getByRole("button", { name: `Show top ${wins.length}` }).click();
  await expect(lines).toHaveCount(wins.length);

  // It stays so in another year.
  await page.getByRole("group", { name: "Year" }).getByRole("button", { name: older.year }).click();
  await expect(lines).toHaveCount(older.men.wins.length);
  await panel.getByRole("button", { name: "Show top 5" }).click();
  await expect(lines).toHaveCount(5);
});

test("another year is in the address, and a reload keeps it", async ({ page }) => {
  await page.goto("years");
  await page.getByRole("group", { name: "Year" }).getByRole("button", { name: older.year }).click();
  for (let visit = 0; visit < 2; visit++) {
    await expect(page).toHaveURL(new RegExp(`year=${older.year}`));
    await expect(page).toHaveTitle(new RegExp(older.year));
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(`Best of ${older.year}`);
    await expect(page.locator(".lead")).toContainText(`${formatWhole(older.matches)} rated matches`);
    await page.reload();
  }
  await page.getByRole("group", { name: "Year" }).getByRole("button", { name: thisYear }).click();
  await expect(page).not.toHaveURL(/year=/);
});

for (const { id, list } of [
  { id: "wins", list: "wins" },
  { id: "win-rates", list: "rates" },
] as const) {
  test(`${id}: a line opens the same matches on the player's page`, async ({ page }) => {
    await page.goto(`years?year=${older.year}&show=women`);
    const row = older.women[list][0];
    if (!row) throw new Error("no line");
    await page.locator(`#${id} .board-women li a`).first().click();
    await expect(page.getByRole("heading", { level: 1 })).toContainText(nameOf(row.player));
    await expect(page.locator(".pl-matches h2")).toHaveText(new RegExp(`^${row.matches} of \\d+ rated matches$`));
    await expect(page.locator(".m-facts")).toContainText(recordText(row));
    await page.goBack();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(`Best of ${older.year}`);
  });
}

test("a title line opens its finals, with links to the event, the opponent and all finals", async ({ page }) => {
  await page.goto(`years?year=${older.year}&show=men`);
  const best = older.men.titles[0];
  const newest = best?.won[0];
  if (!best || !newest) throw new Error("no title");
  const line = page.locator("#titles .board-men li").first();
  await expect(line.locator(".fact-value")).toHaveText(new RegExp(`^${best.won.length}titles?$`));
  await line.locator("summary").click();
  await expect(line.locator(".won-finals li")).toHaveCount(best.won.length);

  const final = line.locator(".won-finals li").first();
  await final.getByRole("link", { name: newest.event }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(newest.event);
  await page.goBack();
  await line.locator("summary").click();
  await final.getByRole("link", { name: /^Compare / }).click();
  await expect(page.locator(".card").last()).toContainText(nameOf(newest.loser));
  await page.goBack();
  await line.locator("summary").click();
  await line.getByRole("link", { name: /^All finals of / }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(nameOf(best.player));
});

test("the first year says why there are no rises", async ({ page }) => {
  const oldest = data.years.at(-1) as YearData;
  test.skip(oldest.men.rises.length > 0, "Somebody has a rise.");
  await page.goto(`years?year=${oldest.year}&show=men`);
  await expect(page.locator("#rises .board-men")).toContainText(`The ratings start in ${oldest.year}`);
});

test("nothing is cut or too wide, with every line open", async ({ page, isMobile }) => {
  for (const width of isMobile ? [320, 360, 412] : [768, 1024, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto(`years?year=${older.year}`);
    await expect(page.locator("#titles summary").first()).toBeVisible();
    const wrong = await page.evaluate(() => {
      for (const button of document.querySelectorAll<HTMLElement>(".show-more")) button.click();
      for (const line of document.querySelectorAll("details")) line.open = true;
      const cut = [...document.querySelectorAll(".info-panel li, .info-panel li *")]
        .filter((part) => part.clientWidth > 0 && part.scrollWidth > part.clientWidth + 9) // A line's touch area is 8px wider.
        .map((part) => `${part.className}: ${part.textContent}`);
      return { cut, wide: document.documentElement.scrollWidth > document.documentElement.clientWidth };
    });
    expect(wrong, `at ${width}px`).toEqual({ cut: [], wide: false });
  }
});
