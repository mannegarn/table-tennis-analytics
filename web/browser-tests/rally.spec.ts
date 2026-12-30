// The easter egg: the ball is served to you, you flick it back, and so on, until you go back to the site.

import type { Locator, Page } from "@playwright/test";
import { expect, test } from "./site";

const ball = (page: Page): Locator => page.getByRole("button", { name: "Play the ball" });
const picture = (page: Page): Locator => page.locator(".rally");
const exit = (page: Page): Locator => page.getByRole("link", { name: /to the site$/ });
/** With motion the table comes first, and then the serve. */
const RESTING = { timeout: 10_000 };

/** Come from another page, through the ball in the logo, as a visitor does. */
async function open(page: Page): Promise<void> {
  await page.goto("recent");
  await page.locator(".topbar").getByRole("link", { name: "Play a ball" }).click();
  await expect(picture(page)).toHaveAttribute("data-state", "resting", RESTING);
}

/** The next serve has come, and the ball lies there again. */
async function expectServed(page: Page): Promise<void> {
  await expect(picture(page)).toHaveAttribute("data-state", "coming", RESTING);
  await expect(picture(page)).toHaveAttribute("data-state", "resting", RESTING);
  await expect(page).toHaveURL(/\/rally$/);
}

/** Take the ball, move it in steps, and let go at once. */
async function drag(page: Page, dx: number, dy: number, pause = 0): Promise<void> {
  const box = await ball(page).boundingBox();
  if (!box) throw new Error("The ball is not on the page");
  const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await expect(picture(page)).toHaveAttribute("data-state", "held");
  await page.mouse.move(x + dx, y + dy, { steps: 6 });
  if (pause) await page.waitForTimeout(pause);
  await page.mouse.up();
}

test("with less motion it is a still picture, and the button goes back", async ({ page }) => {
  await open(page);
  await expect(page.getByText("the ball stays still")).toBeInViewport({ ratio: 1 });
  await expect(ball(page)).toBeHidden();
  await exit(page).click();
  await expect(page).toHaveURL(/\/recent$/);
});

test("Esc goes back too, and Forward opens the game again", async ({ page }) => {
  await open(page);
  await page.keyboard.press("Escape");
  await expect(page).toHaveURL(/\/recent$/);
  await page.goForward();
  await expect(picture(page)).toHaveAttribute("data-state", "resting", RESTING);
  await expect(page.locator(".rally-cover")).toHaveCount(0);
});

test("who comes straight to the ball goes on to the ratings, and Back does not return to it", async ({ page }) => {
  await page.goto("rally");
  await expect(exit(page)).toHaveText("Go to the site");
  // Ready in the background.
  await expect.poll(() => page.locator('script[type="speculationrules"]').textContent()).toContain('"prerender"');
  await exit(page).click();
  await expect(page.locator(".board").first()).toBeVisible();
  await page.goBack();
  await expect(page).not.toHaveURL(/\/rally$/);
});

test("the button works too when there is no page to go back to", async ({ page }) => {
  await page.addInitScript(() => {
    history.back = () => undefined;
  });
  await open(page);
  await exit(page).click();
  await expect(page).toHaveURL(/\/recent$/);
});

test("search engines leave it out, and it loads no data", async ({ page }) => {
  const data: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/data/")) data.push(request.url());
  });
  await page.goto("rally", { waitUntil: "networkidle" });
  await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", "noindex");
  expect(data).toEqual([]);
});

