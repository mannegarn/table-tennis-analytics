import { isActive, MAX_SURE_RD } from "@/stats/players";
import { expect, first, leaderboard, loadLines, test } from "./site";

const rows = ".board-men .row";

test("a sort is kept in the address and after a reload", async ({ page }) => {
  await page.goto("?show=men");
  await page.getByRole("button", { name: /^Sort by Matches/ }).click();
  await expect(page).toHaveURL(/sort=matches/);
  await page.reload();
  await expect(page.getByRole("button", { name: /^Sort by Matches/ })).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(rows)).toHaveCount(50);
});

test("filters in the address are read back", async ({ page }) => {
  const query = "?show=men&sort=age&hand=Left&min=20";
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

test("on a phone, Esc closes the filter menu with text in its search, and a slider let go outside does not", async ({
  page,
  isMobile,
}) => {
  test.skip(!isMobile, "A computer has a panel beside the lists, without a dimmed page around it.");
  await page.goto("");
  await page.getByRole("button", { name: "Filters" }).click();
  const sheet = page.getByRole("dialog", { name: "Filters" });
  const slider = await sheet.getByRole("slider").first().boundingBox();
  const { x, y, width, height } = slider ?? { x: 0, y: 0, width: 0, height: 0 };
  await page.mouse.move(x + width / 2, y + height / 2);
  await page.mouse.down();
  await page.mouse.move(200, 10, { steps: 4 });
  await page.mouse.up();
  await expect(sheet).toBeVisible();
  await sheet.getByRole("searchbox").fill("ger");
  await page.keyboard.press("Escape");
  await expect(sheet).toBeHidden();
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
      if (this.closest(".pop-window")) {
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
    await expect(page.locator(rows)).toHaveCount(50);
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

for (const query of ["", "sort=peak_rating", "sort=win_pct&min=1&inactive=show", "sort=trend&dir=asc"]) {
  test(`the text under Men and Women has the same height for both on a phone: ${query}`, async ({ page }) => {
    for (const width of [320, 360, 390, 412]) {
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
      expect(lines[0], `at ${width}px`).toBe(lines[1]);
      if (width >= 360) expect(lines[0], `at ${width}px`).toBe(1);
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

test("the photo and the row open the window, and the photo has the focus after it", async ({ page }) => {
  await page.goto("?show=men");
  const row = page.locator(rows).filter({ hasText: first.name });
  const photo = row.getByRole("button", { name: `Summary of ${first.name}` });
  const popup = page.getByRole("dialog", { name: first.name });
  for (const part of [photo, row.locator(".rating"), row.locator(".win-pct"), row.locator(".rank")]) {
    await part.click();
    await expect(popup).toBeVisible();
    await popup.getByRole("button", { name: "Close" }).click();
    await expect(popup).toBeHidden();
    await expect(photo).toBeFocused();
  }
  await expect.poll(() => page.evaluate(() => history.state?.popup ?? null)).toBeNull();
  await photo.press("Enter");
  await expect(popup).toBeVisible();
  await page.goBack();
  await expect(popup).toBeHidden();
  await expect(photo).toBeFocused();
});

test("the name opens the player's page, and Back returns to the same spot", async ({ page }) => {
  await page.goto("?show=men");
  await loadLines(page, page.locator(rows), 70);
  const row = page.locator(rows).nth(69);
  await row.scrollIntoViewIfNeeded();
  const before = await page.evaluate(() => window.scrollY);
  expect(before).toBeGreaterThan(1000);
  const name = row.locator(".name a");
  const text = (await name.textContent()) ?? "";
  await name.click();
  await expect(page).toHaveURL(/player\?player=/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(text);
  await page.goBack();
  await expect(row).toBeInViewport();
  await expect(page.getByRole("dialog")).toBeHidden();
  expect(Math.abs((await page.evaluate(() => window.scrollY)) - before)).toBeLessThan(5);
});

test("a finger has room on the name, and the rest of the row is for the window", async ({ page, isMobile }) => {
  test.skip(!isMobile, "Only with a finger.");
  for (const details of ["on", "off"]) {
    await page.goto("?show=men");
    await page.evaluate((value) => localStorage.setItem("pps-details", value), details);
    await page.reload();
    const row = page.locator(rows).nth(3);
    await expect(row).toBeVisible();
    await row.evaluate((element) => element.scrollIntoView({ block: "center" })); // Only what is on the screen can be hit.
    const share = await row.evaluate((element) => {
      const { left, top, width, height } = element.getBoundingClientRect();
      const middle = element.querySelector(".name a")?.getBoundingClientRect() ?? new DOMRect();
      const onName = (x: number, y: number): boolean =>
        Boolean(document.elementFromPoint(x, y)?.closest(".name a")) && y > top && y < top + height;
      const x = middle.left + middle.width / 2;
      const high = Array.from({ length: 80 }, (_, i) => onName(x, middle.top - 20 + i)).filter(Boolean).length;
      const cells = Array.from({ length: 400 }, (_, i) =>
        onName(left + (((i % 20) + 0.5) / 20) * width, top + ((Math.floor(i / 20) + 0.5) / 20) * height),
      );
      return { high, part: cells.filter(Boolean).length / cells.length };
    });
    expect(share.high, `height of the name, Details ${details}`).toBeGreaterThanOrEqual(32);
    expect(share.part, `part of the row, Details ${details}`).toBeLessThan(0.35);
  }
});

test("the first two players are on the first screen of a small phone", async ({ page, isMobile }) => {
  test.skip(!isMobile, "Only on a phone.");
  await page.setViewportSize({ width: 390, height: 664 });
  await page.goto("");
  await expect(page.locator(".board-men .row").nth(1)).toBeInViewport({ ratio: 1 });
});

test("on a phone, the two switches are in the filter menu", async ({ page, isMobile }) => {
  test.skip(!isMobile, "Only on a phone.");
  await page.goto("");
  const [button, sheet] = [
    page.getByRole("button", { name: /^Filters/ }),
    page.getByRole("dialog", { name: "Filters" }),
  ];
  await expect(page.locator(".controls").getByText("Show inactive")).toHaveCount(0);
  await button.click();
  await sheet.getByText("Show inactive", { exact: true }).click();
  await expect(page).toHaveURL(/inactive=show/);
  // They are not filters.
  await expect(page.locator(".filter-badge")).toBeHidden();
  await sheet.getByRole("button", { name: "Close" }).first().click();
  // The same controls, back on the table when there is room.
  await page.setViewportSize({ width: 900, height: 800 });
  const switches = page.locator(".controls").getByText("Show inactive");
  await expect(switches).toHaveCount(1);
});

for (const width of [640, 768, 1100]) {
  test(`the filter panel starts below Both / Men / Women at ${width}px, also after scrolling`, async ({
    page,
    isMobile,
  }) => {
    test.skip(isMobile, "A tablet, which the computer test covers.");
    await page.setViewportSize({ width, height: 900 });
    await page.goto("");
    await page.getByRole("button", { name: /^Filters/ }).click();
    const panel = page.getByRole("dialog", { name: "Filters" });
    const bottom = () => page.locator(".show-row").evaluate((row) => row.getBoundingClientRect().bottom);
    const top = async () => (await panel.boundingBox())?.y ?? 0;
    const atTop = await bottom();
    expect(await top()).toBeCloseTo(atTop, 0);
    await page.evaluate(() => scrollTo(0, 400));
    await expect.poll(async () => (await top()) - (await bottom())).toBeCloseTo(0, 0);
    expect(await bottom()).toBeLessThan(atTop);
    await page.evaluate(() => scrollTo(0, 0));
    await expect.poll(async () => (await top()) - (await bottom())).toBeCloseTo(0, 0);
    await panel.getByRole("button", { name: "Close" }).first().click();
    await expect(panel).toBeHidden();
  });
}

test("on a low screen the heading of a list scrolls away", async ({ page }) => {
  await page.setViewportSize({ width: 683, height: 384 });
  await page.goto("?show=men");
  const row = page.locator(".board-men .row").nth(8);
  await row.evaluate((e) => e.scrollIntoView({ block: "center" }));
  await expect(row).toBeInViewport();
  await expect(page.locator(".board-men .board-head")).not.toBeInViewport();
});

test("Back from Player details returns to the same spot in the list", async ({ page }) => {
  await page.goto("?show=men");
  await loadLines(page, page.locator(rows), 70);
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
  await expect(page.locator(".board-men .row")).toHaveCount(50);
  await expect(page.getByRole("dialog")).toBeHidden();
});

test("everyone is on the list: more come as you scroll, and a long rank stays clear of the photo", async ({ page }) => {
  test.slow(); // It scrolls through a thousand lines.
  await page.goto("?show=men");
  const lines = page.locator(rows);
  await expect(lines).toHaveCount(50);
  await expect(page.locator(".board-men .count")).toHaveText(/^[\d,]+ active players/);
  await loadLines(page, lines, 1001);
  const free = await lines.nth(1000).evaluate((row) => {
    const range = document.createRange();
    range.selectNodeContents(row.querySelector(".rank") as Element);
    const { left, right } = range.getBoundingClientRect();
    const photo = (row.querySelector(".photo") as Element).getBoundingClientRect().left;
    return left >= row.getBoundingClientRect().left && right <= photo;
  });
  expect(free).toBe(true);
});

test("a list with nobody left has a button that turns the filters off", async ({ page }) => {
  await page.goto("?min=150&age=60-");
  await expect(page.getByText("No players match these filters.").first()).toBeVisible();
  await page.getByRole("button", { name: "Clear filters" }).first().click();
  await expect(page.locator(".board-men .row")).toHaveCount(50);
  await expect(page.getByRole("button", { name: "Filters", exact: true })).toBeFocused();
});

test("the number beside a country is how many players it shows", async ({ page }) => {
  await page.goto("");
  await page.getByRole("button", { name: "Filters", exact: true }).click();
  const country = page.locator(".org-row").first();
  const count = Number(await country.locator(".org-count").textContent());
  await country.click();
  const summary = page.locator(".sheet-summary");
  await expect(country.getByRole("checkbox")).toBeChecked();
  await expect
    .poll(async () => ((await summary.textContent())?.match(/\d+/g) ?? []).reduce((sum, n) => sum + Number(n), 0))
    .toBe(count);
  await expect(country.locator(".org-count")).toHaveText(String(count));
});

test("Show inactive marks who has not played for a year, and the text under the title says all players", async ({
  page,
  isMobile,
}) => {
  await page.goto("?show=men");
  const lead = page.locator(".page-head .lead");
  await expect(lead).toContainText(isMobile ? "| active in the last year" : "| players active in the last year");
  await expect(page.locator(".is-inactive")).toHaveCount(0);
  await page.goto("?show=men&inactive=show");
  await expect(lead).toContainText("Min 5 matches | all players");
  const row = page.locator(`${rows}.is-inactive`).first();
  await loadLines(page, row, 1);
  await expect(row.locator(".inactive-tag")).toHaveText("Inactive");
  await expect(row.locator(".avatar")).toHaveCSS("opacity", "0.7");
  const latest = Date.parse(leaderboard.men.latest_match_date ?? "");
  const gone = leaderboard.men.players
    .filter((p) => p.matches >= 5)
    .slice(0, 100)
    .filter((p) => latest - Date.parse(p.last_match_date ?? "") > 365 * 24 * 60 * 60 * 1000);
  await loadLines(page, page.locator(rows), 100);
  const marked = await page
    .locator(rows)
    .evaluateAll((all) => all.slice(0, 100).filter((r) => r.matches(".is-inactive")));
  expect(marked).toHaveLength(gone.length);
});

test("L or R beside a name is the hand of the player", async ({ page }) => {
  await page.goto("?show=men&hand=Left");
  const marks = page.locator(`${rows} .hand-mark`);
  await expect(marks.first()).toHaveAttribute("title", "Left-handed");
  expect(new Set(await marks.allTextContents())).toEqual(new Set(["L"]));
  await expect(marks).toHaveCount(await page.locator(rows).count());
});

test("the text under the title is two lines on a phone", async ({ page, isMobile }) => {
  test.skip(!isMobile, "Only on a phone.");
  for (const width of [375, 390, 412]) {
    await page.setViewportSize({ width, height: 740 });
    for (const query of ["?min=150", "?min=150&month=2022-09"]) {
      await page.goto(query);
      const lead = page.locator(".page-head .lead");
      const [height, line] = await lead.evaluate((p) => [
        p.clientHeight,
        Number.parseFloat(getComputedStyle(p).lineHeight),
      ]);
      expect(height / (line ?? 1), `${query} at ${width}px`).toBeCloseTo(2, 1);
    }
  }
});

test("a rating that is less certain than most shows its ±, and the list says what that means", async ({ page }) => {
  const { players, latest_match_date } = leaderboard.women;
  const listed = players.filter((p) => p.matches >= 5 && isActive(p, latest_match_date)).slice(0, 100);
  const at = listed.findIndex((p) => Math.round(p.rd) > MAX_SURE_RD);
  expect(at).toBeGreaterThanOrEqual(0);
  await page.goto("?show=women");
  const rows = page.locator(".board-women .row");
  await loadLines(page, rows, 100);
  await expect(rows.nth(at).locator(".rd")).toBeVisible();
  await expect(rows.nth(at).locator(".rd")).toHaveText(`±${Math.round(listed[at]?.rd ?? 0)}`);
  await expect(rows.first().locator(".rd")).toBeHidden();
  await page.locator(".board-women").getByRole("button", { name: "About this list" }).click();
  await expect(page.locator(".list-info")).toContainText("± is the rating deviation: the uncertainty in a rating.");
});
