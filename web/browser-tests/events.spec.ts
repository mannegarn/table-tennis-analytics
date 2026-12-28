// The "Events" page: every event and league season.

import { COMING_LEAGUES } from "@/stats/leagues";
import { events, expect, scrollTable, tablePlace, test } from "./site";

test("a search is kept in the address and after a reload", async ({ page }) => {
  await page.goto("events");
  await page.getByRole("searchbox").fill("Bundesliga 2024");
  await expect(page).toHaveURL(/q=Bundesliga\+2024/);
  const summary = page.locator(".event-summary");
  await expect(summary).toContainText("found, with");
  const before = await summary.textContent();
  await page.reload();
  await expect(summary).toHaveText(before ?? "");
});

test("the list loads more rows as you scroll and resets on search", async ({ page }) => {
  await page.goto("events");
  const box = page.locator(".event-table .scroll-box");
  const rows = box.locator("tbody tr");
  await expect(rows).toHaveCount(40);
  await expect(box.locator(".scroll-sentinel")).toHaveCount(1);
  await scrollTable(box, "end");
  await expect.poll(() => rows.count()).toBeGreaterThan(40);
  await page.getByRole("searchbox").fill("KTTP");
  await expect(rows).toHaveCount(7);
  await expect(box.locator(".scroll-sentinel")).toHaveCount(0);
});

test("what is still on comes first, but not from first to last", async ({ page }) => {
  await page.goto("events");
  const rows = page.locator(".event-table tbody tr");
  await expect(rows).toHaveCount(40);
  const isOn = await rows.evaluateAll((all) => all.map((row) => row.textContent?.includes("In progress") ?? false));
  const count = isOn.filter(Boolean).length;
  expect(count).toBeGreaterThan(0);
  expect(isOn.lastIndexOf(true)).toBe(count - 1);
  await page.getByRole("button", { name: "Newest first" }).click();
  await expect(rows.first()).toContainText(events.map((e) => e.start.slice(0, 4)).sort()[0] ?? "");
});

test("a league still to come is not in the menu", async ({ page }) => {
  await page.goto("events");
  const choices = page.getByLabel("Competition").locator(":is(option, optgroup)");
  await expect(choices.first()).toBeAttached();
  for (const { name } of COMING_LEAGUES) await expect(choices.filter({ hasText: name })).toHaveCount(0);
});

test("the old addresses on About open this page with the same choice", async ({ page }) => {
  await page.goto("about?league=Bundesliga&in=German+Cup#events");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Events");
  await expect(page).toHaveURL(/\/events\?league=Bundesliga&in=German\+Cup$/);
  await expect(page.getByLabel("Competition").locator("option:checked")).toHaveText("German Cup");
  await page.goto("about#events");
  await expect(page).toHaveURL(/\/events$/);
  await page.goto("about?q=2024");
  await expect(page.getByRole("searchbox")).toHaveValue("2024");
  // Other parts of About stay on About.
  await page.goto("about#covered");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("About PingPongStats");
});

test("Both, men or women filters the list, and Both is there at every width", async ({ page }) => {
  await page.goto("events");
  const button = (name: string) => page.locator(".show-toggle").getByRole("button", { name, exact: true });
  const summary = page.locator(".event-summary");
  await expect(button("Both")).toBeVisible();
  await expect(button("Both")).toHaveAttribute("aria-pressed", "true");
  await expect(summary).toContainText(" found, with ");
  const all = await summary.textContent();
  await button("Women").click();
  await expect(page).toHaveURL(/events\?show=women$/);
  await expect(summary).not.toHaveText(all ?? "");
  await scrollTable(page.locator(".event-table .scroll-box"), 2000);
  const none = page.locator(".event-table tbody tr td:nth-child(5)").filter({ hasText: /^(–|0)?$/ });
  await expect(none).toHaveCount(0);

  // Another page goes on with the women, but a link to one league or to all events shows everything.
  await page.goto("leagues");
  await expect(button("Women")).toHaveAttribute("aria-pressed", "true");
  await page.locator('main .board-women a[href*="events?league="]').first().click();
  await expect(button("Both")).toHaveAttribute("aria-pressed", "true");
  await page.goto("about");
  await page.getByRole("link", { name: "All events and league seasons" }).click();
  await expect(button("Both")).toHaveAttribute("aria-pressed", "true");
  await expect(summary).toHaveText(all ?? "");
  // The tab has no choice in its address.
  await page.goto("events");
  await expect(button("Women")).toHaveAttribute("aria-pressed", "true");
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
  await page.goto("events");
  const box = page.locator(".event-table .scroll-box");
  await box.scrollIntoViewIfNeeded();
  // Far enough that the first rows alone could not hold it.
  await scrollTable(box, "end");
  await expect.poll(() => box.locator("tbody tr").count()).toBeGreaterThan(40);
  await scrollTable(box, 3500);
  const scrolled = await tablePlace(box);
  const link = await box.evaluateHandle((el) => {
    // Below the top bar, or below the headings in the box.
    const top = Math.max(el.getBoundingClientRect().top, 140) + 60;
    return [...el.querySelectorAll("tbody a")].find((a) => a.getBoundingClientRect().top > top);
  });
  await link.asElement()?.click();
  await expect(page.locator(".hero-tile").first()).toBeVisible();
  await page.goBack();
  await expect.poll(() => tablePlace(box)).toEqual(scrolled);
});

test("another width of the window keeps your place in the list", async ({ page }) => {
  await page.setViewportSize({ width: 1100, height: 800 });
  await page.goto("events");
  const box = page.locator(".event-list .scroll-box");
  await box.evaluate((node) => node.scrollTo(0, 900));
  await page.setViewportSize({ width: 900, height: 800 });
  await page.waitForTimeout(200);
  expect(await box.evaluate((node) => node.scrollTop)).toBeGreaterThan(500);
});

test("on a phone the list scrolls with the page, and elsewhere in its own box", async ({ page, isMobile }) => {
  await page.goto("events");
  const box = page.locator(".event-table .scroll-box");
  await expect(box.locator("tbody tr")).toHaveCount(40);
  await expect(box).toHaveCSS("overflow-y", isMobile ? "visible" : "auto");
  if (!isMobile) return;
  // On its side too, where a box would leave no room beside it.
  await page.setViewportSize({ width: 844, height: 390 });
  await expect(box).toHaveCSS("overflow-y", "visible");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});
