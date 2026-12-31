// The "Events" page: every event and league season of the men and of the women.

import type { Page } from "@playwright/test";
import type { SeriesData } from "@/data/types";
import { listEvents } from "@/stats/events-view";
import { COMING_LEAGUES } from "@/stats/leagues";
import { events, expect, listTab, loadLines, readData, test, turnButton } from "./site";

const list = listEvents(events);
const rowsOf = (page: Page, gender: "men" | "women") => page.locator(`.board-${gender} .row`);
const button = (page: Page, name: string) => page.locator(".show-toggle").getByRole("button", { name, exact: true });

test("a search is kept in the address and after a reload", async ({ page }) => {
  await page.goto("events");
  await page.getByRole("searchbox").fill("Bundesliga 2024");
  await expect(page).toHaveURL(/q=Bundesliga\+2024/);
  const count = page.locator(".board-men .count");
  const all = list.filter(({ men }) => men > 0).length;
  await expect(count).toContainText(/^\d+ events? /);
  await expect(count).not.toContainText(`${all} `);
  const before = await count.textContent();
  await page.reload();
  await expect(count).toHaveText(before ?? "");
});

test("the men's and the women's list have their own events and numbers", async ({ page }) => {
  await page.goto("events");
  for (const gender of ["men", "women"] as const) {
    const played = list.filter((item) => item[gender] > 0);
    await expect(page.locator(`.board-${gender} .count`)).toContainText(`${played.length} events and seasons`);
    await expect(rowsOf(page, gender)).toHaveCount(50);
  }
  await page.getByRole("searchbox").fill("KTTP");
  const found = list.filter((item) => item.men > 0 && item.searchText.includes("kttp"));
  await expect(rowsOf(page, "men").locator(".ranked-value strong")).toHaveText(
    found.map(({ men }) => men.toLocaleString("en-US")),
  );
});

test("what is still on comes first, but not from first to last", async ({ page }) => {
  await page.goto("events");
  const rows = rowsOf(page, "men");
  await expect(rows).toHaveCount(50);
  const isOn = await rows.evaluateAll((all) => all.map((row) => row.textContent?.includes("In progress") ?? false));
  const count = isOn.filter(Boolean).length;
  expect(count).toBeGreaterThan(0);
  expect(isOn.lastIndexOf(true)).toBe(count - 1);
  await turnButton(page).click();
  await expect(rows.first()).toContainText(events.map((e) => e.start.slice(0, 4)).sort()[0] ?? "");
});

test("a league still to come is not in the menu", async ({ page }) => {
  await page.goto("events");
  const choices = page.getByLabel("Competition").locator(":is(option, optgroup)");
  await expect(choices.first()).toBeAttached();
  for (const { name } of COMING_LEAGUES) await expect(choices.filter({ hasText: name })).toHaveCount(0);
});

