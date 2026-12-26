import { expect, first, test } from "./site";

const rows = ".board-men .row";

test("a sort is kept in the address and after a reload", async ({ page }) => {
  await page.goto("?show=men");
  await page.getByRole("button", { name: /^Sort by Matches/ }).click();
  await expect(page).toHaveURL(/sort=matches/);
  await page.reload();
  await expect(page.getByRole("button", { name: /^Sort by Matches/ })).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(rows)).toHaveCount(20);
});

test("filters in the address are read back", async ({ page }) => {
  const query = "?show=men&top=50&sort=age&hand=Left&min=20";
  await page.goto(query);
  await expect(page.getByRole("button", { name: "Filters, 2 on" })).toBeVisible();
  expect(new URL(page.url()).search).toBe(query);
});

test("the filter menu filters the lists", async ({ page }) => {
  await page.goto("?show=men");
  const count = page.locator(".board-men .count");
  await expect(count).toContainText("active players");
  await page.getByRole("button", { name: "Filters" }).click();
  await page.getByRole("button", { name: "Defender" }).click();
  await expect(count).toContainText("matching players");
  await expect(page).toHaveURL(/style=Defender/);
});

test("a double click on a photo opens the window, and it stays open", async ({ page }) => {
  await page.goto("");
  await page.locator(".row .avatar").first().dblclick({ delay: 20 });
  await page.waitForTimeout(700); // Longer than opening and closing take.
  await expect(page.getByRole("dialog")).toBeVisible();
});

test("the window opens and closes with motion the graphics card can do alone", async ({ page }) => {
  // A border-radius in these steps once made phones draw the window again on every frame.
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.addInitScript(() => {
    const animate = Element.prototype.animate;
    const seen = new Set<string>();
    Object.assign(window, { seen });
    Element.prototype.animate = function (frames, options) {
      if (this.closest(".player-pop")) {
        for (const frame of frames as Keyframe[]) for (const name of Object.keys(frame)) seen.add(name);
      }
      return animate.call(this, frames, options);
    };
  });
  await page.goto("?show=men");
  await page.locator(rows).first().locator(".rating").click();
  const popup = page.getByRole("dialog");
  await expect(popup.locator(".pop-match")).toHaveCount(5);
  await expect(popup).not.toHaveClass(/is-moving/);
  await popup.getByRole("button", { name: "Close" }).click();
  await expect(popup).toBeHidden();
  const names = await page.evaluate(() => [...(window as unknown as { seen: Set<string> }).seen].sort());
  expect(names).toEqual(["offset", "opacity", "transform"]);
});

for (const details of ["on", "off"]) {
  test(`the peak date is never cut or split on a narrow phone, with Details ${details}`, async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 740 });
    await page.addInitScript((value) => localStorage.setItem("pps-details", value), details);
    await page.goto("?show=men&sort=peak_rating");
    await expect(page.locator(rows)).toHaveCount(20);
    const wrong = await page.locator(`${rows} .meta`).evaluateAll((metas) =>
      metas.flatMap((meta) => {
        // Where the letters of the date are, whatever they are wrapped in.
        const texts = document.createTreeWalker(meta, NodeFilter.SHOW_TEXT);
        for (let text = texts.nextNode(); text; text = texts.nextNode()) {
          const start = text.textContent?.indexOf("(") ?? -1;
          if (start < 0) continue;
          const range = document.createRange();
          range.setStart(text, start);
          range.setEnd(text, text.textContent?.length ?? 0);
          const lines = new Set([...range.getClientRects()].map((r) => Math.round(r.top))).size;
          const cut = range.getBoundingClientRect().right > meta.getBoundingClientRect().right + 0.5;
          return lines === 1 && !cut ? [] : [text.textContent];
        }
        return ["no date"];
      }),
    );
    expect(wrong).toEqual([]);
  });
}

