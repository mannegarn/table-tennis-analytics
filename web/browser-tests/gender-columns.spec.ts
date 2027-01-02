// One switch in the top bar for every men's and women's list on a page, and on the next pages.

import type { Page } from "@playwright/test";
import { expect, listTab, PAGES, test } from "./site";

const button = (page: Page, name: string) => page.locator(".show-toggle").getByRole("button", { name, exact: true });
const allShow = async (page: Page, front: "men" | "women"): Promise<void> => {
  const back = front === "men" ? "women" : "men";
  await expect(page.locator(`.board-${back}`)).toHaveClass(/is-back/);
  await expect(page.locator(`.board-${front}`)).not.toHaveClass(/is-back/);
};

test("Records: the bar, the button on a list and the keyboard slide the lists", async ({ page, isMobile }) => {
  await page.goto("records?list=upsets");
  await expect(button(page, "Both")).toBeVisible({ visible: !isMobile });
  await button(page, "Women").click();
  await allShow(page, "women");
  await expect(page).toHaveURL(/show=women/);

  await page.getByRole("button", { name: "Show men" }).focus();
  await page.keyboard.press("Enter");
  await allShow(page, "men");
  await expect(button(page, "Men")).toHaveAttribute("aria-pressed", "true");
  // The focus goes along to the button that brings you back.
  await expect(page.getByRole("button", { name: "Show women" })).toBeFocused();
  // Tab goes on in the list you see.
  await page.keyboard.press("Tab");
  await expect(page.locator(".board-men a").first()).toBeFocused();
  await allShow(page, "men");
});

test("Records: another tab keeps the women in front", async ({ page }) => {
  await page.goto("records?show=women");
  for (const name of ["Upsets", "Streaks", "Number one"]) {
    await listTab(page, name).click();
    await allShow(page, "women");
    await expect(page.locator(".board-women :is(a, summary)").first()).toBeInViewport();
  }
});

test.describe("with motion", () => {
  test.use({ contextOptions: { reducedMotion: "no-preference" } });

  for (const [name, steps] of [
    ["a soft flick", Array.from({ length: 6 }, () => [7, 0])],
    [
      "a thumb that starts a little downwards",
      [...Array.from({ length: 3 }, () => [5, 4]), ...Array.from({ length: 10 }, () => [9, 0])],
    ],
  ] as const) {
    test(`${name} is enough to change the list`, async ({ page, isMobile }) => {
      test.skip(!isMobile, "Only a finger swipes.");
      await page.goto("records");
      await expect(page.locator(".board-men")).toBeVisible();
      const finger = await page.context().newCDPSession(page);
      let [x, y] = [330, 600];
      // The time of each event is set here: on a busy computer the real one makes a slow drag of it.
      let timestamp = Date.now() / 1000;
      await finger.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }], timestamp });
      for (const [left = 0, down = 0] of steps) {
        x -= left;
        y += down;
        timestamp += 0.016;
        await finger.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x, y }], timestamp });
        await page.waitForTimeout(16);
      }
      timestamp += 0.016;
      await finger.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [], timestamp });
      await expect(page.locator(".board-men")).toHaveClass(/is-back/);
    });
  }

  test("Records: a swipe slides to the women, and the page does not jump", async ({ page, isMobile }) => {
    test.skip(!isMobile, "Only with a finger.");
    await page.goto("records?list=streaks");
    await allShow(page, "men");
    const list = page.locator(".board-men");
    await list.evaluate((e) => scrollTo(0, scrollY + e.getBoundingClientRect().top - 250));
    await page.waitForTimeout(100); // The browser holds the place itself after a scroll.
    const place = () => page.evaluate(() => Math.round(scrollY));
    const before = await place();
    const finger = await page.context().newCDPSession(page);
    const box = await list.boundingBox();
    if (!box) throw new Error("No list");
    const [x, y] = [box.x + box.width - 40, box.y + 90];
    await finger.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });
    for (let step = 1; step <= 10; step++) {
      await finger.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x: x - step * 20, y }] });
    }
    await finger.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    await allShow(page, "women");
    await expect(button(page, "Women")).toHaveAttribute("aria-pressed", "true");
    expect(await place()).toBe(before);
  });
});

