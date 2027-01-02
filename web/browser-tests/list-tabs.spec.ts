// The tabs, the headings and the place of everything around the lists, on every page
// that has them (src/components/list-tabs.ts).

import type { EventData, RecordsData } from "@/data/types";
import { events, expect, listTab, loadLines, readData, smash, test, turnButton } from "./site";

/** A team event with a final but without one winner has the most tabs of all events. */
const teams = events.find(({ event_sk, men }) => {
  if (men < 20) return false;
  const { titles, men: matches } = readData<EventData>(`events/${event_sk}.json`);
  return !titles.men && !titles.women && matches.some((match) => match.includes("SF"));
}) as (typeof events)[number];
/** With the tabs of one tournament series. */
const SERIES = "events?league=WTT+%2B+ITTF&in=WTT+Champions";
const TABBED = ["records", "years", "recent", "best", "finals", "h2h", SERIES, `event?id=${smash.event_sk}`];
const LONG = ["countries", "leagues", "events", "consistency"];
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
        const parts = ".list-tabs-row .seg, .list-intro, .list-tools, .board:not(.is-back)";
        const seen = [...document.querySelectorAll(parts)].filter((part) => part.getBoundingClientRect().height > 0);
        const boards = seen.filter((part) => part.matches(".board"));
        // Two lists are in the middle together.
        const single = boards.length > 1 ? seen.filter((part) => !boards.includes(part)) : seen;
        return {
          middle: single.length,
          off: single.filter((part) => Math.abs(middleOf(part) - page) > 1).map((part) => part.className),
        };
      });
      // Two long lists have nothing around them.
      expect(middle, show).toBeGreaterThan(show === "both" && LONG.includes(path) ? -1 : 0);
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
          // Up to 14 letters: RAKOTOARIMANANA does not fit beside a medal and a percentage.
          const split = [...list.querySelectorAll(".flag-name > span")].flatMap((name) => {
            const text = name.firstChild;
            if (!(text instanceof Text)) return [];
            return [...text.data.matchAll(/[^\s-]{1,14}(?![^\s-])/g)].flatMap(({ 0: word, index }) => {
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
  test.slow(); // It opens nine pages at four widths.
  for (const width of [412, 390, 375, 360]) {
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

test("a tab is in the address, more lines come as you scroll, and Back finds the place again", async ({ page }) => {
  await page.goto("records?show=men");
  await listTab(page, "Upsets").click();
  await expect(page).toHaveURL(/list=upsets/);
  const all = readData<RecordsData>("records.json").men.upsets.length;
  const lines = page.locator(".board-men li");
  await expect(lines).toHaveCount(Math.min(all, 50));
  await expect(page.locator(".board-men .count")).toContainText(`${all} upsets`);
  await loadLines(page, lines, all);
  await lines.nth(70).scrollIntoViewIfNeeded();
  const place = await page.evaluate(() => Math.round(scrollY));
  await lines.nth(70).getByRole("link").click();
  await expect(page.locator(".card")).toHaveCount(2);
  await page.goBack();
  await expect(lines).toHaveCount(all);
  await expect.poll(() => page.evaluate(() => Math.round(scrollY))).toBe(place);
  await listTab(page, "Number one").click();
  await expect(page).not.toHaveURL(/list=/);
});

const FIRST = ["countries", "leagues", "consistency", "years", "recent", "best", "finals", "events", "h2h", SERIES];
for (const path of [...FIRST, "records?list=titles", "records?list=upsets", "records?list=streaks"]) {
  test(`${path}: the first line is on the first screen of a small phone`, async ({ page, isMobile }) => {
    test.skip(!isMobile, "Only on a phone.");
    await page.setViewportSize({ width: 390, height: 664 });
    await page.goto(path);
    await expect(page.locator(".board-men .rows > li").first()).toBeInViewport({ ratio: 1 });
  });
}

test("the small print opens from the heading, and closes with a tap beside it", async ({ page }) => {
  await page.goto("finals?show=men");
  const print = page.locator(".list-info");
  await expect(print).toBeHidden();
  await page.locator(".board-men").getByRole("button", { name: "About this list" }).click();
  await expect(print).toContainText("Open a player to see their finals.");
  await page.mouse.click(5, 300);
  await expect(print).toBeHidden();
  // Another tab has its own.
  await listTab(page, "Newest").click();
  await page.locator(".board-men").getByRole("button", { name: "About this list" }).click();
  await expect(print).toContainText("Open a final to compare the two players.");
  await page.keyboard.press("Escape");
  await expect(print).toBeHidden();
});

test("far down a list, turning it round goes back to its start", async ({ page }) => {
  await page.goto("h2h?show=men");
  const lines = page.locator(".board-men .row");
  await loadLines(page, lines, 100);
  await turnButton(page).click();
  await expect(lines.first()).toBeInViewport();
  await expect(page.locator(".board-men .count")).toContainText("fewest matches first");
});

test("an address with a tab that is not there opens the first one", async ({ page }) => {
  await page.goto("finals?list=nothing");
  await expect(listTab(page, "Most won")).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".board-men li")).toHaveCount(50);
});

test("an open line stays open and in place when more lines come", async ({ page }) => {
  await page.goto("records?list=titles&show=men");
  const lines = page.locator(".board-men .open-line");
  await lines.nth(8).locator("summary").click();
  await loadLines(page, lines, 60);
  await expect(lines.nth(8)).toHaveAttribute("open");
});

test("the order of a list turns round, with its places, and goes along to the next tab", async ({ page }) => {
  const upsets = readData<RecordsData>("records.json").men.upsets.map(({ winner }) => winner.name);
  await page.goto("records?list=upsets&show=men");
  const names = page.locator(".board-men .fact-who .flag-name");
  await expect(names).toHaveText(upsets.slice(0, 50));
  await expect(turnButton(page)).toHaveText("biggest upset first");
  await turnButton(page).click();
  await expect(names).toHaveText([...upsets].reverse().slice(0, 50));
  await expect(page.locator(".board-men .rank").first()).toHaveText(String(upsets.length));
  await expect(turnButton(page)).toHaveText("smallest upset first");
  await listTab(page, "Streaks").click();
  await page.reload();
  await expect(turnButton(page)).toHaveText("shortest streak first");
  await turnButton(page).click();
  await expect(page).not.toHaveURL(/dir=/);
  // Number one is no list.
  await listTab(page, "Number one").click();
  await expect(page.locator(".list-tabs .order-btn").filter({ visible: true })).toHaveCount(0);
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
  await expect(count).toContainText(`${counts.all} titles`);
  await choice.getByRole("button", { name: "WTT only" }).click();
  await expect(count).toContainText(`${counts.wtt} titles`);
  await choice.getByRole("button", { name: "Major titles" }).click();
  await expect(count).toContainText(`${counts.major} titles`);
  await page.reload();
  await expect(count).toContainText(`${counts.major} titles`);
  await expect(choice.getByRole("button", { name: "Major titles" })).toHaveAttribute("aria-pressed", "true");
});
