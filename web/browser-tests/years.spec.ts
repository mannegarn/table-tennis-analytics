// The best of each year: a tab per list, and the year in the header.

import { BEFORE_AND_AFTER } from "@/components/change-lists";
import type { YearData, YearsData } from "@/data/types";
import { formatWhole } from "@/lib/format";
import { bestRates, biggestDrops, biggestRises, mostMatches, mostWins, ratedOnly } from "@/stats/player-lists";
import { recordText } from "@/stats/players";
import { expect, listTab, readData, test, thisYear } from "./site";

const data = readData<YearsData>("years.json");
const yearOf = (name: string) => data.years.find(({ year }) => year === name) as YearData;
const nameOf = (sk: string) => data.players[sk]?.name ?? "no name";
/** Not the one the page opens with. */
const older = data.years.filter(({ year }) => year < thisYear)[1] as YearData;

test("each list is a tab, and another year keeps the tab and how many lines show", async ({ page }) => {
  await page.goto("years?show=men");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(`Best of ${thisYear}`);
  await expect(page.getByRole("group", { name: "Lists on this page" }).getByRole("button")).toHaveText([
    "Titles",
    "Wins",
    "Matches",
    "Win rate",
    "Risers",
    "Fallers",
  ]);
  const lines = page.locator(".board-men li");
  const names = lines.locator(".flag-name");
  const count = page.locator(".board-men .count");
  const { players } = yearOf(thisYear).men;
  await listTab(page, "Matches").click();
  await expect(count).toContainText(`${players.length} players`);
  await expect(names).toHaveText(
    mostMatches(players)
      .slice(0, 50)
      .map(({ player }) => nameOf(player)),
  );

  await page.getByRole("group", { name: "Year" }).getByRole("button", { name: older.year }).click();
  await expect(listTab(page, "Matches")).toHaveAttribute("aria-pressed", "true");
  await expect(names.first()).toHaveText(nameOf(mostMatches(older.men.players)[0]?.player ?? ""));
  await page.reload();
  await expect(count).toContainText(`${older.men.players.length} players`);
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

for (const { id, sorted } of [
  { id: "wins", sorted: mostWins },
  { id: "matches", sorted: mostMatches },
  { id: "win-rate", sorted: bestRates },
]) {
  test(`${id}: a line opens the same matches on the player's page, and Back returns to the tab`, async ({ page }) => {
    await page.goto(`years?year=${older.year}&show=women&list=${id}`);
    const [row] = sorted(older.women.players);
    if (!row) throw new Error("no line");
    await page.locator(".board-women li a").first().click();
    await expect(page.getByRole("heading", { level: 1 })).toContainText(nameOf(row.player));
    await expect(page.locator(".pl-matches h2")).toHaveText(new RegExp(`^${row.matches} of \\d+ rated matches$`));
    await expect(page.locator(".m-facts")).toContainText(recordText(row));
    await page.goBack();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(`Best of ${older.year}`);
    await expect(page.locator(".board-women li .flag-name").first()).toHaveText(nameOf(row.player));
  });
}

test("a title line opens its finals, with links to the event, the opponent and all finals", async ({ page }) => {
  await page.goto(`years?year=${older.year}&show=men`);
  const best = older.men.titles[0];
  const newest = best?.won[0];
  if (!best || !newest) throw new Error("no title");
  const line = page.locator(".board-men li").first();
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

test("Fallers: the biggest drop first, with a minus sign, for the men and the women", async ({ page }) => {
  await page.goto(`years?year=${older.year}`);
  await listTab(page, "Fallers").click();
  await expect(page).toHaveURL(/list=fallers/);
  for (const gender of ["men", "women"] as const) {
    const drops = biggestDrops(ratedOnly(older[gender].players), BEFORE_AND_AFTER);
    const lines = page.locator(`.board-${gender} li`);
    await expect(page.locator(`.board-${gender} .count`)).toContainText(`${drops.length} players`);
    await expect(lines.locator(".flag-name")).toHaveText(drops.slice(0, 50).map(({ player }) => nameOf(player)));
    const [worst] = drops;
    if (!worst) throw new Error("nobody fell");
    const points = Math.round(worst.before) - Math.round(worst.after);
    await expect(lines.first().locator("strong")).toHaveText(`−${formatWhole(points)}`);
  }
});

test("the first year says why there are no rises", async ({ page }) => {
  const oldest = data.years.at(-1) as YearData;
  test.skip(biggestRises(ratedOnly(oldest.men.players), BEFORE_AND_AFTER).length > 0, "Somebody has a rise.");
  await page.goto(`years?year=${oldest.year}&show=men&list=risers`);
  await expect(page.locator(".board-men")).toContainText(`The ratings start in ${oldest.year}`);
});

test("nothing is cut or too wide, with every line open", async ({ page, isMobile }) => {
  for (const width of isMobile ? [320, 360, 412] : [768, 1024, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto(`years?year=${older.year}`);
    await expect(page.locator("summary").first()).toBeVisible();
    const wrong = await page.evaluate(() => {
      for (const line of document.querySelectorAll("details")) line.open = true;
      const cut = [...document.querySelectorAll(".board li, .board li *")]
        .filter((part) => part.clientWidth > 0 && part.scrollWidth > part.clientWidth + 9) // A line's touch area is 8px wider.
        .map((part) => `${part.className}: ${part.textContent}`);
      return { cut, wide: document.documentElement.scrollWidth > document.documentElement.clientWidth };
    });
    expect(wrong, `at ${width}px`).toEqual({ cut: [], wide: false });
  }
});
