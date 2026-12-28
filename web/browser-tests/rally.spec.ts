// The easter egg: a flick of the ball, and then the About page.

import type { Locator, Page } from "@playwright/test";
import { expect, test } from "./site";

const ball = (page: Page): Locator => page.getByRole("button", { name: /^Play the ball/ });
const picture = (page: Page): Locator => page.locator(".rally");

/** Come from another page, as a visitor does, so there is a page to go Back to. */
async function open(page: Page): Promise<void> {
  await page.goto("recent");
  await page.goto("rally");
  await expect(picture(page)).toHaveAttribute("data-state", "resting");
}

async function expectAbout(page: Page): Promise<void> {
  await expect(page).toHaveURL(/\/about$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("About PingPongStats");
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

test("the still picture works with less motion: a press fades to About", async ({ page }) => {
  await open(page);
  await expect(page.getByText("Press the ball")).toBeVisible();
  await ball(page).click();
  await expect(picture(page)).toHaveAttribute("data-state", "leaving");
  await expectAbout(page);
});

test("Skip and Esc go to About, and Back returns to the page before", async ({ page }) => {
  for (const skip of [
    () => page.getByRole("link", { name: "Skip to About" }).click(),
    () => page.keyboard.press("Escape"),
  ]) {
    await open(page);
    await skip();
    await expectAbout(page);
    await page.goBack();
    await expect(page).toHaveURL(/\/recent$/);
  }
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
    test(`a flick ${name} plays the ball and ends on About, and Back returns to the page before`, async ({ page }) => {
      await open(page);
      await expect(page.getByText("Drag the ball and let go")).toBeVisible();
      await drag(page, dx, dy);
      await expect(picture(page)).toHaveAttribute("data-state", "flying");
      await expectAbout(page);
      await page.goBack();
      await expect(page).toHaveURL(/\/recent$/);
    });
  }

  test("a tiny move lets the ball roll back, and it can be played again", async ({ page }) => {
    await open(page);
    await drag(page, 14, -12, 200);
    await expect(picture(page)).toHaveAttribute("data-state", "resting");
    await expect(page).toHaveURL(/\/rally$/);
    await drag(page, 0, -120);
    await expectAbout(page);
  });

  for (const key of ["Enter", "Space"]) {
    test(`${key} on the ball plays a shot`, async ({ page }) => {
      await open(page);
      await page.keyboard.press("Tab");
      await expect(ball(page)).toBeFocused();
      await page.keyboard.press(key);
      await expect(picture(page)).toHaveAttribute("data-state", "flying");
      await expectAbout(page);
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
    await expectAbout(page);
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
});

test("About gets ready while the ball still lies there", async ({ page }) => {
  await open(page);
  const rules = page.locator('script[type="speculationrules"]');
  await expect.poll(() => rules.textContent()).toMatch(/"prerender":.*\/about"/);
});

test("a browser that cannot build pages ahead fetches the files of About", async ({ page }) => {
  await page.addInitScript(() => {
    HTMLScriptElement.supports = () => false;
  });
  const files = Promise.all([
    page.waitForRequest(/\/assets\/about-.*\.js$/),
    page.waitForRequest(/\/data\/about\.json$/),
    page.waitForRequest(/\/assets\/about-.*\.css$/),
  ]);
  await open(page);
  await files;
  await expect(picture(page)).toHaveAttribute("data-state", "resting");
});
