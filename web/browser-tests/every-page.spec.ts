// What must be true on every page. A new page gets these tests by adding it to PAGES in site.ts.

import { aboutMenu, expect, openAbout, openMenu, PAGES, smallTabs, test, topBar } from "./site";

for (const { path, query = "", label, nav, tab, inPane, heading, data } of PAGES) {
  const name = label ?? tab ?? inPane ?? nav;
  for (const theme of ["dark", "light"]) {
    test(`${name} opens in ${theme} mode`, async ({ page }) => {
      await page.addInitScript((saved) => localStorage.setItem("pps-theme", saved), theme);
      await page.goto(path + query);
      await expect(page.getByRole("heading", { level: 1 })).toHaveText(heading);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      // A page about one thing has its name in the title.
      await expect(page).toHaveTitle(path === "" ? /^PingPongStats · / : / · PingPongStats$/);
      // Lit up in the bar and in the small tabs: this page, or the one it belongs to.
      const lit = topBar(page).locator("[aria-current]").filter({ visible: true });
      await expect(lit).toHaveAccessibleName(nav);
      // A drop-down or a pane is not the page itself.
      if (!inPane) await expect(lit).toHaveAttribute("aria-current", tab ? "true" : "page");
      const tabs = smallTabs(page);
      await expect(tabs).toHaveCount(tab ? 1 : 0);
      if (tab) {
        await expect(tabs.locator("[aria-current]")).toHaveText(tab);
        await expect(tabs.locator("[aria-current]")).toHaveAttribute("aria-current", query ? "true" : "page");
        await expect(tabs.locator("[aria-current]")).toBeInViewport({ ratio: 1 });
      }
      if (inPane) {
        await openAbout(page);
        const here = aboutMenu(page).locator("[aria-current]");
        await expect(here).toHaveText(inPane);
        await expect(here).toHaveAttribute("aria-current", "page");
      }
      await expect(page.locator(".site-footer")).toBeAttached();
      // Nothing sticks out at the side. Not innerWidth: on a phone that grows with the page.
      const tooWide = await page.evaluate(() => {
        const { scrollWidth, clientWidth } = document.documentElement;
        return scrollWidth - clientWidth;
      });
      expect(tooWide).toBeLessThanOrEqual(0);
    });
  }

  test.describe("without data", () => {
    test.use({ allowErrors: true });

    test(`${name} says so, and "Try again" works`, async ({ page }) => {
      await page.route(`**/data/${data}`, (route) => route.abort());
      await page.goto(path + query);
      await expect(page.getByRole("alert")).toContainText("Could not load");
      await page.unroute(`**/data/${data}`);
      await page.getByRole("button", { name: "Try again" }).click();
      await expect(page.getByRole("heading", { level: 1 })).toHaveText(heading);
    });
  });
}

test("the links in the top bar and the small tabs work", async ({ page }) => {
  test.slow(); // It opens every page, so it takes longer with each new one.
  await page.goto("about");
  for (const { nav, tab, inPane, heading } of PAGES.filter((page) => !page.query)) {
    // A group with more pages is a drop-down, which can be open already.
    if (tab) await openMenu(page, nav);
    if (inPane) await openAbout(page);
    const links = tab ? smallTabs(page) : inPane ? aboutMenu(page) : topBar(page);
    await links.getByRole("link", { name: tab ?? inPane ?? nav, exact: true }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(heading);
  }
});

for (const width of [1440, 1280, 1100, 900, 760, 412, 390, 375, 360]) {
  test(`every link fits, and the tabs of a group are at the same place, at ${width}px`, async ({ page, isMobile }) => {
    test.skip(isMobile !== width < 600, "A phone has no scrollbar beside the page.");
    test.slow(); // This one opens every page too.
    await page.setViewportSize({ width, height: 800 });
    const places = new Map<string, number>();
    for (const { path, nav, tab } of PAGES.filter((page) => !page.query)) {
      await page.goto(path);
      const row = page.locator(".subnav");
      // Before the data is there, and after: nothing may move when it comes.
      const early = tab ? (await row.boundingBox())?.y : 0;
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      const hidden = await page
        .locator(".topnav, .subnav-row")
        .evaluateAll((rows) => rows.map((each) => each.scrollWidth - each.clientWidth));
      expect(Math.max(...hidden), path).toBeLessThanOrEqual(0);
      if (!tab) continue;
      const top = (await row.boundingBox())?.y ?? -1;
      expect(early, path).toBe(top);
      expect(top, path).toBe(places.get(nav) ?? top);
      places.set(nav, top);
    }
    expect(places.size).toBe(2);
  });
}

test("boxes have the curve of the site, and pills and circles stay round", async ({ page }) => {
  for (const { path, query } of PAGES) {
    await page.goto(path + (query ?? ""));
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    const { boxes, pills } = await page.evaluate(() => {
      const curved = [...document.querySelectorAll("*")]
        .flatMap((part) => [getComputedStyle(part), getComputedStyle(part, "::before")])
        .filter((style) => !/^(round|superellipse\(1\))$/.test(style.getPropertyValue("corner-top-left-shape")))
        .map((style) => style.borderTopLeftRadius);
      const isPill = (radius: string) => radius.includes("%") || Number.parseFloat(radius) > 100;
      return { boxes: curved.length, pills: curved.filter(isPill) };
    });
    expect(boxes, path).toBeGreaterThan(0);
    expect(pills, `${path}: write corner-shape: round where a box becomes a pill`).toEqual([]);
  }
});

test("the first Tab offers to skip the top bar", async ({ page }) => {
  await page.goto("about");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.keyboard.press("Tab");
  const skip = page.getByRole("link", { name: "Skip to content" });
  await expect(skip).toBeFocused();
  await skip.press("Enter");
  await expect(page.locator("#app")).toBeFocused();
});

test("the light switch is remembered", async ({ page }) => {
  await page.goto("about");
  await page.getByRole("switch", { name: "Dark mode" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.goto("recent");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
});
