import type { BestData } from "@/data/types";
import { expect, readData, test } from "./site";

const best = readData<BestData>("best.json");

test("Best against: a list is one tap away, stays in the address, and Back returns to it", async ({ page }) => {
  await page.goto("best");
  await page.getByRole("button", { name: "Finals" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Win rates in finals");
  await expect(page).toHaveURL(/best\?list=finals$/);
  // Two groups of buttons, but one choice.
  await expect(page.locator('.best-choice [aria-pressed="true"]')).toHaveText(["Finals"]);

  const first = page.locator(".board-men .fact-row").first();
  const name = await first.locator(".flag-name").textContent();
  await first.locator(".fact-name").click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(name ?? "");
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Win rates in finals");
});

test("Best against: only left-handers have the list of differences", async ({ page }) => {
  await page.goto("best");
  const differences = page.getByRole("heading", { name: "Much better against left-handers than right-handers" });
  await expect(differences).toBeVisible();
  await page.getByRole("button", { name: "Defenders" }).click();
  await expect(differences).toHaveCount(0);
  await expect(page.locator(".info-hint").last()).toContainText("choppers");
});

test("Best against: an old address with show= opens that list", async ({ page }) => {
  await page.goto("best?list=chinese-players&show=women");
  await expect(page.locator(".board-women .fact-row")).toHaveCount(10);
  await expect(page.locator(".board-men")).toHaveClass(/is-back/);
  // Another list keeps the women.
  await page.getByRole("button", { name: "Finals", exact: true }).click();
  await expect(page).toHaveURL(/list=finals&show=women$/);
  await expect(page.locator(".board-men")).toHaveClass(/is-back/);
});

test("Best against: 10, 20, 50 or all players, without left-handers, and the address keeps it", async ({ page }) => {
  await page.goto("best");
  const men = page.locator(".board-men").first();
  const rows = men.locator(".fact-row");
  const all = best.lists.left_handers.men;
  await expect(rows).toHaveCount(10);
  await expect(men.getByRole("heading")).toHaveText(`Men, top 10 of ${all.length}`);

  await page.getByRole("button", { name: "20", exact: true }).click();
  await expect(rows).toHaveCount(20);
  await page.locator(".switch", { hasText: "Hide left-handers" }).click();
  const others = all.filter((row) => !row.own_group);
  expect(others.length).toBeLessThan(all.length);
  await expect(men.getByRole("heading")).toHaveText(`Men, top 20 of ${others.length}`);
  await expect(rows.first()).toHaveAttribute("data-player", others[0]?.player ?? "");
  await expect(page).toHaveURL(/top=20&own=hide$/);

  await page.reload();
  await expect(rows).toHaveCount(20);
  await expect(page.getByRole("switch", { name: "Hide left-handers" })).toBeChecked();

  // The last player is there after scrolling, and another list starts with its own usual choice.
  await page.getByRole("button", { name: "All", exact: true }).click();
  await expect(async () => {
    await page.mouse.wheel(0, 4000);
    await expect(rows).toHaveCount(others.length, { timeout: 200 });
  }).toPass();
  await page.getByRole("button", { name: "Chinese players" }).click();
  await expect(page.getByRole("switch", { name: "Hide Chinese players" })).toBeChecked();
  await expect(page).toHaveURL(/list=chinese-players&top=all$|top=all&list=chinese-players$/);
  await page.getByRole("button", { name: "Finals", exact: true }).click();
  await expect(page.getByRole("switch", { name: /^Hide/ })).toHaveCount(0);
});

for (const list of ["left_handers", "deciders", "deuce"] as const) {
  test(`Best against: a line opens the matches behind it (${list})`, async ({ page }) => {
    const addresses = { left_handers: "left-handers", deciders: "deciding-sets", deuce: "sets-at-deuce" };
    await page.goto(`best?list=${addresses[list]}`);
    const [row] = best.lists[list].men;
    if (!row) throw new Error("Nobody is on the list.");
    await page.locator(".board-men .fact-row").first().locator(".num").click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByRole("heading", { level: 2 })).toHaveText(best.players[row.player]?.name ?? "");
    await expect(dialog.getByRole("heading", { level: 3 })).toContainText(`${row.played} `);
    const lines = dialog.locator("a.pop-match");
    await expect(lines).not.toHaveCount(0);
    if (list !== "deuce") {
      // Every match is there after scrolling, with as many wins as the list says.
      await expect(async () => {
        await dialog.locator(".player-pop").evaluate((box) => box.scrollTo(0, box.scrollHeight));
        await expect(lines).toHaveCount(row.played, { timeout: 200 });
      }).toPass();
      await expect(dialog.locator(".result-W")).toHaveCount(row.won);
    } else {
      await expect(lines.first()).toContainText(/Won \d of \d/);
    }
  });
}

test("Best against: Back from a match returns to the window at the same place, and closes it next", async ({
  page,
}) => {
  await page.goto("best?top=20");
  await page.locator(".board-men .fact-row").nth(12).locator(".photo").click();
  const dialog = page.getByRole("dialog");
  const box = dialog.locator(".player-pop");
  await expect(dialog.locator("a.pop-match")).not.toHaveCount(0);
  await box.evaluate((node) => node.scrollTo(0, 700));
  const before = await box.evaluate((node) => node.scrollTop);
  expect(before).toBeGreaterThan(300);
  await dialog.locator("a.pop-match").nth(14).click();
  await expect(page).toHaveURL(/h2h/);
  await page.goBack();
  await expect(dialog).toBeVisible();
  await expect.poll(() => box.evaluate((node) => node.scrollTop)).toBe(before);
  await page.goBack();
  await expect(dialog).toBeHidden();
  await expect(page).toHaveURL(/best\?top=20$/);
});

test("Best against: Player details in the window opens their page", async ({ page }) => {
  await page.goto("best");
  await page.locator(".board-men .photo").first().click();
  await page
    .getByRole("dialog")
    .getByRole("link", { name: /^Player details/ })
    .click();
  await expect(page).toHaveURL(new RegExp(`player\\?player=${best.lists.left_handers.men[0]?.player}`));
});

test.describe("without the history of a player", () => {
  test.use({ allowErrors: true });
  test("Best against: the window says so and can try again", async ({ page }) => {
    await page.route("**/data/history/**", (route) => route.abort());
    await page.goto("best");
    await page.locator(".board-men .photo").first().click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByText("Could not load the rating history right now.")).toBeVisible();
    await page.unroute("**/data/history/**");
    await dialog.getByRole("button", { name: /again|retry/i }).click();
    await expect(dialog.locator("a.pop-match")).not.toHaveCount(0);
  });
});

for (const width of [1280, 1024, 900, 768, 390, 360]) {
  test(`Best against: another choice does not move the buttons at ${width}px`, async ({ page, isMobile }) => {
    test.skip(isMobile, "The computer test covers every width.");
    await page.setViewportSize({ width, height: 800 });
    await page.goto("best");
    const button = page.getByRole("button", { name: "Defenders" });
    const before = await button.boundingBox();
    for (const name of ["Chinese players", "Deciding sets", "Penholders"]) {
      await page.getByRole("button", { name }).click();
      expect(await button.boundingBox()).toEqual(before);
    }
  });
}

for (const width of [1440, 1280, 1100, 1024, 900, 860, 768]) {
  test(`Ratings: every page link is in view at ${width}px`, async ({ page, isMobile }) => {
    test.skip(isMobile, "Phones scroll the links sideways.");
    await page.setViewportSize({ width, height: 800 });
    await page.goto("");
    const links = page.locator(".topnav:not(.topnav-about)");
    await expect(page.locator(".show-toggle")).toBeVisible();
    expect(await links.evaluate((row) => row.scrollWidth - row.clientWidth)).toBeLessThanOrEqual(0);
  });
}
