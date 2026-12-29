// The top bar, the small tabs and the footer are in the HTML, and stay still from page to page.

import type { Locator, Page } from "@playwright/test";
import { expect, first, PAGES, smallTabs, test, topBar } from "./site";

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
  await expect(smallTabs(page).getByRole("link", { name: "Players" })).toHaveAttribute("aria-current", "page");
});

/** A drop-down of the top bar, and the links in it. */
const menu = (page: Page, name: string): Locator => topBar(page).getByRole("button", { name, exact: true });
const tray = (page: Page, name: string): Locator =>
  page.getByRole("navigation", { name: `${name} pages`, includeHidden: false });

async function boxOf(part: Locator): Promise<{ x: number; y: number; width: number; height: number }> {
  const box = await part.boundingBox();
  if (!box) throw new Error("It does not show");
  return box;
}

test("Ratings, Stats and Head to head, and only the first two are drop-downs", async ({ page }) => {
  await page.goto("about");
  const links = page.locator(".topnav-main > *");
  await expect(links).toHaveText(["Ratings", "Stats", /^Head to head/]);
  await expect(page.locator(".topnav-main > button .nav-chevron")).toHaveCount(2);
});

test("a click on a drop-down opens its tray, and the page only changes with a link", async ({ page }) => {
  for (const start of ["records", "about", "h2h"]) {
    await page.goto(start);
    const title = page.getByRole("heading", { level: 1 });
    await expect(title).toBeVisible();
    const place = await boxOf(title);
    await expect(tray(page, "Ratings")).toBeHidden();
    await menu(page, "Ratings").click();
    await expect(tray(page, "Ratings")).toBeVisible();
    await expect(tray(page, "Stats")).toBeHidden();
    await expect(menu(page, "Ratings")).toHaveAttribute("aria-expanded", "true");
    await expect(page).toHaveURL(new RegExp(`/${start}$`));
    expect(await boxOf(title), start).toEqual(place); // Nothing moves.

    // It hangs just below the bar, and the lines start at the sides of the button.
    const [bar, box, fan, button] = await Promise.all(
      [page.locator(".topbar"), tray(page, "Ratings"), page.locator(".tray-fan"), menu(page, "Ratings")].map(boxOf),
    );
    if (!bar || !box || !fan || !button) throw new Error("A part is missing");
    expect(box.y).toBeGreaterThan(bar.y + bar.height);
    expect(Math.abs(fan.y + fan.height - box.y)).toBeLessThanOrEqual(2);
    expect(fan.x).toBeLessThanOrEqual(button.x + 1);
    expect(fan.x + fan.width).toBeGreaterThanOrEqual(button.x + button.width - 1);
    expect(fan.x).toBeGreaterThanOrEqual(box.x);
    expect(fan.x + fan.width).toBeLessThanOrEqual(box.x + box.width);

    await tray(page, "Ratings").getByRole("link", { name: "Countries" }).click();
    await expect(title).toHaveText("Countries by strength");
    await expect(tray(page, "Ratings")).toBeVisible();
  }
});