test("the old addresses on About open this page with the same choice", async ({ page }) => {
  await page.goto("about?league=German+competitions&in=German+Cup#events");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("German Cup");
  await expect(page).toHaveURL(/\/events\?league=German\+competitions&in=German\+Cup$/);
  await expect(page.getByLabel("Competition").locator("option:checked")).toHaveText("German Cup");
  await page.goto("about#events");
  await expect(page).toHaveURL(/\/events$/);
  await page.goto("about?q=2024");
  await expect(page.getByRole("searchbox")).toHaveValue("2024");
  // The other parts have pages of their own too.
  for (const [part, address] of [
    ["covered", /\/coverage#covered$/],
    ["accuracy", /\/how-it-works#accuracy$/],
    ["plus-minus", /\/how-it-works#plus-minus$/],
  ] as const) {
    await page.goto(`about#${part}`);
    await expect(page).toHaveURL(address);
    await expect(page.locator(`#${part}`)).toBeInViewport();
  }
});

test("the choice of men or women goes along, also to the events of one league", async ({ page }) => {
  await page.goto("events");
  await button(page, "Women").click();
  await expect(page).toHaveURL(/events\?show=women$/);
  await page.goto("leagues");
  await expect(button(page, "Women")).toHaveAttribute("aria-pressed", "true");
  await page.locator('main .board-women a[href*="events?league="]').first().click();
  await expect(page).toHaveURL(/events\?league=/);
  await expect(button(page, "Women")).toHaveAttribute("aria-pressed", "true");
  await expect(rowsOf(page, "women").first()).toBeVisible();
});

test("a league of only women: a phone starts with them, and the men's list says so", async ({ page, isMobile }) => {
  const played = (gender: "men" | "women") =>
    new Set(list.filter((item) => item[gender] > 0).map(({ league, competition }) => `${league}|${competition}`));
  const [men, women] = [played("men"), played("women")];
  const [league, competition] = ([...women].find((name) => !men.has(name)) ?? "").split("|");
  test.skip(!competition, "Every competition has men.");
  // Whatever was chosen before.
  await page.goto("events");
  await button(page, "Men").click();
  await page.goto(`events?${new URLSearchParams({ league: league ?? "", in: competition ?? "" })}`);
  await expect(button(page, isMobile ? "Women" : "Both")).toHaveAttribute("aria-pressed", "true");
  await expect(rowsOf(page, "women").first()).toBeVisible();
  await expect(page.locator(".board-men .row-none")).toHaveText(/^None for the men\. The women's list has \d+\.$/);
});

test("a search without a result says so", async ({ page }) => {
  await page.goto("events?q=no+such+event");
  await expect(page.locator(".board-men .row-none")).toHaveText("Nothing found. Try a city, country or year.");
  await expect(page.locator(".board .order-btn").filter({ visible: true })).toHaveCount(0);
});

test("a line on Leagues opens the events of that competition", async ({ page }) => {
  await page.goto("leagues");
  const link = page.locator('main a[href*="events?league="]').first();
  const name = new URL((await link.getAttribute("href")) ?? "", page.url()).searchParams.get("in") ?? "";
  await link.click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(name);
  await expect(page.getByLabel("Competition").locator("option:checked")).toContainText(name);
});

test("Back from an event keeps the place in the list", async ({ page }) => {
  await page.goto("events?show=men");
  const rows = rowsOf(page, "men");
  await loadLines(page, rows, 80);
  const count = await rows.count();
  // Far enough that the first rows alone could not hold it.
  await rows.nth(60).evaluate((row) => scrollTo(0, scrollY + row.getBoundingClientRect().top - 300));
  const place = await page.evaluate(() => Math.round(scrollY));
  await rows.nth(60).getByRole("link").click();
  await expect(page.locator(".hero-tile").first()).toBeVisible();
  await page.goBack();
  await expect.poll(() => rows.count()).toBeGreaterThanOrEqual(count);
  await expect.poll(() => page.evaluate(() => Math.round(scrollY))).toBe(place);
});

for (const width of [1440, 1019, 412, 320]) {
  test(`names and numbers fit at ${width}px`, async ({ page, isMobile }) => {
    test.skip(isMobile !== width < 600, "A phone has no scrollbar beside the page.");
    await page.setViewportSize({ width, height: 800 });
    await page.goto("events");
    await expect(rowsOf(page, "men").first()).toBeVisible();
    const names = await page.locator(".board-men .ranked-name").evaluateAll((all) =>
      all.map((name) => {
        const row = name.closest(".row") as HTMLElement;
        return name.getBoundingClientRect().width / row.getBoundingClientRect().width;
      }),
    );
    // A column that is too narrow puts one letter on each line.
    expect(Math.min(...names)).toBeGreaterThan(0.15);
    const heights = await rowsOf(page, "men").evaluateAll((all) =>
      all.map((row) => row.getBoundingClientRect().height),
    );
    expect(Math.max(...heights)).toBeLessThan(230);
  });
}

test("the search box and the menu beside it look alike in the window on About", async ({ page }) => {
  await page.goto("coverage");
  await page
    .getByRole("button", { name: /: WTT \+ ITTF$/ })
    .first()
    .click();
  const window = page.getByRole("dialog");
  await expect(window.locator(".event-search")).toBeVisible();
  const styles = await window.locator(".event-search, .choice-menu").evaluateAll((fields) =>
    fields.map((field) => {
      const { minHeight, borderRadius, backgroundColor, fontSize } = getComputedStyle(field);
      return { minHeight, borderRadius, backgroundColor, fontSize };
    }),
  );
  expect(styles).toHaveLength(2);
  expect(styles[0]).toEqual(styles[1]);
  expect(styles[0]?.minHeight).toBe("44px");
});

// ---------- The best players of a tournament series ----------

const SERIES = "WTT Champions";
const champions = readData<SeriesData>("series/wtt-champions.json");
const seriesPath = `events?${new URLSearchParams({ league: "WTT + ITTF", in: SERIES })}`;
const lines = (page: Page) => page.locator(".board-men .rows > li");

test("a series has its best players in tabs beside its events", async ({ page }) => {
  await page.goto(seriesPath);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(SERIES);
  await expect(page.locator(".list-tabs-row").getByRole("button")).toHaveText([
    "Events",
    "Titles",
    "Wins",
    "Win rate",
    "Appearances",
  ]);
  await listTab(page, "Titles").click();
  await expect(lines(page)).toHaveCount(Math.min(champions.men.titles.length, 50));
  const winner = champions.men.titles[0];
  const entered = champions.men.players.find(({ player }) => player === winner?.player)?.events;
  await expect(lines(page).first()).toContainText(`${winner?.finals} finals in ${entered} events`);
  await lines(page).first().locator("summary").click();
  await expect(lines(page).first().locator(".won-finals li")).toHaveCount(winner?.won.length ?? 0);
  await listTab(page, "Appearances").click();
  const most = Math.max(...champions.men.players.map((player) => player.events));
  await expect(lines(page).first().locator(".fact-value strong")).toHaveText(String(most));
  // The titles are here too.
  const winnerLine = lines(page).filter({ hasText: champions.players[winner?.player ?? ""]?.name ?? "" });
  await expect(winnerLine).toContainText(`${winner?.won.length} titles`);
  // The search is only for the events.
  await expect(page.getByRole("searchbox")).toHaveCount(0);
});

test("a line of a series opens the same number of matches", async ({ page }) => {
  await page.goto(`${seriesPath}&list=wins`);
  const best = champions.men.players[0];
  await expect(lines(page).first().locator(".fact-value strong")).toHaveText(String(best?.wins));
  await lines(page).first().getByRole("link").click();
  await expect(page.locator(".pl-matches h2")).toHaveText(new RegExp(`^${best?.matches} of \\d+ rated matches$`));
  await expect(page.getByRole("button", { name: `Remove ${SERIES}` })).toBeVisible();
});

test("the open tab stays with another series, and goes away with all competitions", async ({ page }) => {
  await page.goto(`${seriesPath}&list=wins`);
  const menu = page.getByLabel("Competition");
  await menu.selectOption({ label: "WTT Grand Smash" });
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("WTT Grand Smash");
  await expect(page).toHaveURL(/in=WTT\+Grand\+Smash&list=wins$/);
  const [best] = readData<SeriesData>("series/wtt-grand-smash.json").men.players;
  await expect(lines(page).first().locator(".fact-value strong")).toHaveText(String(best?.wins));
  await menu.selectOption({ label: "All competitions" });
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Events");
  await expect(page.locator(".list-tabs-row").getByRole("button")).toHaveCount(0);
  await expect(page).toHaveURL(/\/events$/);
});

test.describe("with a file that does not load", () => {
  test.use({ allowErrors: true });

  test("without the file of a series its events are still there, and you can try again", async ({ page }) => {
    await page.route("**/data/series/*.json*", (route) => route.abort());
    await page.goto(seriesPath);
    await expect(rowsOf(page, "men").first()).toBeVisible();
    await expect(page.getByRole("alert")).toContainText("Could not load the best players right now.");
    await page.unroute("**/data/series/*.json*");
    await page.getByRole("button", { name: "Try again" }).click();
    await expect(listTab(page, "Titles")).toBeVisible();
    await expect(page.getByRole("alert")).toHaveCount(0);
  });
});

test("a search keeps its focus and only looks in the chosen series", async ({ page }) => {
  await page.goto(seriesPath);
  const search = page.getByRole("searchbox");
  await search.pressSequentially("macao");
  await expect(search).toBeFocused();
  const found = list.filter((item) => item.competition === SERIES && item.men > 0 && item.searchText.includes("macao"));
  await expect(rowsOf(page, "men")).toHaveCount(found.length);
});

test("the competition menu fits a long name without overflowing on a phone", async ({ page, isMobile }) => {
  test.skip(!isMobile, "Only a phone is narrow enough to wrap the menu.");
  const longest = list.reduce((best, item) => (item.competition.length > best.competition.length ? item : best));
  const path = `events?${new URLSearchParams({ league: longest.league, in: longest.competition })}`;
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    await page.goto(path);
    const menu = page.getByLabel("Competition");
    await expect(menu).toBeVisible();
    const overflow = await menu.evaluate((el) => el.scrollWidth - el.clientWidth);
    expect(overflow, `${longest.competition} at ${width}px`).toBeLessThanOrEqual(0);
  }
});
