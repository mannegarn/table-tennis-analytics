// What must be true on every page. A new page gets these tests by adding it to PAGES in site.ts.

import { expect, PAGES, test } from "./site";

for (const { path, query = "", label, nav, heading, data, partOf } of PAGES) {
  const name = label ?? (partOf ? heading : nav);
  for (const theme of ["dark", "light"]) {
    test(`${name} opens in ${theme} mode`, async ({ page }) => {
      await page.addInitScript((saved) => localStorage.setItem("pps-theme", saved), theme);
      await page.goto(path + query);
      await expect(page.getByRole("heading", { level: 1 })).toHaveText(heading);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      // A page about one thing has its name in the title.
      await expect(page).toHaveTitle(query ? `${heading} · PingPongStats` : /^PingPongStats · /);
      await expect(page.getByRole("link", { name: nav, exact: true })).toHaveAttribute(
        "aria-current",
        partOf ? "true" : "page",
      );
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

test("the links in the top bar work", async ({ page }) => {
  await page.goto("about");
  for (const { nav, heading } of PAGES.filter((page) => !page.partOf)) {
    await page.getByRole("link", { name: nav, exact: true }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(heading);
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
