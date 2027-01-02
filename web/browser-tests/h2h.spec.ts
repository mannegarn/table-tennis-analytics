// Head to head: the match-up lists while nobody is picked, else one or two players and nothing below them.

import type { Page } from "@playwright/test";
import type { Player, SurprisesData } from "@/data/types";
import { matchUps } from "@/stats/surprises";
import { expect, first, leaderboard, readData, second, test } from "./site";

const surprises = readData<SurprisesData>("surprises.json");
const third = leaderboard.men.players.find((p) => p !== first && p !== second) as Player;
const woman = leaderboard.women.players[0] as Player;

const box = (page: Page, name: "First player" | "Second player") => page.getByRole("combobox", { name });
const card = (page: Page, index: number) => page.locator(".card").nth(index);
const pairAddress = `h2h?player=${first.player_sk}&compare=${second.player_sk}`;

const change = (page: Page, player: Player) => page.getByRole("button", { name: `Change ${player.name}` }).click();

async function pick(page: Page, name: "First player" | "Second player", player: Player): Promise<void> {
  await box(page, name).fill(player.name);
  await page.getByRole("option", { name: player.name }).first().click();
}

/** Who is in the address. */
function inAddress(page: Page): (string | null)[] {
  const params = new URL(page.url()).searchParams;
  return [params.get("player"), params.get("compare")];
}

test("nobody picked: two search boxes and the lists, nothing else", async ({ page }) => {
  await page.goto("h2h");
  await expect(box(page, "First player")).toBeVisible();
  await expect(box(page, "Second player")).toBeVisible();
  await expect(page.locator(".board-men .row")).toHaveCount(50);
  await expect(page.locator(".board-women .row")).toHaveCount(50);
  await expect(page.locator(".comparison, .chart, .all-match-ups")).toHaveCount(0);
});

test("one player: their card, opponents and chart, and no lists", async ({ page }) => {
  await page.goto("h2h");
  await pick(page, "First player", first);
  await expect(page.locator(".card")).toHaveCount(1);
  // Straight on to the opponent.
  await expect(box(page, "Second player")).toBeFocused();
  await expect(card(page, 0)).toContainText(first.name);
  await expect(box(page, "First player")).toBeHidden(); // The card is there now.
  await expect(page.locator(".rivals")).toBeVisible();
  await expect(page.locator(".chart canvas")).toBeVisible();
  await expect(page.locator(".match-ups, .show-toggle, .versus, .h2h-matches")).toHaveCount(0);
  expect(inAddress(page)).toEqual([first.player_sk, null]);

  // A pick from the lists is a new page, so Back returns to them.
  await page.goBack();
  await expect(page.locator(".board-men .row").first()).toBeVisible();
});

test("two players: the answer first, the matches last, and no lists", async ({ page }) => {
  await page.goto(pairAddress);
  await expect(page.locator(".page-head .card")).toHaveCount(2);
  await expect(page.getByRole("combobox")).toHaveCount(0); // Each player is there once, not in a box too.
  await expect(page.locator(".versus")).toContainText("Win chance if they met now");
  await expect(page.locator(".record-waiting")).toHaveCount(0);
  await expect(page.locator(".record-score")).toBeInViewport();
  await expect(page.locator(".chart canvas")).toBeVisible();
  await expect(page.locator(".match-ups, .show-toggle, .rivals")).toHaveCount(0);

  await page.getByRole("link", { name: "All match-ups" }).click();
  await expect(page.locator(".board-men .row").first()).toBeVisible();
  expect(inAddress(page)).toEqual([null, null]);
});

test("the page stays in place while the matches come in", async ({ page }) => {
  let send = (): void => undefined;
  const wait = new Promise<void>((done) => {
    send = done;
  });
  await page.route("**/history/**", async (route) => {
    await wait;
    await route.continue();
  });
  await page.goto(pairAddress);
  const top = () => page.locator(".chart").evaluate((node) => node.getBoundingClientRect().top);
  await expect(page.locator(".record-waiting")).toHaveCount(1);
  await page.evaluate(() => document.fonts.ready);
  const before = await top();
  send();
  await expect(page.locator(".record-waiting")).toHaveCount(0);
  await expect(page.locator(".chart canvas")).toBeVisible();
  expect(await top()).toBeCloseTo(before, 0);
});

for (const { list, label, value } of [
  { list: "played", label: "Most played", value: /^\d+ matches, last on \d+ \w+ \d{4}$/ },
  { list: "surprising", label: "Surprises", value: /^Expected [\d.]+–[\d.]+, / },
  { list: "one-sided", label: "One-sided", value: /^\d+ matches, (about|less than) 1 in / },
] as const) {
  test(`${label}: its own pairs in the right order, and a reload keeps it`, async ({ page }) => {
    await page.goto("h2h?show=women");
    const tab = page.getByRole("button", { name: label, exact: true });
    await tab.click();
    const names = matchUps(list, surprises.women)
      .slice(0, 50)
      .map((pair) => `${pair.a_name} against ${pair.b_name}`);
    const rows = page.locator(".board-women .row");
    for (let visit = 0; visit < 2; visit++) {
      await expect(tab).toHaveAttribute("aria-pressed", "true");
      await expect(rows.locator(".ranked-name")).toHaveText(names);
      await expect(rows.first().locator(".ranked-line")).toHaveText(value);
      await page.reload();
    }
  });
}