test("a tray closes with Escape, a second click, a click beside it, scrolling on, and Back", async ({ page }) => {
  await page.goto("records?list=upsets&top=50");
  await expect(page.locator(".board").first()).toBeVisible();
  const [own, other] = [tray(page, "Stats"), tray(page, "Ratings")];
  const closed = async (): Promise<void> => {
    await expect(other).toBeHidden();
    await expect(own).toBeAttached();
    await expect(menu(page, "Stats")).toHaveAttribute("aria-expanded", "true");
  };
  await menu(page, "Ratings").click();
  await page.keyboard.press("Escape");
  await closed();
  await menu(page, "Ratings").click();
  await menu(page, "Ratings").click();
  await closed();
  await menu(page, "Ratings").click();
  await page.getByRole("heading", { level: 1 }).click();
  await closed();

  // Further down the page, the tray of this page is gone. A click brings it back below the bar.
  await page.evaluate(() => scrollTo(0, 600));
  await expect(own).not.toBeInViewport();
  await menu(page, "Stats").click();
  await expect(own).toBeInViewport({ ratio: 1 });
  await page.evaluate(() => scrollBy(0, 100));
  await expect(own).not.toBeInViewport();

  await menu(page, "Ratings").click();
  await other.getByRole("link", { name: "Leagues" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Leagues by strength");
  await page.goBack();
  await closed();
});

test("a click on the open tab rolls the tray of the page up and gives its room to the page, another brings it back", async ({
  page,
}) => {
  await page.goto("");
  await expect(page.locator(".board").first()).toBeVisible();
  const own = tray(page, "Ratings");
  const title = page.getByRole("heading", { level: 1 });
  const place = (await boxOf(title)).y;
  const tab = menu(page, "Ratings");
  const gone = async (): Promise<void> => {
    await expect(own).toBeHidden();
    await expect(tab).toHaveAttribute("aria-expanded", "false");
    await expect.poll(async () => (await boxOf(title)).y).toBeLessThan(place - 30);
  };
  const back = async (): Promise<void> => {
    await expect(own).toBeVisible();
    await expect(tab).toHaveAttribute("aria-expanded", "true");
    await expect.poll(async () => (await boxOf(title)).y).toBeCloseTo(place, 0);
  };
  await tab.click();
  await gone();
  await tab.click();
  await back();

  // The same after a look at the other one: the tray of the page does not hide behind itself.
  await menu(page, "Stats").click();
  await expect(tray(page, "Stats")).toBeVisible();
  await tab.click();
  await back();
  await tab.click();
  await gone();

  // Without a tray of its own on the page, the other one opens over it, and leaves nothing behind.
  await menu(page, "Stats").click();
  await expect(tray(page, "Stats")).toBeVisible();
  await menu(page, "Stats").click();
  await expect(tray(page, "Stats")).toBeHidden();
  await gone();
});

test.describe("with motion", () => {
  test.use({ contextOptions: { reducedMotion: "no-preference" } });

  test("a second click while the tray still rolls up brings it back, and it stays", async ({ page }) => {
    await page.goto("");
    await expect(page.locator(".board").first()).toBeVisible();
    await page.waitForTimeout(600); // The first drop is over.
    const tab = menu(page, "Ratings");
    await tab.evaluate((button: HTMLElement) => {
      button.click();
      setTimeout(() => button.click(), 60);
    });
    await page.waitForTimeout(700);
    await expect(tray(page, "Ratings")).toBeInViewport({ ratio: 1 });
    await expect(tab).toHaveAttribute("aria-expanded", "true");
    await tab.click();
    await expect(tray(page, "Ratings")).toBeHidden();
  });
});

test("the row with Men and Women stays right under the bar, with no gap", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 700 });
  await page.goto("records");
  await expect(page.locator(".board").first()).toBeVisible();
  await page.evaluate(() => scrollTo(0, 300));
  const gap = async (): Promise<number> => {
    const bar = await boxOf(page.locator(".topbar"));
    return (await boxOf(page.locator(".show-row"))).y - (bar.y + bar.height);
  };
  await expect.poll(async () => Math.abs(await gap())).toBeLessThan(0.1);
});

test("the curves into the tray are as wide and as high as its corners", async ({ page }) => {
  for (const path of ["", "records"]) {
    await page.goto(path);
    const { radius, points } = await page.evaluate(() => {
      const shown = document.querySelector(".subnav-tray:not([hidden])") as HTMLElement;
      const line = document.querySelector(".tray-fan path:last-of-type")?.getAttribute("d") ?? "";
      return {
        // Two corners share the side, so the browser draws them no larger than half of it.
        radius: Math.min(Number.parseFloat(getComputedStyle(shown).borderTopLeftRadius), shown.offsetHeight / 2),
        points: (line.split("M")[1] ?? "").split("L").map((point) => point.split(" ").map(Number)),
      };
    });
    const [, start, end] = [points[0], points[1], points.at(-1)];
    expect((start?.[0] ?? 0) - (end?.[0] ?? 0)).toBeCloseTo(radius, 0);
    expect((end?.[1] ?? 0) - (start?.[1] ?? 0)).toBeCloseTo(radius, 0);
  }
});

test("the drop-downs work with the keyboard", async ({ page, isMobile }) => {
  test.skip(isMobile, "A phone has no keyboard.");
  await page.goto("about");
  await menu(page, "Stats").focus();
  await page.keyboard.press("Enter");
  await expect(tray(page, "Stats").getByRole("link").first()).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(tray(page, "Stats")).toBeHidden();
  await expect(menu(page, "Stats")).toBeFocused();
});

