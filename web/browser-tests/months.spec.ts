import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import type { Page } from "@playwright/test";
import type { Gender, MonthData, Player } from "@/data/types";
import { formatWhole } from "@/lib/format";
import { isActive } from "@/stats/players";
import { expect, leaderboard, test } from "./site";

const GREEN = "rgb(35, 90, 71)";
const PURPLE = "rgb(72, 53, 126)";
const menRows = ".board-men .row";
const months = leaderboard.months;

/** The list of a month as the page should show it: 5 or more matches, active, in rating order. */
function usualList(month: string, gender: Gender): (Player & { rank: number })[] {
  const file = JSON.parse(
    readFileSync(resolve(import.meta.dirname, `../public/data/months/${month}.json`), "utf8"),
  ) as MonthData;
  const today = new Map(leaderboard[gender].players.map((p) => [p.player_sk, p]));
  const { player_sk, rating, rd, matches, last_match_date } = file[gender];
  return player_sk
    .map((sk, i) => ({
      ...(today.get(sk) as Player),
      rating: rating[i] ?? 0,
      rd: rd[i] ?? 0,
      matches: matches[i] ?? 0,
      last_match_date: last_match_date[i] ?? null,
    }))
    .filter((p) => p.matches >= 5 && isActive(p, file.end))
    .map((p, i) => ({ ...p, rank: i + 1 }));
}

const calendar = (page: Page) => page.locator(".month-btn");
const bar = (page: Page) => page.getByRole("group", { name: "Month of the ratings" });
const title = (page: Page) => page.getByRole("heading", { level: 1 });

async function pick(page: Page, year: string, month: string): Promise<void> {
  await calendar(page).click();
  const panel = page.getByRole("dialog", { name: "Ratings by month" });
  await panel.getByRole("button", { name: year, exact: true }).click();
  await panel.getByRole("button", { name: `${month} ${year}` }).click();
  await expect(panel).toBeHidden();
}

test("picking a month shows the lists of then, on a green table", async ({ page, isMobile }) => {
  await page.goto("");
  await expect(page.locator(".page-head")).toHaveCSS("background-color", PURPLE);
  await expect(calendar(page)).toHaveText("Past months");
  await pick(page, "2023", "May");
  await expect(title(page)).toHaveText("Ratings in May 2023");
  await expect(page.locator(".page-head .lead")).toContainText(
    isMobile ? "Glicko-2 ratings, singles up to 31 May 2023" : "from singles matches up to 31 May 2023",
  );
  await expect(page.locator(".page-head")).toHaveCSS("background-color", GREEN);
  await expect(page).toHaveURL(/\?(.*&)?month=2023-05$/);
  await expect(calendar(page)).toHaveText("May 2023");
  await expect(page.getByText("Ratings at the end of May 2023.")).toBeAttached();
  for (const gender of ["men", "women"] as const) {
    const list = usualList("2023-05", gender);
    const board = page.locator(`.board-${gender}`);
    await expect(board.locator("h2")).toContainText("May 2023");
    await expect(board.locator(".count")).toContainText(`${formatWhole(list.length)} active players`);
    await expect(board.locator(".row .name a")).toHaveText(list.slice(0, 50).map((p) => p.name));
    await expect(board.locator(".row .rating")).toHaveText(list.slice(0, 50).map((p) => formatWhole(p.rating)));
  }
});

test("the arrows go from month to month, and Back to today goes back", async ({ page }) => {
  await page.goto("?month=2023-05");
  await bar(page).getByRole("button", { name: "Next month, June 2023" }).click();
  await expect(title(page)).toHaveText("Ratings in June 2023");
  await expect(page.locator(`${menRows} .rating`).first()).toHaveText(
    formatWhole(usualList("2023-06", "men")[0]?.rating ?? 0),
  );
  await bar(page)
    .getByRole("button", { name: /^Previous month/ })
    .click();
  await bar(page)
    .getByRole("button", { name: /^Previous month/ })
    .click();
  await expect(title(page)).toHaveText("Ratings in April 2023");
  await expect(page).toHaveURL(/month=2023-04/);
  await bar(page).getByRole("button", { name: "Back to today" }).click();
  await expect(title(page)).toHaveText("Table tennis player ratings");
  await expect(page.locator(".page-head")).toHaveCSS("background-color", PURPLE);
  await expect(page).not.toHaveURL(/month=/);
  await expect(bar(page)).toBeHidden();
  await expect(calendar(page)).toBeFocused(); // The button that had the focus is gone.
  await expect(page.locator(".board h2").first()).toHaveText("Men");
});

