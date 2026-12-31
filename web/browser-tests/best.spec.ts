import type { Page } from "@playwright/test";
import type { BestData } from "@/data/types";
import { formatSigned, formatWhole } from "@/lib/format";
import { expect, listTab, loadLines, readData, test } from "./site";

const best = readData<BestData>("best.json");

/** Choose a list: a button, or on a phone a line of the menu. */
async function pickList(page: Page, button: string, line: string): Promise<void> {
  const menu = page.getByRole("combobox", { name: "List" });
  if (await menu.isVisible()) await menu.selectOption(line);
  else await page.getByRole("button", { name: button, exact: true }).click();
}

test("Best against: a list is one tap away, stays in the address, and Back returns to it", async ({ page }) => {
  await page.goto("best");
  await pickList(page, "Finals", "In finals");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Win rates in finals");
  await expect(page).toHaveURL(/best\?list=finals$/);
  // Two groups of buttons, but one choice.
  await expect(page.locator('.best-choice:nth-child(-n + 2) [aria-pressed="true"]')).toHaveText(["Finals"]);

  const first = page.locator(".board-men .fact-row").first();
  const name = await first.locator(".flag-name").textContent();
  await first.locator(".fact-name").click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(name ?? "");
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Win rates in finals");
});

for (const { list, address, better, worse } of [
  {
    list: "left_handers",
    address: "left-handers",
    better: "Better against left-handers than right-handers",
    worse: "Worse against left-handers than right-handers",
  },
  {
    list: "penholders",
    address: "penholders",
    better: "Better against penholders than shakehand players",
    worse: "Worse against penholders than shakehand players",
  },
  {
    list: "choppers",
    address: "defenders",
    better: "Better against defenders than attackers",
    worse: "Worse against defenders than attackers",
  },
  {
    list: "chinese",
    address: "chinese-players",
    better: "Smallest drop against Chinese players",
    worse: "Biggest drop against Chinese players",
  },
] as const) {
  for (const [tab, by, title, sign] of [
    ["Better", "difference", better, 1],
    ["Worse", "worse", worse, -1],
  ] as const) {
    test(`Best against: ${tab}, with the same choices (${address})`, async ({ page }) => {
      await page.goto(`best?list=${address}&show=women`);
      await listTab(page, tab).click();
      await expect(page).toHaveURL(new RegExp(`by=${by}`));
      await expect(page.locator(".list-intro")).toHaveText(`${title}.`);
      const { minimum, women } = best.lists[list];
      const gap = (row: (typeof women)[number]): number => Math.round((row.rate - row.other_rate) * 10) / 10;
      const expected = (hide: boolean) =>
        women
          .filter((row) => row.other_played >= minimum && (list === "chinese" || gap(row) * sign > 0))
          .filter((row) => !(hide && row.own_group));
      const rows = page.locator(".board-women .fact-row");
      const count = page.locator(".board-women .count");
      const hide = page.getByRole("switch", { name: /^Hide / });
      for (const hidden of [true, false]) {
        await hide.setChecked(hidden, { force: true });
        const all = expected(hidden);
        await loadLines(page, rows, all.length);
        await expect(rows).toHaveCount(all.length);
        await expect(count).toContainText(`${formatWhole(all.length)} players`);
        const shown = await rows.locator(".fact-value").allTextContents();
        expect(shown).toEqual(
          all
            .map(gap)
            .sort((a, b) => sign * (b - a))
            .map(formatSigned),
        );
      }
      // The switch is the same behind the other tab.
      await hide.setChecked(true, { force: true });
      await listTab(page, "Win rate").click();
      await expect(hide).toBeChecked();
      await expect(count).toContainText(`${women.filter((row) => !row.own_group).length} players`);
      await rows.first().locator(".num").last().click();
      await expect(page.getByRole("dialog")).toBeVisible();
    });
  }
}

