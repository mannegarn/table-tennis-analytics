// The tabs, "Show 10 / 20 / 50 / All" and the place of everything around the lists, on every page
// that has them (src/components/list-tabs.ts).

import type { EventData, RecordsData } from "@/data/types";
import { events, expect, listTab, readData, showTop, smash, test } from "./site";

/** A team event with a final but without one winner has the most tabs of all events. */
const teams = events.find(({ event_sk, men }) => {
  if (men < 20) return false;
  const { titles, men: matches } = readData<EventData>(`events/${event_sk}.json`);
  return !titles.men && !titles.women && matches.some((match) => match.includes("SF"));
}) as (typeof events)[number];
const TABBED = ["records", "years", "recent", "best", "finals", "h2h", `event?id=${smash.event_sk}`];
const LONG = ["countries", "leagues", "events"];
const address = (path: string, query: string): string => `${path}${path.includes("?") ? "&" : "?"}${query}`;

for (const path of [...TABBED, ...LONG]) {
  test(`${path}: what stands around the lists is in the middle, also with one list`, async ({ page, isMobile }) => {
    for (const show of isMobile ? ["men"] : ["both", "men", "women"]) {
      await page.goto(address(path, `show=${show}`));
      await expect(page.locator(".board").first()).toBeVisible();
      const { middle, off } = await page.evaluate(() => {
        const middleOf = (part: Element): number => {
          const { left, width } = part.getBoundingClientRect();
          return left + width / 2;
        };
        const page = middleOf(document.querySelector(".list-tabs") as Element);
        const parts = ".list-tabs-row .seg, .list-intro, .list-tools, .more-btn, .list-hints, .board:not(.is-back)";
        const seen = [...document.querySelectorAll(parts)].filter((part) => part.getBoundingClientRect().height > 0);
        const boards = seen.filter((part) => part.matches(".board"));
        // Two lists are in the middle together.
        const single = boards.length > 1 ? seen.filter((part) => !boards.includes(part)) : seen;
        return {
          middle: single.length,
          off: single.filter((part) => Math.abs(middleOf(part) - page) > 1).map((part) => part.className),
        };
      });
      expect(middle, show).toBeGreaterThan(0);
      expect(off, show).toEqual([]);
    }
  });
}

const womenOnly = events.find((e) => e.women > 40 && e.men === 0) as (typeof events)[number];
for (const path of [...TABBED, `event?id=${teams.event_sk}`, `event?id=${womenOnly.event_sk}`]) {
  test(`${path}: behind every tab all lines are in line, and no word is cut in two`, async ({ page, isMobile }) => {
    if (isMobile) await page.setViewportSize({ width: 360, height: 780 });
    await page.goto(path);
    const tabs = page.getByRole("group", { name: "Lists on this page" }).getByRole("button");
    await expect(tabs.first()).toBeVisible();
    for (const tab of await tabs.all()) {
      await tab.click();
      await expect(page.locator(".board").first()).toBeVisible();
      const wrong = await page.evaluate(() =>
        [...document.querySelectorAll(".board:not(.is-back) .rows")].flatMap((list) => {
          const lines = [...list.children];
          const left = (line: Element, part: string): number =>
            Math.round(line.querySelector(part)?.getBoundingClientRect().left ?? 0);
          // The first three have a ball for a place. That must not move the photo or the name.
          const uneven = [".avatar, .pair-photos", ".flag-name"].filter(
            (part) => new Set(lines.map((line) => left(line, part))).size > 1,
          );
          const split = [...list.querySelectorAll(".flag-name > span")].flatMap((name) => {
            const text = name.firstChild;
            if (!(text instanceof Text)) return [];
            return [...text.data.matchAll(/[^\s-]+/g)].flatMap(({ 0: word, index }) => {
              const range = document.createRange();
              range.setStart(text, index);
              range.setEnd(text, index + word.length);
              return new Set([...range.getClientRects()].map((r) => Math.round(r.top))).size > 1 ? [word] : [];
            });
          });
          return [...uneven, ...split];
        }),
      );
      expect(wrong, (await tab.textContent()) ?? "").toEqual([]);
    }
  });
}

test("all tabs of a page fit on a phone", async ({ page, isMobile }) => {
  test.skip(!isMobile, "A computer has room.");
  for (const width of [412, 390, 360]) {
    await page.setViewportSize({ width, height: 780 });
    for (const path of [...TABBED, "best?list=serving", `event?id=${teams.event_sk}`]) {
      await page.goto(path);
      const row = page.locator(".list-tabs-row");
      await expect(row.getByRole("button").first()).toBeVisible();
      const hidden = await row.evaluate((node) => node.scrollWidth - node.clientWidth);
      expect(hidden, `${path} at ${width}px`).toBeLessThanOrEqual(0);
    }
  }
});