test.describe("with motion", () => {
  test.use({ contextOptions: { reducedMotion: "no-preference" } });

  for (const [name, dx, dy] of [
    ["up", 20, -120],
    ["to the side", 120, 0],
    ["down", -20, 70],
  ] as const) {
    test(`a flick ${name} plays the ball, and the next serve comes`, async ({ page }) => {
      await open(page);
      await expect(page.getByText("Drag the ball and let go")).toBeVisible();
      await drag(page, dx, dy);
      await expect(picture(page)).toHaveAttribute("data-state", "flying");
      await expectServed(page);
    });
  }

  test("a tiny move lets the ball roll back, and it can be played again", async ({ page }) => {
    await open(page);
    await drag(page, 14, -12, 200);
    await expect(picture(page)).toHaveAttribute("data-state", "resting");
    await drag(page, 0, -120);
    await expectServed(page);
    await drag(page, 10, -120);
    await expectServed(page);
  });

  for (const key of ["Enter", "Space"]) {
    test(`${key} on the ball plays a shot`, async ({ page }) => {
      await open(page);
      await ball(page).focus();
      await page.keyboard.press(key);
      await expect(picture(page)).toHaveAttribute("data-state", "flying");
      await expectServed(page);
    });
  }

  test("a new window size during a drag, and then a second one, keep the ball in the picture", async ({ page }) => {
    await open(page);
    const size = page.viewportSize() ?? { width: 0, height: 0 };
    const box = await ball(page).boundingBox();
    await page.mouse.move((box?.x ?? 0) + 40, (box?.y ?? 0) + 40);
    await page.mouse.down();
    await page.mouse.move((box?.x ?? 0) + 60, (box?.y ?? 0) - 20, { steps: 3 });
    await page.setViewportSize({ width: size.height, height: size.width });
    await expect(picture(page)).toHaveAttribute("data-state", "resting");
    await page.mouse.up();
    // Letting go now is not a press on the ball.
    await page.waitForTimeout(200);
    await expect(picture(page)).toHaveAttribute("data-state", "resting");
    await expect(ball(page)).toBeInViewport({ ratio: 1 });
    await expect(page.getByText("Drag the ball and let go")).toBeInViewport({ ratio: 1 });
  });

  test("with a finger: the page stays where it is, a second finger changes nothing", async ({ page, isMobile }) => {
    test.skip(!isMobile, "Only with a touch screen.");
    await open(page);
    const box = await ball(page).boundingBox();
    const [x, y] = [(box?.x ?? 0) + (box?.width ?? 0) / 2, (box?.y ?? 0) + (box?.height ?? 0) / 2];
    const touch = await page.context().newCDPSession(page);
    const send = (type: "touchStart" | "touchMove" | "touchEnd", touchPoints: { x: number; y: number; id: number }[]) =>
      touch.send("Input.dispatchTouchEvent", { type, touchPoints });
    // Down first: that would pull the page down, or reload it.
    await send("touchStart", [{ x, y, id: 0 }]);
    for (const dy of [20, 40, 60]) await send("touchMove", [{ x, y: y + dy, id: 0 }]);
    await send("touchStart", [
      { x, y: y + 60, id: 0 },
      { x: 60, y: 300, id: 1 },
    ]);
    await expect(picture(page)).toHaveAttribute("data-state", "held");
    // Without the second point in the list, that finger is lifted.
    await send("touchMove", [{ x, y: y + 55, id: 0 }]);
    await expect(picture(page)).toHaveAttribute("data-state", "held");
    for (const dy of [30, -20, -80, -130]) await send("touchMove", [{ x: x - 10, y: y + dy, id: 0 }]);
    expect(await page.evaluate(() => [window.scrollX, window.scrollY, window.visualViewport?.scale])).toEqual([
      0, 0, 1,
    ]);
    await send("touchEnd", []);
    await expect(picture(page)).toHaveAttribute("data-state", "flying");
    await expectServed(page);
  });

  test("a touch that the phone takes over lets the ball roll back", async ({ page, isMobile }) => {
    test.skip(!isMobile, "Only with a touch screen.");
    await open(page);
    const box = await ball(page).boundingBox();
    const [x, y] = [(box?.x ?? 0) + (box?.width ?? 0) / 2, (box?.y ?? 0) + (box?.height ?? 0) / 2];
    const touch = await page.context().newCDPSession(page);
    await touch.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });
    await touch.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x, y: y - 40 }] });
    await expect(picture(page)).toHaveAttribute("data-state", "held");
    await touch.send("Input.dispatchTouchEvent", { type: "touchCancel", touchPoints: [] });
    await expect(picture(page)).toHaveAttribute("data-state", "resting");
  });

  test("the table comes in before the serve, and rolls away over the page the visitor came from", async ({ page }) => {
    await page.addInitScript(() => {
      // Runs before the listener in the head, so look when the change of page is ready.
      window.addEventListener("pagereveal", (event) => {
        const change = (event as Event & { viewTransition: ViewTransition | null }).viewTransition;
        void change?.ready.then(() => {
          document.documentElement.dataset.parts = document
            .getAnimations()
            .map((each) => (each.effect as KeyframeEffect).pseudoElement ?? "")
            .join(" ");
        });
      });
    });
    await page.goto("years");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.locator(".board").first()).toBeVisible(); // Before the lists there is nothing to scroll.
    await page.evaluate(() => scrollTo(0, 200));
    const place = await page.evaluate(() => scrollY);
    expect(place).toBeGreaterThan(0);
    // Not click(): on a phone the logo scrolls away with the page, and click() scrolls up to it first.
    await page.locator(".brand-ball").evaluate((link: HTMLAnchorElement) => link.click());
    await expect(picture(page)).toHaveAttribute("data-table", "arriving");
    // In over the last page, which only then fades. Not out of the dark once more after that.
    await expect(page.locator("html")).toHaveAttribute("data-parts", /view-transition-new\(table\)/);
    await expect(picture(page)).not.toHaveClass(/from-dark/);
    await expect(picture(page)).toHaveAttribute("data-state", "away");
    await expect(picture(page)).toHaveAttribute("data-state", "coming", RESTING);
    await exit(page).click();
    await expect(picture(page)).toHaveAttribute("data-table", "leaving");
    await expect(page).toHaveURL(/\/years$/);
    await expect(page.locator("html")).toHaveAttribute("data-parts", /view-transition-old\(table\)/);
    // lib/place.ts puts it back once the page is tall enough.
    await expect.poll(() => page.evaluate(() => scrollY)).toBe(place);
  });

  test("with no page before it, the table comes out of the dark", async ({ page }) => {
    await page.goto("rally");
    await expect(picture(page)).toHaveClass(/from-dark/);
    await expect(picture(page)).toHaveAttribute("data-state", "resting", RESTING);
  });

  test("a browser that cannot do that fades instead", async ({ page }) => {
    await page.addInitScript(() => {
      Reflect.deleteProperty(window, "onpagereveal");
      // The cover goes with its page, which can be sooner than a look from here.
      new MutationObserver(() => {
        if (document.querySelector(".rally-cover")) sessionStorage.setItem("test-cover", "seen");
      }).observe(document, { childList: true, subtree: true });
    });
    await open(page);
    await exit(page).click();
    await expect(page).toHaveURL(/\/recent$/);
    expect(await page.evaluate(() => sessionStorage.getItem("test-cover"))).toBe("seen");
  });
});