test("Best against: no differences for finals, where they are mostly luck", async ({ page }) => {
  await page.goto("best?list=finals");
  await expect(page.locator(".board-men .fact-row").first()).toBeVisible();
  for (const tab of ["Better", "Worse"]) await expect(listTab(page, tab)).toHaveCount(0);
  await pickList(page, "Defenders", "Against defenders");
  for (const tab of ["Better", "Worse"]) await expect(listTab(page, tab)).toBeVisible();
  await expect(page.locator(".info-hint").last()).toContainText("choppers");
});

test("Best against: an old address with show= opens that list", async ({ page }) => {
  await page.goto("best?list=chinese-players&show=women");
  await expect(page.locator(".board-women .fact-row").first()).toBeVisible();
  await expect(page.locator(".board-men")).toHaveClass(/is-back/);
  // Another list keeps the women.
  await pickList(page, "Finals", "In finals");
  await expect(page).toHaveURL(/list=finals&show=women$/);
  await expect(page.locator(".board-men")).toHaveClass(/is-back/);
});

test("Best against: without left-handers, and the address keeps it", async ({ page }) => {
  await page.goto("best");
  const men = page.locator(".board-men");
  const rows = men.locator(".fact-row");
  const all = best.lists.left_handers.men;
  await expect(men.locator(".count")).toContainText(`${all.length} players`);
  await page.locator(".switch", { hasText: "Hide left-handers" }).click();
  const others = all.filter((row) => !row.own_group);
  expect(others.length).toBeLessThan(all.length);
  await expect(men.locator(".count")).toContainText(`${others.length} players`);
  await expect(rows.first()).toHaveAttribute("data-player", others[0]?.player ?? "");
  await expect(page).toHaveURL(/own=hide$/);

  await page.reload();
  await expect(men.locator(".count")).toContainText(`${others.length} players`);
  await expect(page.getByRole("switch", { name: "Hide left-handers" })).toBeChecked();

  // Another list starts with its own usual choice.
  await pickList(page, "Chinese players", "Against Chinese players");
  await expect(page.getByRole("switch", { name: "Hide Chinese players" })).toBeChecked();
  await expect(page).toHaveURL(/list=chinese-players$/);
  await pickList(page, "Finals", "In finals");
  await expect(page.getByRole("switch", { name: /^Hide/ })).toHaveCount(0);
});

for (const list of ["left_handers", "deciders", "deuce"] as const) {
  test(`Best against: a line opens the matches behind it (${list})`, async ({ page }) => {
    const addresses = { left_handers: "left-handers", deciders: "deciding-sets", deuce: "sets-at-deuce" };
    await page.goto(`best?list=${addresses[list]}`);
    const [row] = best.lists[list].men;
    if (!row) throw new Error("Nobody is on the list.");
    await page.locator(".board-men .fact-row").first().locator(".fact-value").click();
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
  await page.goto("best");
  await page.locator(".board-men .fact-row").nth(12).locator(".photo").click();
  const dialog = page.getByRole("dialog");
  const box = dialog.locator(".player-pop");
  await expect(dialog.locator("a.pop-match")).not.toHaveCount(0);
  // Not left to click(): that would scroll on after we looked where we are.
  const match = dialog.locator("a.pop-match").nth(14);
  await match.scrollIntoViewIfNeeded();
  const before = await box.evaluate((node) => node.scrollTop);
  expect(before).toBeGreaterThan(300);
  await match.click();
  await expect(page).toHaveURL(/h2h/);
  await page.goBack();
  await expect(dialog).toBeVisible();
  await expect.poll(() => box.evaluate((node) => node.scrollTop)).toBe(before);
  await page.goBack();
  await expect(dialog).toBeHidden();
  await expect(page).toHaveURL(/best$/);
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
    await expect(dialog.getByText("Could not load the matches right now.")).toBeVisible();
    await page.unroute("**/data/history/**");
    await dialog.getByRole("button", { name: /again|retry/i }).click();
    await expect(dialog.locator("a.pop-match")).not.toHaveCount(0);
  });
});

