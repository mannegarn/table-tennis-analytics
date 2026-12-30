// The "Events" page: every event and league season of the men and of the women.

import type { Locator, Page } from "@playwright/test";
import { listEvents } from "@/stats/events-view";
import { COMING_LEAGUES } from "@/stats/leagues";
import { events, expect, loadLines, test, turnButton } from "./site";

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
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Events");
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
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Events");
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
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Events");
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

test("the search box and the menu beside it look alike, on the page and in the window on About", async ({ page }) => {
  const looks = async (inside: Locator): Promise<void> => {
    const styles = await inside.locator(".event-search, .choice-menu").evaluateAll((fields) =>
      fields.map((field) => {
        const { minHeight, borderRadius, backgroundColor, fontSize } = getComputedStyle(field);
        return { minHeight, borderRadius, backgroundColor, fontSize };
      }),
    );
    expect(styles).toHaveLength(2);
    expect(styles[0]).toEqual(styles[1]);
    expect(styles[0]?.minHeight).toBe("44px");
  };
  await page.goto("events");
  await expect(page.locator(".event-search")).toBeVisible();
  await looks(page.locator("main"));
  await page.goto("coverage");
  await page
    .getByRole("button", { name: /: WTT \+ ITTF$/ })
    .first()
    .click();
  const window = page.getByRole("dialog");
  await expect(window.locator(".event-search")).toBeVisible();
  await looks(window);
});
