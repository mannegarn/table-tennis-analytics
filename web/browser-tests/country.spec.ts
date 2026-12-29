import { isActive } from "@/stats/players";
import { expect, first, leaderboard, test } from "./site";

const rows = ".board .row";

test("the country in a player's window opens everyone from there, and Back returns", async ({ page }) => {
  await page.goto("?show=men");
  await page.locator(".board-men .row").filter({ hasText: first.name }).locator(".rating").click();
  const popup = page.getByRole("dialog", { name: first.name });
  await popup.getByRole("link", { name: /^Players from / }).click();
  await expect(page).toHaveURL(new RegExp(`org=${first.org}`));
  await expect(page.getByRole("dialog")).toBeHidden();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(/^Players from /);
  await expect(page.locator(".board-men .row").filter({ hasText: first.name })).toBeVisible();
  // Everyone on the lists is from there.
  const orgs = await page.locator(`${rows} .org`).allTextContents();
  expect(new Set(orgs)).toEqual(new Set([first.org]));
  await page.goBack();
  await expect(page).not.toHaveURL(/org=/);
  await expect(page.locator(".board-men .row")).toHaveCount(20);
});

test("× beside Filters shows every country again", async ({ page }) => {
  await page.goto(`?show=men&org=${first.org}`);
  await page.getByRole("button", { name: /^Remove / }).click();
  await expect(page).not.toHaveURL(/org=/);
  await expect(page.getByRole("button", { name: /^Remove / })).toHaveCount(0);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Table tennis player ratings");
  await expect(page.getByRole("button", { name: "Filters" })).toBeFocused();
  await expect(page.locator(".board-men .count")).toContainText("active players");
});

test("a woman's country starts with the women, where one list fits", async ({ page, isMobile }) => {
  const woman = leaderboard.women.players.find((p) => p.org && isActive(p, leaderboard.women.latest_match_date));
  await page.goto(`player?player=${woman?.player_sk}`);
  await page.getByRole("link", { name: /^Players from / }).click();
  const women = page.getByRole("button", { name: "Women", exact: true });
  await expect(women).toHaveAttribute("aria-pressed", String(isMobile));
  // On a phone the country in numbers comes first. The list at the back is off to the side, where no scroll gets it.
  const row = page.locator(".board-women .row").filter({ hasText: woman?.name });
  await row.scrollIntoViewIfNeeded();
  await expect(row).toBeInViewport({ ratio: 0.5 });
});

test("a player who is not on the usual list is on the list of their country", async ({ page }) => {
  const { players, latest_match_date } = leaderboard.men;
  const player = players.find((p) => p.org && p.matches < 5 && !isActive(p, latest_match_date));
  await page.goto(`player?player=${player?.player_sk}`);
  await page.getByRole("link", { name: /^Players from / }).click();
  await expect(page).toHaveURL(/inactive=show/);
  const row = page.locator(`.board-men .row a[href$="player=${player?.player_sk}"]`);
  // A long list adds rows while you scroll.
  await expect(async () => {
    await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
    await expect(row).toBeAttached({ timeout: 200 });
  }).toPass();
});

test("a player without a country has no link", async ({ page }) => {
  const player = leaderboard.men.players.find((p) => p.org === null);
  await page.goto(`player?player=${player?.player_sk}`);
  await expect(page.locator(".where")).toBeVisible();
  await expect(page.getByRole("link", { name: /^Players from / })).toHaveCount(0);
});

test("a country in numbers counts the players on the lists, and follows the filters", async ({ page, isMobile }) => {
  await page.goto(`?org=${first.org}`);
  const summary = page.locator(".country-summary");
  await expect(summary.getByRole("heading")).toHaveText(/ in numbers$/);
  /** What the list below says: "Top 20 of 57 matching players". */
  const onList = async (gender: string) =>
    /(\d+) matching/.exec((await page.locator(`.board-${gender} .count`).textContent()) ?? "")?.[1];
  const cells = summary.getByRole("row", { name: /^Players/ }).getByRole("cell");
  await expect(cells).toHaveText([(await onList("men")) ?? "", (await onList("women")) ?? ""]);
  const before = await cells.allTextContents();
  if (isMobile) await page.getByRole("button", { name: /^Filters/ }).click(); // It is in there on a phone.
  await page.getByText("Show inactive", { exact: true }).click();
  await expect(cells).not.toHaveText(before);
  await expect(cells).toHaveText([(await onList("men")) ?? "", (await onList("women")) ?? ""]);
});

test("the numbers of a country are never cut, also on a narrow screen", async ({ page, isMobile }) => {
  for (const width of isMobile ? [320, 360, 412, 768] : [1020, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto(`?org=${first.org}`);
    const cells = page.locator(".country-table :is(th, td)");
    await expect(cells).toHaveCount(24);
    const cut = await cells.evaluateAll((all) => all.filter((c) => c.scrollWidth > c.clientWidth).length);
    expect(cut, `cells cut at ${width}px`).toBe(0);
  }
});

test("without exactly one country there are no country numbers", async ({ page }) => {
  await page.goto(`?org=${first.org}`);
  await expect(page.locator(".country-summary")).toBeVisible();
  await page.getByRole("button", { name: /^Remove / }).click();
  await expect(page.locator(".country-summary")).toHaveCount(0);
  await page.goto("?org=CHN,JPN");
  await expect(page.locator(".board-men .row").first()).toBeVisible();
  await expect(page.locator(".country-summary")).toHaveCount(0);
});

test("a man's country has him on the list, also after a choice of Women", async ({ page, isMobile }) => {
  await page.goto("");
  await page.getByRole("button", { name: "Women", exact: true }).first().click();
  const man = page.locator(".board-men .row").first();
  const href = await man.locator("a").first().getAttribute("href");
  await page.goto(href ?? "");
  const name = (await page.getByRole("heading", { level: 1 }).textContent()) ?? "";
  const country = page.locator(".country-link");
  // On the link, not in the address after the tap: the page writes its own as soon as it is drawn.
  await expect(country).toHaveAttribute("href", /first=men/);
  await country.click();
  await expect(page.locator(".country-summary")).toBeVisible();
  const chosen = page.getByRole("button", { name: isMobile ? "Men" : "Both", exact: true }).first();
  await expect(chosen).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".board-men").getByText(name, { exact: true })).toBeVisible();
});