test("the arrows stop at the first and the last month", async ({ page }) => {
  await page.goto(`?month=${months[0]}`);
  const before = bar(page).getByRole("button", { name: /^Previous month/ });
  await expect(before).toHaveAttribute("aria-disabled", "true");
  await before.click({ force: true }); // Playwright waits for a button that is off.
  await expect(page).toHaveURL(new RegExp(`month=${months[0]}`));
  await page.goto(`?month=${months.at(-1)}`);
  await expect(bar(page).getByRole("button", { name: /^Next month/ })).toHaveAttribute("aria-disabled", "true");
});

test("months without a file cannot be picked, and are ignored in the address", async ({ page }) => {
  await page.goto("");
  await calendar(page).click();
  const panel = page.getByRole("dialog", { name: "Ratings by month" });
  await expect(panel.getByRole("button", { name: "Today" })).toHaveAttribute("aria-pressed", "true");
  const [year = "", number = ""] = months[0]?.split("-") ?? [];
  await panel.getByRole("button", { name: year, exact: true }).click();
  await expect(panel.locator(".month-choice:disabled")).toHaveCount(Number(number) - 1);
  for (const month of ["2019-01", "2023-13", "2099-01", "May"]) {
    await page.goto(`?month=${month}`);
    await expect(page.locator(menRows)).toHaveCount(50);
    await expect(title(page)).toHaveText("Table tennis player ratings");
    await expect(page).not.toHaveURL(/month=/);
  }
});

test("Reload and Back keep the month, with every other setting", async ({ page }) => {
  const query = "?show=men&sort=matches&min=20&month=2023-05";
  await page.goto(query);
  await expect(page.locator(menRows)).toHaveCount(50);
  expect(new URL(page.url()).search).toBe(query);
  await page.reload();
  await expect(title(page)).toHaveText("Ratings in May 2023");
  await expect(page.getByRole("button", { name: /^Sort by Matches/ })).toHaveAttribute("aria-pressed", "true");
  await page.locator(menRows).first().locator(".rating").click();
  await page.getByRole("dialog").locator(".details-link").click();
  await expect(page).toHaveURL(/player\?player=/);
  await page.goBack();
  await expect(title(page)).toHaveText("Ratings in May 2023");
  await expect(page.locator(menRows)).toHaveCount(50);
});

test("a country and other filters work together with a month", async ({ page }) => {
  await page.goto("?show=men&org=CHN&month=2023-05");
  await expect(title(page)).toHaveText("Players from China in May 2023");
  const chinese = usualList("2023-05", "men").filter((p) => p.org === "CHN");
  await expect(page.locator(".board-men .count")).toContainText(`${chinese.length} matching players`);
  // The number stays the rank among everyone.
  await expect(page.locator(`${menRows} .rank`)).toHaveText(chinese.slice(0, 50).map((p) => String(p.rank)));
  const summary = page.locator(".country-summary");
  await expect(summary.getByRole("heading")).toHaveText(/^China in numbers\s?May 2023$/);
  await expect(
    summary
      .getByRole("row", { name: /^Players/ })
      .getByRole("cell")
      .first(),
  ).toHaveText(String(chinese.length));
  await expect(summary.getByRole("row", { name: /^Age/ })).toHaveCount(0);
  await bar(page).getByRole("button", { name: "Back to today" }).click();
  await expect(title(page)).toHaveText("Players from China");
  await expect(summary.getByRole("row", { name: /^Age/ })).toBeVisible();
});

test("a month has no ages, and they are back with today", async ({ page }) => {
  await page.goto("?show=men&sort=age&age=18-25&month=2023-05");
  await expect(page.locator(`${menRows} .name a`)).toHaveText(
    usualList("2023-05", "men")
      .slice(0, 50)
      .map((p) => p.name),
  );
  const age = page.getByRole("button", { name: /^Sort by Age/ });
  await expect(age).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^Sort by Rating/ })).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "Filters", exact: true }).click(); // Not "Filters, 1 on".
  const filters = page.getByRole("dialog", { name: "Filters" });
  await expect(filters.getByRole("heading", { name: "Matches played" })).toBeVisible();
  await expect(filters.getByRole("heading", { name: "Age" })).toHaveCount(0);
  await filters.getByRole("button", { name: "Close filters" }).click();
  await bar(page).getByRole("button", { name: "Back to today" }).click();
  await expect(age).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("button", { name: "Filters, 1 on" })).toBeVisible();
  await expect(page).toHaveURL(/sort=age&age=18-25/);
});