test("Most played: from many matches to few, with the player who won more first", async ({ page }) => {
  await page.goto("h2h?list=played");
  for (const board of [".board-men", ".board-women"]) {
    const values = page.locator(`${board} .ranked-value`);
    await expect(values).toHaveCount(50);
    const scores = (await values.allTextContents()).map((text) => text.split("–").map(Number) as [number, number]);
    const totals = scores.map(([a, b]) => a + b);
    expect(totals).toEqual([...totals].sort((a, b) => b - a));
    expect(scores.filter(([a, b]) => a < b)).toEqual([]);
  }
});

test("a row opens that pair, and Back returns to the same list and place", async ({ page }) => {
  await page.goto("h2h?list=one-sided&show=women");
  const row = page.locator(".board-women .row").nth(14);
  await row.scrollIntoViewIfNeeded();
  const place = await page.evaluate(() => Math.round(window.scrollY));
  expect(place).toBeGreaterThan(0);
  const [winner, loser] = await row.locator(".flag-name").allTextContents();
  const score = (await row.locator(".ranked-value").textContent()) ?? "";
  await row.click(); // Anywhere on the line.

  await expect(page.locator(".card")).toHaveCount(2);
  await expect(card(page, 0)).toContainText(winner ?? "");
  await expect(card(page, 1)).toContainText(loser ?? "");
  await expect(page.locator(".record-waiting")).toHaveCount(0);
  await expect(page.locator(".record-score")).toHaveText(score);
  await expect(page.locator(".record-place", { hasText: /most one-sided score of the women/i })).toBeVisible();

  await page.goBack();
  await expect(page).toHaveURL(/list=one-sided/);
  await expect(page.getByRole("button", { name: "One-sided", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".show-toggle").getByRole("button", { name: "Women" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect.poll(() => page.evaluate(() => Math.round(window.scrollY))).toBe(place);
});

test("each player can be swapped, and Back still leaves the comparison", async ({ page }) => {
  await page.goto("h2h");
  await expect(page.locator(".board-men .row").first()).toBeVisible();
  await page.goto(pairAddress);
  await change(page, second);
  await expect(box(page, "Second player")).toBeFocused();
  await pick(page, "Second player", third);
  await expect(card(page, 1)).toContainText(third.name);
  await expect(page.getByRole("combobox")).toHaveCount(0);
  expect(inAddress(page)).toEqual([first.player_sk, third.player_sk]);
  await change(page, first);
  await pick(page, "First player", second);
  await expect(card(page, 0)).toContainText(second.name);
  expect(inAddress(page)).toEqual([second.player_sk, third.player_sk]);

  // Someone who is already there changes sides.
  await change(page, second);
  await pick(page, "First player", third);
  await expect(card(page, 0)).toContainText(third.name);
  await expect(card(page, 1)).toContainText(second.name);
  await expect(page.locator(".record-waiting")).toHaveCount(0);

  // The last pair is the one that a reload opens, and Back goes to the page before.
  await page.reload();
  await expect(card(page, 0)).toContainText(third.name);
  await page.goBack();
  await expect(page.locator(".board-men .row").first()).toBeVisible();
});

test("only players of the same gender are offered as an opponent", async ({ page }) => {
  await page.goto(`h2h?player=${first.player_sk}`);
  await box(page, "Second player").fill(woman.name);
  await expect(page.locator(".no-match")).toBeVisible();
  // Instead of the only player there, anyone can come.
  await change(page, first);
  await pick(page, "First player", woman);
  await expect(card(page, 0)).toContainText(woman.name);
  await expect(page.locator(".card")).toHaveCount(1);
});

test("Change without a pick brings the card back, and nothing moves", async ({ page }) => {
  await page.goto(pairAddress);
  await expect(page.locator(".record-waiting")).toHaveCount(0);
  const top = () => page.locator(".versus").evaluate((node) => node.getBoundingClientRect().top);
  const before = await top();
  await change(page, first);
  await expect(card(page, 0)).toBeHidden();
  expect(await top()).toBeCloseTo(before, 0);
  await page.keyboard.press("Escape");
  await expect(card(page, 0)).toBeVisible();
  await expect(page.getByRole("button", { name: `Change ${first.name}` })).toBeFocused();

  await change(page, first);
  await page.locator(".versus").click();
  await expect(card(page, 0)).toBeVisible();
  await expect(box(page, "First player")).toBeHidden();
  expect(inAddress(page)).toEqual([first.player_sk, second.player_sk]);
});

test("the name on a card opens the player's page, and nothing on it is cut", async ({ page, isMobile }) => {
  for (const width of isMobile ? [320, 360, 412] : [900, 1020, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto(pairAddress);
    await expect(page.locator(".card")).toHaveCount(2);
    const cut = await page
      .locator(".card, .card *")
      .evaluateAll((all) =>
        all.filter((node) => node.scrollWidth > node.clientWidth + 1 && node.clientWidth > 0).map((n) => n.className),
      );
    expect(cut, `at ${width}px`).toEqual([]);
  }
  await card(page, 0).getByRole("link", { name: first.name }).click();
  await expect(page).toHaveURL(new RegExp(`player(\\.html)?\\?player=${first.player_sk}`));
});

test("removing players goes back to one player, then to the lists", async ({ page }) => {
  await page.goto(pairAddress);
  await page.getByRole("button", { name: `Remove ${first.name}` }).click();
  await expect(page.locator(".card")).toHaveCount(1);
  await expect(card(page, 0)).toContainText(second.name);
  await expect(box(page, "Second player")).toBeFocused();
  await expect(page.locator(".rivals")).toBeVisible();
  await page.getByRole("button", { name: `Remove ${second.name}` }).click();
  await expect(page.locator(".board-men .row").first()).toBeVisible();
});

test("with one player, a most met opponent is one tap away", async ({ page }) => {
  // A slow download: the row is there first, and the opponents come in later.
  await page.route("**/history/**", async (route) => {
    await new Promise((done) => setTimeout(done, 400));
    await route.continue();
  });
  await page.goto(`h2h?player=${first.player_sk}`);
  const rival = page.locator(".rival").first();
  await expect(rival).toContainText(/\d+–\d+$/);
  // The faded end says that there are more. Without it, a phone seems to show only one.
  const row = page.locator(".rival-row");
  const hidden = await row.evaluate((node) => node.scrollWidth - node.clientWidth);
  if (hidden > 4) await expect(row).toHaveClass(/has-more/);
  await rival.click();
  await expect(page.locator(".card")).toHaveCount(2);
  await expect(page.locator(".rival")).toHaveCount(0);
  await expect(page.locator(".h2h-match").first()).toBeVisible();
});

test("it works with the keyboard alone", async ({ page, isMobile }) => {
  test.skip(isMobile, "A phone has no keyboard.");
  await page.goto("h2h");
  await box(page, "First player").focus();
  await page.keyboard.type(first.name);
  await page.keyboard.press("Enter");
  await expect(page.locator(".card")).toHaveCount(1);
  await box(page, "Second player").focus();
  await page.keyboard.type(second.name);
  await page.keyboard.press("Enter");
  await expect(page.locator(".card")).toHaveCount(2);
  await page.keyboard.press("Shift+Tab"); // The focus is on the two players, right after the link.
  await expect(page.getByRole("link", { name: "All match-ups" })).toBeFocused();
  await page.keyboard.press("Enter");

  // The first of the three is chosen, so go one on.
  await expect(page.getByRole("button", { name: "Most played" })).toHaveAttribute("aria-pressed", "true");
  const tab = page.getByRole("button", { name: "Surprises" });
  await tab.focus();
  await page.keyboard.press("Enter");
  await expect(tab).toHaveAttribute("aria-pressed", "true");
  // One-sided, the order, the small print, and on the first line (Filters lives in the header).
  for (let presses = 0; presses < 4; presses++) await page.keyboard.press("Tab");
  await expect(page.locator(".board-men .ranked-name").first()).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator(".card")).toHaveCount(2);
});

test("nothing in the lists is cut, and no name is split in a word", async ({ page, isMobile }) => {
  for (const width of isMobile ? [320, 360, 375, 412] : [1020, 1100, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto("h2h?list=played");
    await expect(page.locator(".board-men .row").first()).toBeVisible();
    const bad = await page.locator(".pair-names .flag-name > span, .ranked-line").evaluateAll((all) =>
      all.flatMap((node) => {
        const text = node.firstChild as Text;
        const words = [...text.data.matchAll(/[^\s-]+/g)].filter(({ 0: word, index }) => {
          const range = document.createRange();
          range.setStart(text, index);
          range.setEnd(text, index + word.length);
          return new Set([...range.getClientRects()].map((rect) => Math.round(rect.top))).size > 1;
        });
        return node.scrollWidth > node.clientWidth + 1 || words.length > 0 ? [text.data] : [];
      }),
    );
    expect(bad, `at ${width}px`).toEqual([]);
  }
});

test("the same player twice in the address counts once", async ({ page }) => {
  await page.goto(`h2h?player=${first.player_sk}&compare=${first.player_sk}`);
  await expect(page.locator(".card")).toHaveCount(1);
  await expect(page.locator(".versus")).toHaveCount(0);
});

test("the old graphs address still works", async ({ page }) => {
  await page.goto(`graphs.html?player=${first.player_sk}`);
  await expect(page).toHaveURL(new RegExp(`/h2h(\\.html)?\\?player=${first.player_sk}`));
  await expect(page.locator(".card")).toContainText(first.name);
});

test("an address with an unknown player says so", async ({ page }) => {
  await page.goto("h2h?player=nobody");
  await expect(page.getByText("That player is not in the ratings.")).toBeVisible();
});