for (const width of [1280, 1024, 900, 768]) {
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

for (const width of [390, 360]) {
  test(`Best against: another choice does not move the menu at ${width}px`, async ({ page, isMobile }) => {
    test.skip(isMobile, "The computer test covers every width.");
    await page.setViewportSize({ width, height: 800 });
    await page.goto("best");
    const menu = page.getByRole("combobox", { name: "List" });
    const before = await menu.boundingBox();
    const lists = await menu.locator("option").evaluateAll((all) => all.map((o) => (o as HTMLOptionElement).value));
    for (const value of lists) {
      await menu.selectOption(value);
      expect(await menu.boundingBox(), value).toEqual(before);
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

for (const [list, address, title] of [
  ["serve", "serving", "Best servers"],
  ["receive", "receiving", "Best at receiving"],
] as const) {
  test(`Best against: points when ${address}, and a line opens the Stats tab`, async ({ page }) => {
    await page.goto(`best?list=${address}`);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(title);
    const [top] = best.lists[list].men;
    if (!top) throw new Error("Nobody is on the list.");
    const row = page.locator(".board-men .fact-row").first();
    await expect(row).toContainText(`${formatWhole(top.won)} of ${formatWhole(top.played)} points won`);
    // Everyone wins more points when serving, so both lists have everyone, from the other end.
    const gaps = best.lists[list].men
      .filter((each) => each.other_played >= best.lists[list].minimum)
      .map((each) => Math.round((each.rate - each.other_rate) * 10) / 10);
    await listTab(page, "Better").click();
    await expect(row.locator(".fact-value")).toHaveText(formatSigned(Math.max(...gaps)));
    await listTab(page, "Worse").click();
    await expect(row.locator(".fact-value")).toHaveText(formatSigned(Math.min(...gaps)));
    await expect(page.locator(".board-men .count")).toContainText(`${gaps.length} players`);
    await listTab(page, "Win rate").click();
    await row.click();
    await expect(page).toHaveURL(new RegExp(`player\\?player=${top.player}&tab=stats`));
    await expect(page.getByRole("heading", { name: "Serve and receive" })).toBeVisible();
  });
}

/** Only there once make app-refresh has made player_category_ratings.parquet. */
const hasRatings = best.lists.deciders.men.some((row) => row.rating !== undefined);

for (const { list, address, value } of [
  { list: "serve", address: "serving", value: /^\d,\d{3}[+−]?\d+ ±\d+$/ },
  { list: "deciders", address: "deciding-sets", value: /^\d,\d{3}±\d+$/ },
] as const) {
  test(`Best against: the strongest, with the opponents counted (${address})`, async ({ page }) => {
    test.skip(!hasRatings, "The ratings per category are not in the data yet.");
    await page.goto(`best?list=${address}`);
    await listTab(page, "Strongest").click();
    await expect(page).toHaveURL(/by=strongest/);
    const strength = (row: (typeof best.lists.serve.men)[number]): number => row.rating ?? 0;
    const [top] = [...best.lists[list].men].sort((a, b) => strength(b) - strength(a) || b.played - a.played);
    if (!top) throw new Error("Nobody is on the list.");
    const row = page.locator(".board-men .fact-row").first();
    await expect(row).toContainText(best.players[top.player]?.name ?? "");
    await expect(row.locator(".fact-value")).toHaveText(value);
    if (list === "deciders") {
      // Mostly luck, and the page says so at once.
      await expect(page.locator(".list-intro")).toContainText("Mostly luck");
      await row.locator(".fact-value").click();
      await expect(page.getByRole("dialog").getByRole("heading", { level: 3 })).toContainText(`${top.played} `);
      await page.keyboard.press("Escape");
    }
  });
}

test("Best against: the strongest against defenders, with the change from the match-rating", async ({ page }) => {
  await page.goto("best?list=defenders&by=strongest&show=women");
  await expect(page.locator(".list-intro")).toHaveText("The match-rating, adjusted for results against defenders.");
  const women = [...best.lists.choppers.women].sort((a, b) => (b.rating ?? 0) - (a.rating ?? 0) || b.played - a.played);
  const value = ({ rating = 0, change = 0, change_rd }: (typeof women)[number]): string =>
    `${formatWhole(rating)}${change < 0 ? "−" : "+"}${Math.abs(change)} ±${change_rd}`;
  const values = page.locator(".board-women .fact-value");
  await expect(values).toHaveText(women.slice(0, 50).map(value));
  // The switch works here as on the other tabs.
  await page.getByRole("switch", { name: "Hide defenders" }).setChecked(true, { force: true });
  await expect(values).toHaveText(
    women
      .filter((row) => !row.own_group)
      .slice(0, 50)
      .map(value),
  );
  // The tab stays with another kind of opponent, and a line opens the matches.
  await pickList(page, "Penholders", "Against penholders");
  await expect(listTab(page, "Strongest")).toHaveAttribute("aria-pressed", "true");
  await values.first().click();
  await expect(page.getByRole("dialog")).toBeVisible();
});

for (const [unit, name] of [
  ["sets", "Set-rating"],
  ["points", "Points-rating"],
] as const) {
  test(`Best against: the highest ${name}, and a line opens the Stats tab`, async ({ page }) => {
    await page.goto("best");
    await pickList(page, name, name);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(`Highest ${name.toLowerCase()}`);
    await expect(page).toHaveURL(new RegExp(`list=${unit}$`));
    const [top] = best.units[unit].men;
    if (!top) throw new Error("Nobody is on the list.");
    const row = page.locator(".board-men .fact-row").first();
    await expect(row.locator(".fact-value")).toHaveText(formatWhole(top.rating));
    await expect(row).toContainText(`${formatWhole(top.won)} of ${formatWhole(top.played)} ${unit} won`);
    await row.click();
    await expect(page).toHaveURL(new RegExp(`player\\?player=${top.player}&tab=stats`));
  });
}

test("Best against: the list of the menu is a sheet with room above it, and a tap there only closes it", async ({
  page,
}, { project }) => {
  test.skip(project.name !== "phone");
  await page.goto("best");
  const menu = page.getByRole("combobox", { name: "List" });
  const isOpen = (): Promise<boolean> => menu.evaluate((each) => each.matches(":open"));
  const { width, height } = page.viewportSize() ?? { width: 0, height: 0 };
  const address = page.url();

  const line = page.locator(".board-men .fact-row").first();
  await menu.tap();
  expect(await isOpen()).toBe(true);
  const top = await menu.locator("optgroup").first().boundingBox();
  expect(top?.y ?? 0).toBeGreaterThan(height * 0.25);
  await expect(menu.locator("option:checked")).toBeInViewport({ ratio: 1 });
  await page.evaluate(() => {
    document.addEventListener("click", () => {
      document.documentElement.dataset.clicked = "";
    });
  });
  await page.touchscreen.tap(width / 2, height * 0.2);
  await expect.poll(isOpen).toBe(false);
  await expect(page.locator("html")).not.toHaveAttribute("data-clicked");
  expect(page.url()).toBe(address);

  // The next tap counts again, and so does one in the list.
  await menu.tap();
  await menu.locator("option", { hasText: "In finals" }).tap();
  await expect(page).toHaveURL(/list=finals/);
  await expect.poll(isOpen).toBe(false);
  await line.tap();
  await expect(page.getByRole("dialog")).toBeVisible();
});

test("Best against: a phone has one menu with every list, and the first player on the first screen", async ({ page }, {
  project,
}) => {
  test.skip(project.name !== "phone");
  await page.goto("best?list=serving");
  const menu = page.getByRole("combobox", { name: "List" });
  await expect(menu.locator("option")).toHaveCount(Object.keys({ ...best.lists, ...best.units }).length);
  await expect(menu).toHaveValue("serve");
  const { height } = page.viewportSize() ?? { height: 0 };
  const row = await page.locator(".board-men .fact-row").first().boundingBox();
  expect((row?.y ?? 0) + (row?.height ?? 0)).toBeLessThan(height);
});