test("a player's window shows them as they were then", async ({ page }) => {
  await page.goto("?show=men&month=2023-05");
  const [best] = usualList("2023-05", "men");
  await page.locator(menRows).first().locator(".rating").click();
  const popup = page.getByRole("dialog", { name: best?.name });
  await expect(popup.getByText("Numbers on 31 May 2023.")).toBeVisible();
  const tile = (label: string) => popup.locator(".pop-stat").filter({ hasText: label });
  await expect(tile("Rank").locator(".pop-stat-value")).toHaveText("#1");
  await expect(tile("Matches").locator(".pop-stat-value")).toHaveText(String(best?.matches));
  await expect(popup.locator(".pop-meta")).not.toContainText("Age");
  await expect(popup.getByRole("img", { name: /on 31 May 2023 [\d,.]+, highest/ })).toBeVisible();
  const dates = await popup.locator(".pop-match-event").allTextContents();
  expect(dates).toHaveLength(5);
  for (const text of dates) expect(new Date(`${text.split(" · ")[0]} UTC`).toISOString() < "2023-06-01").toBe(true);
  await popup.getByRole("link", { name: /^Players from / }).click();
  await expect(title(page)).toHaveText(/^Players from .+ in May 2023$/);
});

test("the ± filter leaves out ratings that are less sure", async ({ page }) => {
  await page.goto("?show=men");
  const everyone = await page.locator(`${menRows} .rank`).allTextContents();
  await page.getByRole("button", { name: "Filters" }).click();
  const filters = page.getByRole("dialog", { name: "Filters" });
  const slider = filters.getByRole("slider", { name: "Highest ± of the rating" });
  await expect(slider).toHaveAttribute("aria-valuetext", "Any");
  await slider.fill("80");
  await expect(filters.getByText("± 80 or less")).toBeVisible();
  await expect(page).toHaveURL(/rd=80/);
  await expect(page.locator(".board-men .count")).toContainText("matching players");
  // Seen on the rows, also with Details off.
  const shown = await page.locator(`${menRows} .rd`).allTextContents();
  expect(shown.every((text) => Number(text.slice(1)) <= 80)).toBe(true);
  // Who is left keeps their rank, so some numbers are missing now.
  const left = await page.locator(`${menRows} .rank`).allTextContents();
  expect(left).not.toEqual(everyone);
  await page.reload();
  await expect(page.getByRole("button", { name: "Filters, 1 on" })).toBeVisible();
  await expect(page.locator(`${menRows} .rank`)).toHaveText(left);
  await page.getByRole("button", { name: "Filters, 1 on" }).click();
  await filters.getByRole("button", { name: "Clear all" }).click();
  await expect(page).not.toHaveURL(/rd=/);
});

for (const query of ["", "?org=CHN"]) {
  test(`nothing on the page moves from month to month ${query}`, async ({ page, isMobile }) => {
    test.slow(); // It opens the page and two months at four widths.
    const places = () =>
      page.evaluate(() =>
        [".page-head", ".controls", ".filter-btn", ".month-btn", ".board-men .board-head", ".board-men .rows"].map(
          (part) => {
            const { left, top, width } = document.querySelector(part)?.getBoundingClientRect() ?? new DOMRect();
            return [part, left, top + scrollY, width].map((n) => (typeof n === "number" ? Math.round(n) : n)).join(" ");
          },
        ),
      );
    for (const width of isMobile ? [320, 360, 412, 768] : [1020, 1280, 1440]) {
      await page.setViewportSize({ width, height: 800 });
      await page.goto(query);
      await expect(page.locator(menRows).first()).toBeVisible();
      const before = await places();
      await pick(page, "2022", "September"); // The longest name.
      await expect(title(page)).toContainText("September 2022");
      expect(await places(), `at ${width}px`).toEqual(before);
      await pick(page, "2023", "May");
      await expect(title(page)).toContainText("May 2023");
      expect(await places(), `at ${width}px`).toEqual(before);
      const box = await bar(page).boundingBox();
      expect(box?.x).toBeGreaterThanOrEqual(0);
      expect((box?.x ?? 0) + (box?.width ?? 0)).toBeLessThanOrEqual(width);
    }
  });
}

test("quick steps end on the last month asked for", async ({ page }) => {
  // July is slow, so it comes after August.
  await page.route("**/months/2023-07.json*", async (route) => {
    await new Promise((done) => setTimeout(done, 600));
    await route.continue();
  });
  await page.goto("?show=men&month=2023-05");
  const next = bar(page).getByRole("button", { name: /^Next month/ });
  for (let i = 0; i < 3; i++) await next.click();
  await expect(title(page)).toHaveText("Ratings in August 2023");
  await page.waitForTimeout(900);
  await expect(title(page)).toHaveText("Ratings in August 2023");
  await expect(bar(page)).toContainText("Aug 2023");
});

