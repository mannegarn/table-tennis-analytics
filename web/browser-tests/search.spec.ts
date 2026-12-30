// The search in the top bar: players, countries, leagues and events, from every page.

import type { Locator, Page } from "@playwright/test";
import { expect, first, pickPlayer, test } from "./site";

const findWindow = (page: Page): Locator => page.getByRole("dialog", { name: "Search" });
const findButton = (page: Page): Locator => page.getByRole("button", { name: "Search", exact: true });
const box = (page: Page): Locator => findWindow(page).getByRole("combobox");
const group = (page: Page, name: string): Locator => findWindow(page).getByRole("group", { name });

/** Open the search on a page that needs neither file itself. */
async function search(page: Page, text: string): Promise<void> {
  await page.goto("finals");
  await findButton(page).click();
  await box(page).fill(text);
}

test("the search button finds a player from another page, and Back returns without the window", async ({ page }) => {
  await page.goto("records");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await findButton(page).click();
  await expect(box(page)).toBeFocused();
  await pickPlayer(page, first);
  await expect(page).toHaveURL(new RegExp(`player\\?player=${first.player_sk}$`));
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(first.name);
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Records");
  await expect(findWindow(page)).toBeHidden();
});

test("a country opens its players on the Ratings page", async ({ page }) => {
  await search(page, "germany");
  // The whole name of a country: before the players from there.
  await expect(findWindow(page).getByRole("group").first()).toHaveAccessibleName("Countries");
  await group(page, "Countries").getByRole("option").first().click();
  await expect(page).toHaveURL(/\?org=GER$/);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Germany");
});

