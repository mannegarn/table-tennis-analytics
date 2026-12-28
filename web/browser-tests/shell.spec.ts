// The top bar, the small tabs and the footer are in the HTML, and stay still from page to page.

import { expect, PAGES, smallTabs, test, topBar } from "./site";

test.describe("before any code runs", () => {
  test.use({ javaScriptEnabled: false });

  test("the bar, the small tabs and the footer are there on every page", async ({ page }) => {
    for (const { path, query = "", nav, tab } of PAGES) {
      await page.goto(path + query);
      await expect(topBar(page).locator("[aria-current]")).toHaveAccessibleName(nav);
      if (tab) await expect(smallTabs(page).locator("[aria-current]")).toHaveText(tab);
      await expect(page.locator(".site-footer")).toBeAttached();
    }
  });
});

test("the code and the data do not move the bar or what is under it", async ({ page }) => {
  let send = (): void => undefined;
  const sent = new Promise<void>((resolve) => {
    send = resolve;
  });
  await page.route("**/data/leaderboard.json", async (route) => {
    await sent;
    await route.continue();
  });
  await page.goto("h2h");
  await expect(page.locator(".loading")).toBeVisible();
  const height = async (): Promise<number> => (await page.locator(".topbar").boundingBox())?.height ?? 0;
  const before = await height();
  send();
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  expect(await height()).toBe(before);
});

test("the ball in the logo opens the Rally page, Back returns, and the name goes to Ratings", async ({ page }) => {
  await page.goto("records");
  await page.locator(".topbar").getByRole("link", { name: "Play a ball" }).click();
  await expect(page).toHaveURL(/\/rally$/);
  await page.goBack();
  await expect(page).toHaveURL(/\/records$/);
  await page.locator(".topbar").getByRole("link", { name: "PingPongStats" }).click();
  await expect(page.getByRole("link", { name: "Ratings", exact: true })).toHaveAttribute("aria-current", "page");
});

test("a wrong address gives a page with the bar and a way back", async ({ page }) => {
  await page.goto("404");
  await expect(page.getByText("This page does not exist")).toBeVisible();
  await expect(topBar(page).locator("[aria-current]")).toHaveCount(0);
  await page.getByRole("link", { name: "Go to the ratings" }).click();
  await expect(page.locator(".board").first()).toBeVisible();
});

test.describe("when things do not arrive", () => {
  test.use({ allowErrors: true });

  test("a page without its code says so, and Reload works", async ({ page }) => {
    await page.route("**/assets/records-*.js", (route) => route.abort());
    await page.goto("records");
    await expect(page.getByRole("alert")).toContainText("This page could not load");
    await page.unroute("**/assets/records-*.js");
    await page.getByRole("button", { name: "Reload" }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Records");
  });
});

test.describe("the photo cache", () => {
  test.use({ serviceWorkers: "allow" });

  test("pictures show when there is no room to keep a copy", async ({ page, context }) => {
    const flag = '<svg xmlns="http://www.w3.org/2000/svg" width="4" height="3"/>';
    await context.route("https://flagcdn.com/**", (route) =>
      route.fulfill({ contentType: "image/svg+xml", headers: { "access-control-allow-origin": "*" }, body: flag }),
    );
    await page.goto("records");
    const worker = context.serviceWorkers()[0] ?? (await context.waitForEvent("serviceworker"));
    await worker.evaluate(() => {
      Cache.prototype.put = () => Promise.reject(new DOMException("Full", "QuotaExceededError"));
    });
    await page.waitForFunction(() => navigator.serviceWorker.controller !== null);
    const width = await page.evaluate(async () => {
      const img = new Image();
      img.crossOrigin = "anonymous";
      img.src = "https://flagcdn.com/w40/xx.png";
      await img.decode();
      return img.naturalWidth;
    });
    expect(width).toBeGreaterThan(0);
  });
});

test("a page without lists keeps no empty room for them", async ({ page }) => {
  await page.goto("guess");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.locator(".with-lists")).toHaveCount(0);
});

test.describe("from page to page", () => {
  test.use({ contextOptions: { reducedMotion: "no-preference" } });

  test("the browser fades the page over, and the bar is a part of its own that stays", async ({ page }) => {
    await page.addInitScript(() => {
      window.addEventListener("pagereveal", (event) => {
        const change = (event as Event & { viewTransition: ViewTransition | null }).viewTransition;
        void change?.ready.then(() => {
          document.documentElement.dataset.parts = document
            .getAnimations()
            .map((each) => (each.effect as KeyframeEffect).pseudoElement ?? "")
            .filter((name) => name.startsWith("::view-transition"))
            .join(" ");
        });
      });
    });
    await page.goto("records");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await smallTabs(page).getByRole("link", { name: "Finals" }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Finals");
    const parts = page.locator("html");
    await expect(parts).toHaveAttribute("data-parts", /view-transition-new\(root\)/);
    await expect(parts).not.toHaveAttribute("data-parts", /topbar|subnav/);
  });
});