test("a month that arrives while a player's window is open is in the address after that", async ({ page }) => {
  await page.route("**/months/2023-06.json*", async (route) => {
    await new Promise((done) => setTimeout(done, 500));
    await route.continue();
  });
  await page.goto("?show=men&month=2023-05");
  await bar(page)
    .getByRole("button", { name: /^Next month/ })
    .click();
  await page.locator(menRows).first().locator(".rating").click();
  await expect(title(page)).toHaveText("Ratings in June 2023");
  await page.getByRole("dialog").getByRole("button", { name: "Close" }).click();
  await expect(page.getByRole("dialog")).toBeHidden();
  await expect(page).toHaveURL(/month=2023-06/);
});

test("the months next to the shown one are downloaded early, but not when saving data", async ({ page, context }) => {
  const asked: string[] = [];
  page.on("request", (request) => {
    const month = /months\/(.+)\.json/.exec(request.url())?.[1];
    if (month) asked.push(month);
  });
  await page.goto("?month=2023-05");
  await expect.poll(() => [...asked].sort()).toEqual(["2023-04", "2023-05", "2023-06"]);
  const saving = await context.newPage();
  await saving.addInitScript(() => Object.defineProperty(navigator, "connection", { value: { saveData: true } }));
  const few: string[] = [];
  saving.on("request", (request) => {
    if (request.url().includes("/months/")) few.push(request.url());
  });
  await saving.goto("?month=2023-05");
  await expect(title(saving)).toHaveText("Ratings in May 2023");
  await saving.waitForTimeout(300);
  expect(few).toHaveLength(1);
});

test("the panel works with the keyboard", async ({ page }) => {
  await page.goto("?month=2023-05");
  await calendar(page).focus();
  await page.keyboard.press("Enter");
  const panel = page.getByRole("dialog", { name: "Ratings by month" });
  await expect(panel.getByRole("button", { name: "May 2023" })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(panel.getByRole("button", { name: "June 2023" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(panel).toBeHidden();
  await expect(calendar(page)).toBeFocused();
  await page.keyboard.press("Enter");
  await panel.getByRole("button", { name: "June 2023" }).press("Enter");
  await expect(title(page)).toHaveText("Ratings in June 2023");
});

test.describe("a month that does not come", () => {
  test.use({ allowErrors: true });

  test("says so, keeps the list it had, and can be tried again", async ({ page }) => {
    await page.route("**/months/2023-06.json*", (route) => route.abort());
    await page.goto("?show=men&month=2023-05");
    await bar(page)
      .getByRole("button", { name: /^Next month/ })
      .click();
    const alert = page.getByRole("alert");
    await expect(alert).toContainText("Could not load the ratings of June 2023 right now.");
    await expect(title(page)).toHaveText("Ratings in May 2023");
    await expect(bar(page)).toContainText("May 2023");
    await expect(page).toHaveURL(/month=2023-05/);
    await expect(page.locator(".deck")).toHaveAttribute("aria-busy", "false");
    await page.unroute("**/months/2023-06.json*");
    await alert.getByRole("button", { name: "Try again" }).click();
    await expect(title(page)).toHaveText("Ratings in June 2023");
    await expect(alert).toHaveCount(0);
    await expect(bar(page).getByRole("button", { name: /^Jun 2023/ })).toBeFocused();
  });

  test("shows today when the page starts with it, and Reload tries it again", async ({ page }) => {
    await page.route("**/months/2023-05.json*", (route) => route.abort());
    await page.goto("?show=men&month=2023-05");
    await expect(page.getByRole("alert")).toContainText("Could not load the ratings of May 2023 right now.");
    await expect(title(page)).toHaveText("Table tennis player ratings");
    await expect(page.locator(menRows)).toHaveCount(50);
    // Closing the player window is a step back. The month has to survive that.
    await page.locator(menRows).first().locator(".rating").click();
    await expect(page.locator(".pop-stats")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.locator(".pop-stats")).toBeHidden();
    await expect.poll(() => page.evaluate(() => history.state?.popup ?? null)).toBeNull();
    await expect(page).toHaveURL(/month=2023-05/);
    await page.unroute("**/months/2023-05.json*");
    await page.reload();
    await expect(title(page)).toHaveText("Ratings in May 2023");
  });
});