test("a league opens its events", async ({ page }) => {
  await search(page, "bundesliga");
  await group(page, "Leagues").getByRole("option", { name: "Bundesliga" }).first().click();
  await expect(page).toHaveURL(/events\?league=German\+competitions&in=Bundesliga$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Bundesliga");
});

test("an event is found by its place and year, and opens its own page", async ({ page }) => {
  await search(page, "champions 2024 macao");
  const option = group(page, "Events").getByRole("option").first();
  const name = await option.locator(".s-name").innerText();
  expect(name).toMatch(/Champions.*2024/);
  await option.click();
  await expect(page).toHaveURL(/event\?id=/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(name);
});

test("the arrow keys go through all groups, and Enter opens the one that is lit up", async ({ page }) => {
  await search(page, "china");
  await expect(group(page, "Events")).toBeVisible();
  await expect(group(page, "Countries")).toBeVisible();
  const options = findWindow(page).getByRole("option");
  const count = await options.count();
  for (let i = 0; i < count; i++) {
    await expect(options.nth(i)).toHaveAttribute("aria-selected", "true");
    // Not 1: the last one can be half a pixel short.
    await expect(options.nth(i)).toBeInViewport({ ratio: 0.95 });
    await expect(box(page)).toHaveAttribute("aria-activedescendant", (await options.nth(i).getAttribute("id")) ?? "");
    await box(page).press("ArrowDown");
  }
  // Round to the first, and back to the last.
  await expect(options.first()).toHaveAttribute("aria-selected", "true");
  await box(page).press("ArrowUp");
  const href = (await options.last().getAttribute("href")) ?? "none";
  await box(page).press("Enter");
  await expect(page).toHaveURL(new URL(href, page.url()).href);
});

test("Ctrl+click opens a result in a new tab, and the results stay", async ({ page, context, isMobile }) => {
  test.skip(isMobile, "Only with a mouse and a keyboard.");
  await search(page, first.name);
  const newTab = context.waitForEvent("page");
  await findWindow(page)
    .getByRole("option", { name: first.name })
    .first()
    .click({ modifiers: ["Control"] });
  await expect((await newTab).getByRole("heading", { level: 1 })).toHaveText(first.name);
  await expect(findWindow(page).getByRole("option").first()).toBeVisible();
  expect(page.url()).toMatch(/finals(\?|$)/);
});

test("the search says when nothing is found", async ({ page }) => {
  await search(page, "qqqq");
  await expect(findWindow(page).getByText("Nothing found.").first()).toBeVisible();
  await expect(findWindow(page).getByRole("option")).toHaveCount(0);
});

test("the / key opens the search, and only the keyboard is needed", async ({ page }) => {
  await page.goto("about");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  for (const combination of ["Control+/", "Alt+/", "Meta+/"]) await page.keyboard.press(combination);
  await expect(findWindow(page)).toHaveCount(0);
  await page.keyboard.press("/");
  await expect(box(page)).toBeFocused();
  await expect(box(page)).toHaveValue("");
  await box(page).pressSequentially(first.name);
  await expect(findWindow(page).getByRole("option", { name: first.name }).first()).toBeVisible();
  await box(page).press("Enter");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(first.name);
});

test("the / key is a normal letter in a field", async ({ page }) => {
  await page.goto("events");
  const field = page.getByRole("searchbox");
  await field.pressSequentially("a/b");
  await expect(field).toHaveValue("a/b");
  await expect(findWindow(page)).toHaveCount(0);
});

test("Esc, Close and a tap outside close the search, and the focus is back on the button", async ({ page }) => {
  await page.goto("finals");
  const size = page.viewportSize() ?? { width: 0, height: 0 };
  const ways = [
    () => page.keyboard.press("Escape"),
    () => findWindow(page).getByRole("button", { name: "Close" }).click(),
    () => page.mouse.click(size.width / 2, size.height - 4),
  ];
  for (const close of ways) {
    await findButton(page).click();
    await box(page).fill(first.name);
    await expect(findWindow(page).getByRole("option").first()).toBeVisible();
    await close();
    await expect(findWindow(page)).toBeHidden();
    await expect(findButton(page)).toBeFocused();
  }
  // Empty again at the next opening.
  await findButton(page).click();
  await expect(box(page)).toHaveValue("");
});

test("a double click on the button opens the search, and it stays open", async ({ page }) => {
  await page.goto("finals");
  await findButton(page).dblclick({ delay: 20 });
  await expect(findWindow(page)).toBeVisible();
});

test("the players are only downloaded for a search, and the events do not wait for them", async ({ page }) => {
  let asked = 0;
  let send = (): void => undefined;
  const sent = new Promise<void>((resolve) => {
    send = resolve;
  });
  await page.route("**/data/leaderboard.json", async (route) => {
    asked += 1;
    await sent;
    await route.continue();
  });
  await page.goto("finals");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  expect(asked).toBe(0);
  await findButton(page).click();
  const loading = findWindow(page).getByText("Loading players and countries…");
  await expect(loading).toBeVisible();
  await box(page).fill("china");
  await expect(group(page, "Events")).toBeVisible();
  await expect(group(page, "Players")).toHaveCount(0);
  // A result chosen with the arrow keys stays chosen when more come.
  await box(page).press("ArrowDown");
  const chosen = findWindow(page).locator("[aria-selected=true]");
  const href = (await chosen.getAttribute("href")) ?? "none";
  send();
  await expect(group(page, "Players")).toBeVisible();
  await expect(loading).toHaveCount(0);
  await expect(chosen).toHaveAttribute("href", href);
  expect(asked).toBe(1);
});

test("the results end above the keyboard of a phone and scroll", async ({ page, isMobile }) => {
  test.skip(!isMobile, "Only with a keyboard on the screen.");
  await page.goto("finals");
  await findButton(page).click();
  // The keyboard takes about half of the screen.
  await page.setViewportSize({ width: 375, height: 380 });
  await box(page).fill("china");
  await expect(group(page, "Players")).toBeVisible();
  await expect(group(page, "Events")).toBeVisible();
  const place = await findWindow(page).boundingBox();
  expect((place?.y ?? 0) + (place?.height ?? 0)).toBeLessThanOrEqual(380);
  const last = findWindow(page).getByRole("option").last();
  await last.scrollIntoViewIfNeeded();
  await expect(last).toBeInViewport({ ratio: 1 });
  await expect(box(page)).toBeInViewport({ ratio: 1 });
});

test.describe("a search with a file missing", () => {
  test.use({ allowErrors: true });

  for (const { file, missing, still } of [
    { file: "leaderboard.json", missing: "players and countries", still: "Events" },
    { file: "about.json", missing: "leagues and events", still: "Players" },
  ]) {
    test(`says so for ${file}, finds the rest, and "Try again" works`, async ({ page }) => {
      await page.route(`**/data/${file}`, (route) => route.abort());
      await search(page, "china");
      const alert = findWindow(page).getByRole("alert");
      await expect(alert).toContainText(`Could not load the ${missing}.`);
      await expect(group(page, still)).toBeVisible();
      await page.unroute(`**/data/${file}`);
      await findWindow(page).getByRole("button", { name: "Try again" }).click();
      await expect(alert).toHaveCount(0);
      await expect(box(page)).toBeFocused();
      for (const each of ["Players", "Events"]) await expect(group(page, each)).toBeVisible();
    });
  }
});
