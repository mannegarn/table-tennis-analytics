// The pane that About opens (on the left on a phone, a drop-down on a computer), and the same menu beside the pages of About on a wide screen.

import type { Page } from "@playwright/test";
import type { AboutData } from "@/data/types";
import { formatDate } from "@/lib/format";
import { aboutMenu, expect, menuButton, openAbout, readData, test, topBar } from "./site";

const { latest_match_date: lastMatch } = readData<AboutData>("about.json");
const { snapshot } = readData<{ snapshot: { last_collected_at_utc: string } }>("leaderboard.json");

/** The arrow is drawn pointing down, and turned with CSS. */
const arrowPoints = (page: Page): Promise<string> =>
  menuButton(page)
    .locator(".nav-chevron")
    .evaluate((arrow) => {
      const { a, b } = new DOMMatrix(getComputedStyle(arrow).transform);
      if (Math.abs(b) > 0.5) return b < 0 ? "right" : "left";
      return a > 0 ? "down" : "up";
    });

test("About opens a pane below the bar, over the page, and nothing moves", async ({ page, isMobile }) => {
  const [closed, open] = isMobile ? ["right", "left"] : ["down", "up"];
  for (const path of ["", "records"]) {
    await page.goto(path);
    const title = page.getByRole("heading", { level: 1 });
    await expect(title).toBeVisible();
    // Also further down, where the first row of the bar has scrolled away on a phone.
    for (const y of [0, 300]) {
      await page.evaluate((top) => scrollTo(0, top), y);
      const before = await title.boundingBox();
      await expect(aboutMenu(page)).toHaveCount(0);
      await menuButton(page).click();
      await expect.poll(() => arrowPoints(page)).toBe(open);
      const pane = await aboutMenu(page).boundingBox();
      const bar = await page.locator(".topbar").boundingBox();
      if (!pane || !bar) throw new Error("A part is missing");
      // On a phone at the edge of the screen. On a computer below the name, with a little room, like the other menus.
      const logo = await page.locator(".brand-ball i").boundingBox();
      expect(pane.x).toBeCloseTo(isMobile ? 0 : (logo?.x ?? -1), 0);
      expect(pane.y).toBeCloseTo(bar.y + bar.height + (isMobile ? 0 : 8), 0);
      expect(await title.boundingBox()).toEqual(before);
      await menuButton(page).click(); // A second click closes it.
      await expect(aboutMenu(page)).toHaveCount(0);
      await expect.poll(() => arrowPoints(page)).toBe(closed);
    }
  }
});

test("a tap beside the pane and Escape close it", async ({ page }) => {
  await page.goto("countries");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  const address = page.url();
  await openAbout(page);
  // On what can be pressed below it, too: it must not get the tap. On a phone, the other list is at the edge.
  const { width, height } = page.viewportSize() ?? { width: 0, height: 0 };
  const below = await page.locator(".board-women li a").first().boundingBox();
  if (!below) throw new Error("No line");
  await page.mouse.click(Math.min(below.x + 30, width - 10), Math.min(below.y + 10, height - 10));
  await expect(aboutMenu(page)).toHaveCount(0);
  expect(page.url()).toBe(address);
  await openAbout(page);
  await page.keyboard.press("Escape");
  await expect(aboutMenu(page)).toHaveCount(0);
});

test("the pane says how new the data is", async ({ page }) => {
  await page.goto("");
  await openAbout(page);
  await expect(aboutMenu(page).locator("dt")).toHaveText(["Data updated", "Last match"]);
  await expect(aboutMenu(page).locator("dd")).toHaveText([
    formatDate(snapshot.last_collected_at_utc.slice(0, 10)),
    formatDate(lastMatch),
  ]);
});

test("it works with the keyboard, right after About", async ({ page, isMobile }) => {
  test.skip(isMobile, "A phone has no keyboard.");
  await page.goto("records");
  await menuButton(page).focus();
  await page.keyboard.press("Enter");
  await page.keyboard.press("Tab");
  await expect(aboutMenu(page).getByRole("link", { name: "Project" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(menuButton(page)).toBeFocused();
});

test("Back finds the page without the pane", async ({ page }) => {
  await page.goto("years");
  await openAbout(page);
  await aboutMenu(page).getByRole("link", { name: "Data" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("What is covered");
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(/^Best of /);
  await expect(aboutMenu(page)).toHaveCount(0);
});

test("on a wide screen the pages of About have the menu beside them, and it stays", async ({ page, isMobile }) => {
  test.skip(isMobile, "A phone is not wide.");
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("coverage");
  await expect(page.locator(".covered-table")).toBeVisible();
  await expect(topBar(page).getByRole("button", { name: "About" })).toBeHidden();
  const overlap = async (): Promise<number> => {
    const menu = await aboutMenu(page).boundingBox();
    const text = await page.locator(".covered-table").boundingBox();
    return (menu?.x ?? 0) + (menu?.width ?? 0) - (text?.x ?? 0);
  };
  expect(await overlap()).toBeLessThan(0);
  await page.evaluate(() => scrollTo(0, document.body.scrollHeight));
  await expect(aboutMenu(page)).toBeInViewport({ ratio: 1 });
  await topBar(page).getByRole("link", { name: "About" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("About PingPongStats");
  await page.setViewportSize({ width: 1279, height: 800 });
  await expect(aboutMenu(page)).toHaveCount(0);
  await openAbout(page);
  await expect(aboutMenu(page)).toHaveCount(1);
});

test("nothing on the pages of About is too wide", async ({ page, isMobile }) => {
  for (const width of isMobile ? [320, 360, 412] : [768, 1000, 1100, 1279, 1280, 1440]) {
    await page.setViewportSize({ width, height: 800 });
    for (const path of ["about", "how-it-works", "coverage"]) {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      const cut = await page.evaluate(() => {
        const edge = document.documentElement.clientWidth;
        // On phones the headings of the table are only there for screen readers.
        const parts = [...document.querySelectorAll("main *")].filter((part) => !part.closest("[hidden], thead"));
        const wide = parts.filter((part) => part.getBoundingClientRect().right > edge);
        const table = document.querySelector(".covered-table");
        return [
          ...wide.map((part) => part.className),
          ...(table && table.scrollWidth > table.clientWidth ? ["table"] : []),
        ];
      });
      expect(cut, `${path} at ${width}px`).toEqual([]);
    }
  }
});
