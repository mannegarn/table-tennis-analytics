// The windows that are a sheet on a phone: the × and the bar at the top, with a real finger.

import type { Page } from "@playwright/test";
import { expect, test } from "./site";

// With the motion: how a window closes is part of it.
test.use({
  viewport: { width: 360, height: 744 },
  hasTouch: true,
  isMobile: true,
  contextOptions: { reducedMotion: "no-preference" },
});

const SHEETS = [
  { name: "player window", path: "", opener: ".board-men .opens-pop .photo", sheet: ".pop-window" },
  { name: "matches window", path: "best", opener: ".board-men .opens-pop .photo", sheet: ".pop-window" },
  { name: "filters", path: "", opener: ".filter-btn", sheet: ".filter-sheet" },
  { name: "filters of a list", path: "recent", opener: ".board-men .filter-btn", sheet: ".filter-sheet" },
  {
    name: "months",
    path: "",
    opener: ".filter-tools > :has(.month-text), .filter-tools button:has(.month-text)",
    sheet: ".month-sheet",
  },
];

/** Puts a finger down, moves it in steps and lets go. */
async function swipe(page: Page, x: number, y: number, by: number, steps = 6): Promise<void> {
  const cdp = await page.context().newCDPSession(page);
  const touch = (type: "touchStart" | "touchMove" | "touchEnd", at?: number) =>
    cdp.send("Input.dispatchTouchEvent", { type, touchPoints: at === undefined ? [] : [{ x, y: at }] });
  await touch("touchStart", y);
  for (let i = 1; i <= steps; i++) {
    await touch("touchMove", y + (by * i) / steps);
    await page.waitForTimeout(16);
  }
  await page.waitForTimeout(120); // Lies still, so it is no flick.
  await touch("touchEnd");
}

for (const { name, path, opener, sheet } of SHEETS) {
  test(`${name}: the × also works when the finger slips, and the bar can be swiped down`, async ({ page }) => {
    await page.goto(path);
    const dialog = page.locator(`dialog${sheet}[open]`);
    const open = async (): Promise<{ x: number; y: number; height: number }> => {
      await page.locator(opener).first().tap();
      await expect(dialog).not.toHaveClass(/is-moving/);
      const box = await dialog.boundingBox();
      if (!box) throw new Error("The window is not there");
      return { x: 180, y: box.y + 12, height: box.height };
    };
    const address = page.url();

    let bar = await open();
    const cross = await dialog.locator(".pop-window-close, .sheet-close").boundingBox();
    if (!cross) throw new Error("There is no ×");
    await swipe(page, cross.x + cross.width / 2, cross.y + cross.height / 2, 20);
    await expect(dialog).toHaveCount(0);

    bar = await open();
    await swipe(page, bar.x, bar.y, 40); // Not far enough: it goes back.
    await expect.poll(async () => (await dialog.boundingBox())?.y).toBeCloseTo(bar.y - 12, 0);
    await swipe(page, bar.x, bar.y, bar.height * 0.4);
    await expect(dialog).toHaveCount(0);

    // Not half open the next time, and still the same page.
    const again = await open();
    expect(again.y).toBeCloseTo(bar.y, 0);
    expect(page.url()).toBe(address);
  });
}
