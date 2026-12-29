// The lists of the Countries and Leagues pages: men, women or both, as on the Ratings page.

import type { LeaguesData } from "@/data/types";
import { formatWhole } from "@/lib/format";
import { expect, readData, showTop, test } from "./site";

const leagues = readData<LeaguesData>("leagues.json");

for (const path of ["countries", "leagues"]) {
  test(`${path}: men, women or both, and a reload keeps it`, async ({ page, isMobile }) => {
    await page.goto(path);
    const button = (name: string) => page.locator(".show-toggle").getByRole("button", { name, exact: true });
    const [men, women] = [page.locator(".board-men"), page.locator(".board-women")];
    await expect(button("Both")).toBeVisible({ visible: !isMobile });
    await expect(button(isMobile ? "Men" : "Both")).toHaveAttribute("aria-pressed", "true");
    await expect(men.locator(".row").first()).toBeInViewport();

    await button("Women").click();
    await expect(page).toHaveURL(/show=women/);
    await expect(men).toHaveClass(/is-back/);
    await expect(women).not.toHaveClass(/is-back/);
    await page.reload();
    await expect(button("Women")).toHaveAttribute("aria-pressed", "true");
    await expect(women.locator(".row").first()).toBeInViewport();

    await women.getByRole("button", { name: "Show men" }).click();
    await expect(page).toHaveURL(/show=men/);
    await expect(women).toHaveClass(/is-back/);
  });

  test(`${path}: nothing in a line is cut or runs into the number`, async ({ page, isMobile }) => {
    for (const width of isMobile ? [320, 360, 412, 768] : [1020, 1280]) {
      await page.setViewportSize({ width, height: 800 });
      await page.goto(path);
      const lines = page.locator(
        ".board-men .row :is(.ranked-name, .ranked-line, small, .rating-range, .ranked-value)",
      );
      await expect(lines.first()).toBeVisible();
      const cut = await lines.evaluateAll((all) => all.filter((e) => e.scrollWidth > e.clientWidth).length);
      expect(cut, `lines cut at ${width}px`).toBe(0);
    }
  });
}

test("Countries: the button shows more of both lists, and Back finds them and the place again", async ({ page }) => {
  await page.goto("countries");
  const rows = (gender: string) => page.locator(`.board-${gender} .row`);
  await expect(rows("men")).toHaveCount(20);
  await expect(rows("women")).toHaveCount(20);
  await page.getByRole("button", { name: "Show 50" }).click();
  await expect(rows("men")).toHaveCount(50);
  await expect(rows("women")).toHaveCount(50);
  await expect(showTop(page, "50")).toHaveAttribute("aria-pressed", "true");
  const row = rows("men").nth(35);
  await row.scrollIntoViewIfNeeded();
  const place = await page.evaluate(() => Math.round(scrollY));
  await row.locator(".ranked-name").click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Players from");
  await page.goBack();
  await expect(rows("men")).toHaveCount(50);
  await expect.poll(() => page.evaluate(() => Math.round(scrollY))).toBe(place);
});

test("Leagues: with the keyboard, the last step goes on to the first new line", async ({ page }) => {
  await page.goto("leagues?show=men");
  const rows = page.locator(".board-men .row");
  await page.getByRole("button", { name: "Show all" }).press("Enter");
  await expect(rows).toHaveCount(leagues.men.length);
  await expect(page.locator(".more-btn")).toBeHidden();
  await expect(rows.nth(20).locator("a")).toBeFocused();
});

test("Leagues: another order is kept in the address, with its own number", async ({ page }) => {
  await page.goto("leagues?show=men");
  const top = page.locator(".board-men .row").first();
  const best = (key: "match_average" | "average") => formatWhole(Math.max(...leagues.men.map((row) => row[key])));
  await expect(top.locator(".ranked-value")).toHaveText(best("match_average"));
  await page.getByRole("button", { name: "Average player" }).click();
  await expect(page).toHaveURL(/show=men&sort=average/);
  await expect(top.locator(".ranked-value")).toHaveText(best("average"));
  await page.reload();
  await expect(top.locator(".ranked-value")).toHaveText(best("average"));
});

// About 60 pages to open, so the work is split into parts that run side by side.
const PARTS = 4;
for (let part = 0; part < PARTS; part++) {
  test(`Leagues: every competition opens its own events, part ${part + 1}`, async ({ page, isMobile }) => {
    test.skip(isMobile, "The links are the same.");
    await page.goto("leagues?top=all");
    const rows = page.locator(".ranked-name");
    await expect(rows).toHaveCount(leagues.men.length + leagues.women.length);
    const all = await rows.evaluateAll((links) =>
      links.map((a) => ({ href: (a as HTMLAnchorElement).href, name: a.textContent ?? "" })),
    );
    // Men and women share most links. Each is opened once.
    const links = [...new Map(all.map((link) => [link.href, link])).values()];
    for (const { href, name } of links.filter((_, i) => i % PARTS === part)) {
      await page.goto(href);
      expect(new URL(href).searchParams.get("in")).toBe(name);
      // The menu falls back to "All competitions" for a name it does not know.
      const chosen = page.getByLabel("Competition").locator("option:checked");
      await expect(chosen, href).not.toHaveText("All competitions");
    }
  });
}

test("Countries: a country opens its players, and says the same number of them", async ({ page }) => {
  await page.goto("countries?show=men");
  const row = page.locator(".board-men .row").first();
  const name = (await row.locator(".ranked-name").textContent()) ?? "";
  const players = /^([\d,]+) players/.exec((await row.locator("small").textContent()) ?? "")?.[1];
  await row.locator(".ranked-name").click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(`Players from ${name}`);
  await expect(page.locator(".board-men .count")).toContainText(`${players} matching players`);
});