test("a tab and the number of lines are in the address, and Back finds the tab and the place again", async ({
  page,
}) => {
  await page.goto("records?show=men");
  await expect(showTop(page, "10")).toBeHidden(); // Number one is not a list to make longer.
  await listTab(page, "Upsets").click();
  const lines = page.locator(".board-men li");
  await expect(lines).toHaveCount(10);
  await page.getByRole("button", { name: "Show 20" }).click();
  await expect(lines).toHaveCount(20);
  await expect(showTop(page, "20")).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".board-men .count")).toContainText(/^Top 20 of \d+ upsets/);
  await expect(page).toHaveURL(/list=upsets/);
  await expect(page).toHaveURL(/top=20/);

  await lines.nth(17).scrollIntoViewIfNeeded();
  const place = await page.evaluate(() => Math.round(scrollY));
  await lines.nth(17).getByRole("link").click();
  await expect(page.locator(".card")).toHaveCount(2);
  await page.goBack();
  await expect(lines).toHaveCount(20);
  await expect.poll(() => page.evaluate(() => Math.round(scrollY))).toBe(place);

  // The same number for the next list, and one that is shorter shows all it has.
  await listTab(page, "Streaks").click();
  await expect(lines).toHaveCount(20);
  await listTab(page, "Number one").click();
  await expect(page).not.toHaveURL(/list=/);
});

test("an address with a tab that is not there opens the first one", async ({ page }) => {
  await page.goto("finals?list=nothing&top=7");
  await expect(listTab(page, "Most won")).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".board-men li")).toHaveCount(10);
});

test("an open line below the fold stays open and in place when more lines come", async ({ page }) => {
  await page.goto("records?list=titles&show=men");
  const line = page.locator(".board-men .open-line").nth(8);
  await line.locator("summary").click();
  await showTop(page, "50").click();
  await expect(page.locator(".board-men .open-line")).not.toHaveCount(10);
  await expect(line).toHaveAttribute("open");
});

test("the order of a list turns round, with its places, and goes along to the next tab", async ({ page }) => {
  const upsets = readData<RecordsData>("records.json").men.upsets;
  await page.goto("records?list=upsets&show=men");
  const names = page.locator(".board-men .fact-who .flag-name");
  await expect(names).toHaveText(upsets.slice(0, 10).map(({ winner }) => winner.name));
  await page.getByRole("button", { name: "Biggest upset first" }).click();
  await expect(names).toHaveText(
    upsets
      .slice(-10)
      .reverse()
      .map(({ winner }) => winner.name),
  );
  await expect(page.locator(".board-men .rank").first()).toHaveText(String(upsets.length));
  await expect(page.locator(".board-men .count")).toHaveText(/^Last 10 of \d+ upsets.*smallest upset first$/);
  await listTab(page, "Streaks").click();
  await page.reload();
  await expect(page.getByRole("button", { name: "Shortest streak first" })).toBeVisible();
  await page.getByRole("button", { name: "Shortest streak first" }).click();
  await expect(page).not.toHaveURL(/dir=/);
  // Number one is no list, and Events has a button of its own.
  await listTab(page, "Number one").click();
  await expect(page.locator(".list-tabs .order-btn")).toBeHidden();
  await page.goto("events");
  await expect(page.locator(".board").first()).toBeVisible();
  await expect(page.locator(".order-btn").filter({ visible: true })).toHaveCount(1);
});

test("unlikely titles: all, only WTT or only the major ones", async ({ page }) => {
  const { titles } = readData<RecordsData>("records.json").men;
  const counts = {
    all: titles.length,
    wtt: titles.filter((t) => t.wtt).length,
    major: titles.filter((t) => t.major).length,
  };
  expect(counts.major).toBeLessThan(counts.wtt);
  const count = page.locator(".board-men .count");
  const choice = page.getByRole("group", { name: "Which titles" });
  await page.goto("records?list=titles&show=men");
  await expect(count).toContainText(`of ${counts.all} titles`);
  await choice.getByRole("button", { name: "WTT only" }).click();
  await expect(count).toContainText(`of ${counts.wtt} titles`);
  await choice.getByRole("button", { name: "Major titles" }).click();
  await expect(count).toContainText(`of ${counts.major} titles`);
  await page.reload();
  await expect(count).toContainText(`of ${counts.major} titles`);
  await expect(choice.getByRole("button", { name: "Major titles" })).toHaveAttribute("aria-pressed", "true");
});