for (const query of ["top=100", "sort=peak_rating", "top=100&sort=win_pct&min=1&inactive=show", "sort=trend&dir=asc"]) {
  test(`the line under Men and Women is always two lines on a phone: ${query}`, async ({ page }) => {
    for (const width of [320, 360, 412]) {
      await page.setViewportSize({ width, height: 740 });
      await page.goto(`?show=men&${query}`);
      await expect(page.locator(rows).first()).toBeVisible();
      const lines = await page.locator(".count").evaluateAll((counts) =>
        counts.map((count) => {
          // The lines of the text itself, not the boxes around it.
          const tops = new Set<number>();
          const texts = document.createTreeWalker(count, NodeFilter.SHOW_TEXT);
          for (let text = texts.nextNode(); text; text = texts.nextNode()) {
            const range = document.createRange();
            range.selectNodeContents(text);
            for (const rect of range.getClientRects()) tops.add(Math.round(rect.top));
          }
          return tops.size;
        }),
      );
      expect(lines, `at ${width}px`).toEqual([2, 2]);
    }
  });
}

test("a filter value that nobody has is ignored", async ({ page }) => {
  await page.goto("?style=Foo&org=ger");
  await expect(page.locator(".row").first()).toBeVisible();
});

test("a player opens in a window with a chart, and Back closes it", async ({ page }) => {
  await page.goto("?show=men");
  await page.locator(rows).filter({ hasText: first.name }).locator(".rating").click();
  const popup = page.getByRole("dialog", { name: first.name });
  await expect(popup.locator("canvas")).toBeVisible();
  await expect(popup.locator(".pop-match")).toHaveCount(5);
  await page.goBack();
  await expect(popup).toBeHidden();
  await expect(page.locator(rows).first()).toBeVisible();
});

test("Back from Player details returns to the same spot in the list", async ({ page }) => {
  await page.goto("?show=men&top=100");
  const row = page.locator(rows).nth(69);
  await row.scrollIntoViewIfNeeded();
  const before = await page.evaluate(() => window.scrollY);
  expect(before).toBeGreaterThan(1000);
  await row.locator(".rating").click();
  await page.getByRole("dialog").locator(".details-link").click();
  await expect(page).toHaveURL(/player\?player=/);
  await page.goBack();
  await expect(row).toBeInViewport();
  await expect(page.getByRole("dialog")).toBeHidden();
  expect(Math.abs((await page.evaluate(() => window.scrollY)) - before)).toBeLessThan(5);
});

test("the numbers on the top 3 balls are dark", async ({ page }) => {
  // The build once loaded the stylesheets in another order than "npm run dev" and made them light red.
  await page.goto("?show=men");
  await expect(page.locator(`${rows}.rank-1 .rank`)).toHaveCSS("color", "rgb(61, 23, 0)");
  await expect(page.locator(`${rows}.rank-2 .rank`)).toHaveCSS("color", "rgb(42, 29, 59)");
});

test("a latest match in the window opens the two players side by side, and Back returns", async ({ page }) => {
  await page.goto("?show=men");
  await page.locator(".board-men .row").filter({ hasText: first.name }).locator(".rating").click();
  const popup = page.getByRole("dialog", { name: first.name });
  const matches = popup.locator(".pop-matches a");
  await expect(matches).toHaveCount(5);
  // "4–1 vs LIN Shidong (CHN)"
  const opponent = /vs (.+?)(?: \([A-Z]+\))?$/.exec(
    (await matches.first().locator(".pop-match-who").textContent()) ?? "",
  )?.[1];
  await matches.first().click();
  await expect(page.locator(".card")).toHaveCount(2);
  await expect(page.locator(".card").first()).toContainText(first.name);
  await expect(page.locator(".card").last()).toContainText(opponent ?? "no opponent");
  await page.goBack();
  await expect(page.locator(".board-men .row")).toHaveCount(20);
  await expect(page.getByRole("dialog")).toBeHidden();
});
