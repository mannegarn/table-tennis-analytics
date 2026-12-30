// The top bar, the small tabs and the footer are in the HTML, and stay still from page to page.

import type { Locator, Page } from "@playwright/test";
import { aboutMenu, expect, first, openAbout, PAGES, smallTabs, test, topBar } from "./site";

test.describe("before any code runs", () => {
  test.use({ javaScriptEnabled: false });

  test("the bar, the small tabs and the footer are there on every page", async ({ page }) => {
    for (const { path, query = "", nav, tab } of PAGES) {
      await page.goto(path + query);
      await expect(topBar(page).locator("[aria-current]").filter({ visible: true })).toHaveAccessibleName(nav);
      if (tab) await expect(smallTabs(page).locator("[aria-current]")).toHaveText(tab);
      await expect(page.locator(".site-footer")).toBeAttached();
    }
  });

  test("About opens its pane", async ({ page }) => {
    await page.goto("records");
    await openAbout(page);
    await expect(aboutMenu(page).getByRole("link", { name: "How the ratings work" })).toBeInViewport();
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

/** The line round a button and its tray. x: in the window. y: from the top of the bar. */
async function outline(page: Page) {
  const lines = await page
    .locator(".tray-neck path, .tray-edge path")
    .evaluateAll((paths) => paths.map((path) => path.getAttribute("d") ?? ""));
  expect(lines[0], "The part in the bar and the part below it are one line").toBe(lines[1]);
  const points = [...(lines[0] ?? "").matchAll(/[ML](\S+) ([^ML]+)/g)].map(([, x, y]) => ({
    x: Number(x),
    y: Number(y),
  }));
  const [first, last] = [points[0], points.at(-1)];
  if (!first || !last) throw new Error("No line");
  const xs = points.map(({ x }) => x);
  return {
    points,
    first,
    last,
    left: Math.min(...xs),
    right: Math.max(...xs),
    bottom: Math.max(...points.map(({ y }) => y)),
  };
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

    // It hangs just below the bar, and the line goes from the sides of the button round the tray.
    const [bar, box, button] = await Promise.all(
      [page.locator(".topbar"), tray(page, "Ratings"), menu(page, "Ratings")].map(boxOf),
    );
    if (!bar || !box || !button) throw new Error("A part is missing");
    expect(box.y).toBeGreaterThan(bar.y + bar.height);
    const { first: from, last: to, left, right, bottom } = await outline(page);
    expect(from.x).toBeCloseTo(button.x, 0);
    expect(to.x).toBeCloseTo(button.x + button.width, 0);
    expect(Math.abs(left - box.x)).toBeLessThan(1);
    expect(Math.abs(right - box.x - box.width)).toBeLessThan(1);
    expect(Math.abs(bottom - (box.y - bar.y + box.height))).toBeLessThan(1);

    await tray(page, "Ratings").getByRole("link", { name: "Countries" }).click();
    await expect(title).toHaveText("Countries by strength");
    await expect(tray(page, "Ratings")).toBeVisible();
  }
});

test("a tray closes with Escape, a second click, a click beside it, scrolling on, and Back", async ({ page }) => {
  await page.goto("records?list=upsets");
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

test("a click on the open tab closes its tray, another opens it, and the page never moves", async ({ page }) => {
  for (const [path, name, other] of [
    ["", "Ratings", "Stats"],
    ["records", "Stats", "Ratings"],
  ] as const) {
    await page.goto(path);
    await expect(page.locator(".board").first()).toBeVisible();
    const title = page.getByRole("heading", { level: 1 });
    const place = await boxOf(title);
    const shows = async (open: string | null): Promise<void> => {
      for (const each of [name, other]) {
        await expect(tray(page, each)).toBeVisible({ visible: each === open });
        await expect(menu(page, each)).toHaveAttribute("aria-expanded", String(each === open));
      }
      expect(await boxOf(title), `${path} ${open}`).toEqual(place);
    };
    await shows(name);
    await menu(page, name).click();
    await shows(null);
    await menu(page, name).click();
    await shows(name);
    // From one to the other and back.
    await menu(page, other).click();
    await shows(other);
    await menu(page, other).click();
    await shows(name);
    await menu(page, other).click();
    await menu(page, name).click();
    await shows(name);
    // Once you have closed the tray of the page, it does not come back behind another one.
    await menu(page, name).click();
    await menu(page, other).click();
    await shows(other);
    await menu(page, other).click();
    await shows(null);
  }
});

test.describe("with motion", () => {
  test.use({ contextOptions: { reducedMotion: "no-preference" } });

  test("while a tray opens, slides and closes, its line is whole and the page stays", async ({ page }) => {
    await page.goto("");
    await expect(page.locator(".board").first()).toBeVisible();
    await page.waitForTimeout(600); // The first drop is over.
    for (const name of ["Ratings", "Ratings", "Stats", "Stats"]) {
      const frames = await menu(page, name).evaluate(async (button: HTMLElement) => {
        const [neck, edge] = document.querySelectorAll(".tray-neck path, .tray-edge path");
        const title = document.querySelector("h1") as HTMLElement;
        const seen: { same: boolean; gap: number; top: number }[] = [];
        button.click();
        for (const start = performance.now(); performance.now() - start < 450; ) {
          await new Promise(requestAnimationFrame);
          const line = neck?.getAttribute("d") ?? "";
          const points = [...line.matchAll(/[ML](\S+) ([^ML]+)/g)].map(([, x, y]) => [Number(x), Number(y)] as const);
          // The largest step sideways and down at once. A corner has only small ones.
          const steps = points.slice(1).map(([x, y], i) => {
            const [x0, y0] = points[i] ?? [x, y];
            return Math.min(Math.abs(x - x0), Math.abs(y - y0));
          });
          seen.push({
            same: line === edge?.getAttribute("d"),
            gap: Math.max(0, ...steps),
            top: title.getBoundingClientRect().top,
          });
        }
        return seen;
      });
      expect(frames.length).toBeGreaterThan(3);
      expect(frames.every(({ same }) => same)).toBe(true);
      expect(Math.max(...frames.map(({ gap }) => gap)), name).toBeLessThan(5);
      expect(new Set(frames.map(({ top }) => top)).size, "The page moved").toBe(1);
    }
  });

  test("the tray drops open on the first page of a visit, and then just stays", async ({ page }) => {
    // The narrowest line there was on this page: when a tray drops open, it starts as wide as the button.
    await page.addInitScript(() => {
      const narrowest = () => Number(document.documentElement.dataset.narrowest ?? 9999);
      new MutationObserver(() => {
        const line = document.querySelector(".tray-edge path")?.getAttribute("d") ?? "";
        const xs = [...line.matchAll(/[ML](\S+) /g)].map(([, x]) => Number(x));
        const width = Math.max(...xs) - Math.min(...xs);
        if (width > 0 && width < narrowest()) document.documentElement.dataset.narrowest = String(width);
      }).observe(document, { subtree: true, attributeFilter: ["d"] });
    });
    const narrowest = () => page.evaluate(() => Number(document.documentElement.dataset.narrowest));
    await page.goto("");
    await expect(tray(page, "Ratings")).toBeInViewport({ ratio: 1 });
    const { width } = await boxOf(tray(page, "Ratings"));
    expect(await narrowest()).toBeLessThan(width / 2);
    await smallTabs(page).getByRole("link", { name: "Countries" }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Countries by strength");
    expect(await narrowest()).toBeGreaterThan(width - 3);
  });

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

test("the curves into the tray are as large as its corners", async ({ page }) => {
  for (const path of ["", "records"]) {
    await page.goto(path);
    await expect.poll(async () => (await outline(page)).points.length).toBeGreaterThan(90);
    const { points } = await outline(page);
    // 17 points each: the curve on the left, and then the corner of the tray beside it.
    const size = (from: number): [number, number] => {
      const [a, b] = [points[from], points[from + 16]];
      if (!a || !b) throw new Error("No corner");
      return [Math.abs(a.x - b.x), Math.abs(a.y - b.y)];
    };
    const [curve, corner] = [size(1), size(18)];
    expect(curve[0]).toBeGreaterThan(15);
    expect(curve[0]).toBeCloseTo(corner[0], 0);
    expect(curve[1]).toBeCloseTo(corner[1], 0);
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
    await smallTabs(page).getByRole("link", { name: "Winners" }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Winners");
    const parts = page.locator("html");
    await expect(parts).toHaveAttribute("data-parts", /view-transition-new\(root\)/);
    await expect(parts).not.toHaveAttribute("data-parts", /topbar|subnav|show/);
  });
});

test("on a computer the links are in the middle, and the menu of About is as wide as the name with About", async ({
  page,
  isMobile,
}) => {
  test.skip(isMobile, "A phone has the links on a row of their own.");
  for (const width of [1920, 1440, 1280, 1000, 860]) {
    await page.setViewportSize({ width, height: 800 });
    for (const path of ["recent", "h2h"]) {
      await page.goto(path);
      const box = async (part: string) => {
        const { x, width: wide } = (await page.locator(part).boundingBox()) ?? { x: 0, width: 0 };
        return { left: x, right: x + wide, middle: x + wide / 2 };
      };
      const [name, about, links, tools] = [
        await box(".brand"),
        await box(".topnav-about"),
        await box(".topnav-main"),
        await box(".bar-tools"),
      ];
      const { middle } = await box("main");
      // Below that the name and About need more than their half.
      if (width >= 1000) expect(Math.abs(links.middle - middle), `${path} ${width}`).toBeLessThan(1);
      expect(about.left - name.right).toBeGreaterThan(8);
      expect(links.left - about.right).toBeGreaterThan(8);
      expect(tools.left - links.right).toBeGreaterThan(8);

      await page.locator(".about-open").click();
      const panel = page.locator(".about-panel");
      await expect(panel).toHaveCSS("opacity", "1");
      const menu = await box(".about-panel");
      expect(Math.abs(menu.right - about.right)).toBeLessThan(1);
      expect(Math.abs(menu.left - (await box(".brand-ball i")).left)).toBeLessThan(1);
    }
  }
  // On the pages of About the same menu is at the same place.
  await page.setViewportSize({ width: 1440, height: 800 });
  await page.goto("recent");
  await page.locator(".about-open").click();
  const { x, width } = (await page.locator(".about-panel").boundingBox()) ?? { x: 0, width: 0 };
  await page.locator(".about-panel").getByRole("link", { name: "Project" }).click();
  await expect(page.locator(".about-side > div")).toBeVisible();
  const side = await page.locator(".about-side > div").boundingBox();
  expect([side?.x, side?.width]).toEqual([x, width]);
});