test("the tray drops open on the first page of a visit, and then just stays", async ({ page }) => {
  await page.goto("");
  await expect(page.locator(".subnav")).toHaveClass(/opens/);
  await smallTabs(page).getByRole("link", { name: "Countries" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Countries by strength");
  await expect(page.locator(".subnav")).not.toHaveClass(/opens/);
});

/** The pages with lists of men and women. */
const WITH_SWITCH = ["", "countries", "leagues", "h2h", "records", "years", "recent", "best", "finals", "events"];

test("Both / Men / Women is there before the data, in the same place and with the same choice", async ({ page }) => {
  test.slow(); // It opens ten pages twice.
  const bar = page.locator(".show-toggle");
  const state = async () => ({
    box: await bar.boundingBox(),
    pressed: await bar.locator("[aria-pressed=true]").textContent(),
  });
  await page.goto("records");
  await expect(page.locator(".board").first()).toBeVisible();
  await bar.getByRole("button", { name: "Women", exact: true }).click();
  for (const path of WITH_SWITCH) {
    let send = (): void => undefined;
    const sent = new Promise<void>((resolve) => {
      send = resolve;
    });
    await page.route("**/data/**", async (route) => {
      await sent;
      await route.continue().catch(() => undefined); // The page can be gone.
    });
    await page.goto(path);
    await expect(page.locator(".loading")).toBeAttached();
    const early = await state();
    expect(early.pressed, path).toBe("Women");
    send();
    await expect(page.locator(".board").first()).toBeVisible();
    expect(await state(), path).toEqual(early);
    await expect(bar).toHaveCount(1);
    await page.unroute("**/data/**");
  }
});

for (const [width, path] of [
  [1100, "records?list=streaks"],
  [900, "countries"],
  [1100, "h2h"],
  [390, "records?list=streaks"],
] as const) {
  test(`${path}: at ${width}px Both / Men / Women is below the small tabs, and stays when you scroll`, async ({
    page,
    isMobile,
  }) => {
    test.skip(isMobile !== width < 600, "A phone has no scrollbar beside the page.");
    await page.setViewportSize({ width, height: 700 });
    await page.goto(path);
    await expect(page.locator(".board").first()).toBeVisible();
    const toggle = page.locator(".show-toggle");
    const bar = page.locator(".topbar");
    const end = async (part: Locator): Promise<number> => {
      const { y, height } = await boxOf(part);
      return y + height;
    };
    const above = path === "h2h" ? bar : tray(page, path.startsWith("records") ? "Stats" : "Ratings");
    expect((await boxOf(toggle)).y).toBeGreaterThan(await end(above));
    expect(await end(toggle)).toBeLessThan((await boxOf(page.locator("main > *").first())).y);

    // Far down a list: the bar, this row and the heading of the list, one right below the other.
    await page.locator(".board:not(.is-back) .row, .board:not(.is-back) .fact-row").nth(9).scrollIntoViewIfNeeded();
    await page.evaluate(() => scrollBy(0, 300));
    const row = page.locator(".show-row");
    await expect.poll(async () => Math.abs((await boxOf(row)).y - (await end(bar)))).toBeLessThan(1);
    const head = page.locator(".board:not(.is-back) .board-head").first();
    expect(Math.abs((await boxOf(head)).y - (await end(row)))).toBeLessThan(1);
    // An open drop-down lies over it.
    await menu(page, "Ratings").click();
    const link = tray(page, "Ratings").getByRole("link", { name: "Leagues" });
    await link.click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Leagues by strength");
  });
}

test("on a wide screen Both / Men / Women is in the bar, beside the search", async ({ page, isMobile }) => {
  test.skip(isMobile);
  for (const width of [1280, 1700]) {
    await page.setViewportSize({ width, height: 700 });
    await page.goto("records");
    await expect(page.locator(".board").first()).toBeVisible();
    const [toggle, search, links, bar] = await Promise.all(
      [".show-toggle", ".find-button", ".topnav-main", ".topbar"].map((each) => boxOf(page.locator(each))),
    );
    if (!toggle || !search || !links || !bar) throw new Error("A part is missing");
    expect(toggle.y + toggle.height).toBeLessThan(bar.height);
    expect(Math.abs(toggle.y + toggle.height / 2 - (search.y + search.height / 2))).toBeLessThan(1);
    expect(toggle.x).toBeGreaterThan(links.x + links.width + 16);
    expect(search.x - (toggle.x + toggle.width)).toBeCloseTo(16, 0);
  }
});

test("a choice made before the data is there counts", async ({ page }) => {
  let send = (): void => undefined;
  const sent = new Promise<void>((resolve) => {
    send = resolve;
  });
  await page.route("**/data/records.json", async (route) => {
    await sent;
    await route.continue();
  });
  await page.goto("records");
  await page.locator(".show-toggle").getByRole("button", { name: "Women", exact: true }).click();
  send();
  await expect(page.locator(".board-men")).toHaveClass(/is-back/);
  await expect(page).toHaveURL(/show=women/);
});

test("a page about one player has no switch", async ({ page }) => {
  for (const path of ["player", "finals", "h2h"]) {
    await page.goto(`${path}?player=${first.player_sk}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.locator(".show-row")).toHaveCount(0);
  }
});

test("the game is off the site for now", async ({ page }) => {
  await page.goto("records");
  await expect(page.locator('a[href*="guess"]')).toHaveCount(0);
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
  await page.goto("about");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.locator(".show-row")).toHaveCount(0);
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
    await expect(parts).not.toHaveAttribute("data-parts", /topbar|subnav|show/);
  });
});
