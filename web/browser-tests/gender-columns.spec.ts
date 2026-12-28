// One switch in the top bar for every men's and women's list on a page, and on the next pages.

import type { Page } from "@playwright/test";
import { expect, test } from "./site";

const button = (page: Page, name: string) => page.locator(".show-toggle").getByRole("button", { name, exact: true });
/** Records has four pairs of lists. */
const PAIRS = 4;
const allShow = async (page: Page, front: "men" | "women"): Promise<void> => {
  const back = front === "men" ? "women" : "men";
  await expect(page.locator(`.board-${back}.is-back`)).toHaveCount(PAIRS);
  await expect(page.locator(`.board-${front}.is-back`)).toHaveCount(0);
};
const topOf = (page: Page, selector: string): Promise<number> =>
  page.locator(selector).evaluate((e) => e.getBoundingClientRect().top);

test("Records: the bar, the button on a list and the keyboard move all lists together", async ({ page, isMobile }) => {
  await page.goto("records");
  await expect(button(page, "Both")).toBeVisible({ visible: !isMobile });
  await button(page, "Women").click();
  await allShow(page, "women");
  await expect(page).toHaveURL(/show=women/);

  const swap = page.locator("#upsets").getByRole("button", { name: "Show men" });
  await swap.focus();
  await page.keyboard.press("Enter");
  await allShow(page, "men");
  await expect(button(page, "Men")).toHaveAttribute("aria-pressed", "true");
  // The focus goes along to the button that brings you back.
  await expect(page.locator("#upsets").getByRole("button", { name: "Show women" })).toBeFocused();
  // Tab goes on in the list you see, and does not slide the others.
  await page.keyboard.press("Tab");
  await expect(page.locator("#upsets .board-men a").first()).toBeFocused();
  await allShow(page, "men");
});

test("Records: what you read stays where it is, also when the lists above it change", async ({ page }) => {
  await page.goto("records?show=men");
  await allShow(page, "men");
  // Make the men's list at the top much longer than the women's.
  await page.locator("#titles .board-men summary").first().click();
  const last = page.locator("#streaks");
  await last.evaluate((e) => scrollTo(0, scrollY + e.getBoundingClientRect().top - 250));
  await page.waitForTimeout(100); // The browser holds the place itself after a scroll.
  const before = await topOf(page, "#streaks");
  for (const name of ["Women", "Men", "Women"]) {
    await button(page, name).click();
    await allShow(page, name === "Men" ? "men" : "women");
    await expect.poll(async () => Math.abs((await topOf(page, "#streaks")) - before)).toBeLessThan(2);
  }
});

test.describe("with motion", () => {
  test.use({ contextOptions: { reducedMotion: "no-preference" } });

  test("Records: a swipe in one list takes the others along, and the page does not jump", async ({
    page,
    isMobile,
  }) => {
    test.skip(!isMobile, "Only with a finger.");
    await page.goto("records");
    await allShow(page, "men");
    await page.locator("#titles .board-men summary").first().click();
    await page.locator("#streaks").evaluate((e) => scrollTo(0, scrollY + e.getBoundingClientRect().top - 250));
    await page.waitForTimeout(100);
    const before = await topOf(page, "#streaks");
    const finger = await page.context().newCDPSession(page);
    const box = await page.locator("#streaks .board-men").boundingBox();
    if (!box) throw new Error("No list");
    const [x, y] = [box.x + box.width - 40, box.y + 90];
    await finger.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });
    for (let step = 1; step <= 10; step++) {
      await finger.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x: x - step * 20, y }] });
    }
    await finger.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    await allShow(page, "women");
    await expect(button(page, "Women")).toHaveAttribute("aria-pressed", "true");
    await expect.poll(async () => Math.abs((await topOf(page, "#streaks")) - before)).toBeLessThan(2);
  });
});

test("the choice goes along to other pages, an address with a choice wins, and Back shows what was there", async ({
  page,
  isMobile,
}) => {
  await page.goto("records");
  await button(page, "Women").click();
  for (const path of ["recent", "best", "finals", "countries", "leagues", ""]) {
    await page.goto(path);
    await expect(button(page, "Women"), path).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator(".board-men").first(), path).toHaveClass(/is-back/);
    await expect(page, path).toHaveURL(/show=women/);
  }
  await page.goto("finals?show=men");
  await expect(button(page, "Men")).toHaveAttribute("aria-pressed", "true");
  // That was the address, not a choice.
  await page.goto("recent");
  await expect(button(page, "Women")).toHaveAttribute("aria-pressed", "true");
  if (!isMobile) {
    await button(page, "Both").click();
    await page.goto("records");
    await expect(button(page, "Both")).toHaveAttribute("aria-pressed", "true");
    await page.goBack();
    await expect(button(page, "Both")).toHaveAttribute("aria-pressed", "true");
  }
  await page.goto("finals?show=men");
  await button(page, "Women").click();
  await page.goto("countries");
  await button(page, "Men").click();
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Finals");
  await expect(button(page, "Women")).toHaveAttribute("aria-pressed", "true");
});

test("on a narrow screen the men come first, and that is not a choice", async ({ page, isMobile }) => {
  test.skip(!isMobile, "A computer shows both.");
  await page.goto("records");
  await expect(button(page, "Men")).toHaveAttribute("aria-pressed", "true");
  await page.goto("events");
  await expect(button(page, "Both")).toHaveAttribute("aria-pressed", "true");
  expect(await page.evaluate(() => sessionStorage.getItem("pps-show"))).toBeNull();
});

test("without storage every page still works", async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(window, "sessionStorage", {
      get: () => {
        throw new DOMException("Blocked", "SecurityError");
      },
    });
  });
  await page.goto("records");
  await button(page, "Women").click();
  await allShow(page, "women");
});