test("the choice goes along to other pages, an address with a choice wins, and Back shows what was there", async ({
  page,
  isMobile,
}) => {
  await page.goto("records");
  await button(page, "Women").click();
  for (const path of [
    "recent",
    "years",
    "best",
    "finals",
    "events",
    "countries",
    "leagues",
    "consistency",
    "distributions",
    "",
  ]) {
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
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Winners");
  await expect(button(page, "Women")).toHaveAttribute("aria-pressed", "true");
});

test("on a narrow screen the men come first, and that is not a choice", async ({ page, isMobile }) => {
  test.skip(!isMobile, "A computer shows both.");
  await page.goto("records");
  await expect(button(page, "Men")).toHaveAttribute("aria-pressed", "true");
  await page.goto("events");
  await expect(button(page, "Men")).toHaveAttribute("aria-pressed", "true");
  expect(await page.evaluate(() => sessionStorage.getItem("pps-show"))).toBeNull();
});

/** What makes a heading of a list look as it does. */
const LOOK = ["font-size", "font-weight", "color", "padding", "background", "border-bottom", "position", "top"];

/** The tables of About > Data: the totals, the years and the leagues. A line has a number for both, and lists nobody. */
const COUNTS = ["Men", "Women", "Men", "Women", "Men's matches", "Women's matches"];

for (const theme of ["light", "dark"]) {
  test(`every men's and women's list on the site looks the same, in ${theme} mode`, async ({ page }) => {
    test.slow(); // It opens every page.
    await page.addInitScript((saved) => localStorage.setItem("pps-theme", saved), theme);
    const looks = new Map<string, string>();
    let pairs = 0;
    for (const { path, query = "", heading } of PAGES) {
      await page.goto(path + query);
      await expect(page.getByRole("heading", { level: 1 })).toHaveText(heading);
      const found = await page.evaluate((properties) => {
        const styleOf = (part: Element, own: string[]): string =>
          own.map((name) => `${name}: ${getComputedStyle(part).getPropertyValue(name)}`).join("; ");
        const words = [...document.querySelectorAll("main :is(h1, h2, h3, h4, h5, th)")];
        return {
          boards: document.querySelectorAll("main .boards").length,
          looks: [...document.querySelectorAll("main .board")].map((board) => {
            const [head, title] = [board.querySelector(".board-head"), board.querySelector(".board-head :is(h2, h3)")];
            if (!head || !title) return "no heading";
            const side = board.closest(".is-deck") ? "one list" : "two lists";
            return `${side} | ${styleOf(head, properties)} | ${styleOf(title, properties.slice(0, 3))}`;
          }),
          // Each pair can slide.
          still: [...document.querySelectorAll("main .boards")].filter((pair) => !pair.closest(".deck")).length,
          // A heading for the men or the women that is not on such a list.
          loose: words
            .filter((word) => /^(men|women)\b/i.test(word.textContent?.trim() ?? "") && !word.closest(".board-head"))
            .map((word) => word.textContent),
        };
      }, LOOK);
      pairs += found.boards;
      for (const look of found.looks) looks.set(look, path);
      expect(found.still, path).toBe(0);
      expect(found.loose, path).toEqual(path === "coverage" ? COUNTS : []);
    }
    expect(pairs).toBeGreaterThan(9);
    expect([...looks.keys()]).toHaveLength(1);
  });
}

for (const path of ["recent", "records"]) {
  test(`with one list, what stands under it can be clicked: ${path}`, async ({ page }) => {
    await page.goto(`${path}?show=men`);
    const under = page.locator("footer a").first();
    await under.scrollIntoViewIfNeeded();
    const covered = await under.evaluate((part) => {
      const { left, top, width, height } = part.getBoundingClientRect();
      const hit = (at: number): Element | null => document.elementFromPoint(left + width / 2, top + height * at);
      return [0.1, 0.5, 0.9].filter((at) => !part.contains(hit(at)));
    });
    expect(covered).toEqual([]);
  });
}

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
