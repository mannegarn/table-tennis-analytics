import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import type { Page } from "@playwright/test";
import type { HistoryFile } from "@/data/types";
import { formatPercent } from "@/lib/format";
import { leagueOf } from "@/stats/leagues";
import { expect, leaderboard, test } from "./site";

const historyOf = (sk: string): HistoryFile =>
  JSON.parse(readFileSync(resolve(import.meta.dirname, `../public/data/history/${sk}.json`), "utf8")) as HistoryFile;

/** The best player with matches in three or more competitions, and a semi-final. */
const { player, points } = (() => {
  for (const candidate of leaderboard.men.players) {
    const { points } = historyOf(candidate.player_sk);
    const leagues = new Set(points.map((p) => leagueOf(p.league).name));
    if (leagues.size >= 3 && points.some((p) => !p.team && p.round === "SF")) return { player: candidate, points };
  }
  throw new Error("Nobody played in three competitions.");
})();
const leagueNames = points.map((p) => leagueOf(p.league).name);
/** Not the first line, so a test cannot pass by accident. */
const league = [...new Set(leagueNames)].find((name) => name !== leagueNames[0]) as string;
const inLeague = points.filter((p) => leagueOf(p.league).name === league);

const TABS = ["Overview", "Matches", "Opponents", "Stats"];
const rows = ".pl-matches tbody tr";
const overview = `player?player=${player.player_sk}`;
const address = `${overview}&tab=matches`;

/** The heading says how many matches there are. The rows come while you scroll. */
async function expectMatches(page: Page, count: number): Promise<void> {
  const text = count === points.length ? `All ${count} rated matches` : `${count} of ${points.length} rated matches`;
  await expect(page.locator(".pl-matches h2")).toHaveText(text);
  await expect(page.locator(rows)).toHaveCount(Math.min(count, 40));
}

test("a competition opens its matches, and Back returns to the same spot", async ({ page }) => {
  await page.goto(overview);
  await expect(page.locator(".chart canvas")).toBeVisible();
  const line = page.locator(".rate-list li").filter({ hasText: league }).first();
  await line.scrollIntoViewIfNeeded();
  const before = await page.evaluate(() => window.scrollY);
  // On the name, not on the underlined record: the whole line can be tapped.
  await line.locator(".rate-label").click({ force: true });

  await expectMatches(page, inLeague.length);
  const heading = page.getByRole("heading", { name: `${inLeague.length} of ${points.length} rated matches` });
  await expect(heading).toBeInViewport();
  const wins = inLeague.filter((p) => p.result === "W").length;
  const losses = inLeague.filter((p) => p.result === "L").length;
  const facts = page.locator(".m-facts");
  await expect(facts).toContainText(`Won${formatPercent((100 * wins) / (wins + losses))}${wins} W / ${losses} L`);
  await expect(facts).toContainText("Rating change");
  await expect(page).toHaveURL(/league=/);

  await page.goBack();
  await expect(line).toBeInViewport();
  await expect(facts).toBeHidden();
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeCloseTo(before, -1);
  await page.goForward();
  await expectMatches(page, inLeague.length);
});

test("a year narrows the list, a reload keeps it, and × shows everything again", async ({ page }) => {
  // An address from before the tabs, without a tab in it.
  await page.goto(`${overview}&league=${encodeURIComponent(league)}`);
  await expectMatches(page, inLeague.length);
  await page.getByRole("button", { name: `Remove ${league}` }).click();
  await expectMatches(page, points.length);

  const year = points.at(-1)?.date?.slice(0, 4) as string;
  const inYear = points.filter((p) => p.date?.startsWith(year));
  await page.getByRole("group", { name: "Year" }).getByRole("button", { name: year }).click();
  await expectMatches(page, inYear.length);
  await page.reload();
  await expectMatches(page, inYear.length);
  await page.getByRole("button", { name: "All years" }).click();
  await expectMatches(page, points.length);
  await expect(page).toHaveURL(new RegExp(`player=${player.player_sk}&tab=matches$`));
});

test("a round opens its matches, and finals open their own page", async ({ page }) => {
  await page.goto(overview);
  const semis = points.filter((p) => !p.team && p.round === "SF");
  await page.getByRole("button", { name: /^Semi-finals: / }).click();
  await expectMatches(page, semis.length);
  // The other order works on what is shown.
  await page.getByRole("button", { name: "Newest first" }).click();
  await expectMatches(page, semis.length);
  await expect(page.locator(rows).first()).toContainText(semis[0]?.event ?? "no event");
});

test("a competition the player never played in shows every match", async ({ page }) => {
  await page.goto(`${address}&league=Nowhere`);
  await expect(page.getByRole("heading", { name: `All ${points.length} rated matches` })).toBeVisible();
});

test("nothing is cut or too wide, from the smallest phone to a computer", async ({ page, isMobile }) => {
  test.skip(isMobile, "Sets its own widths.");
  await page.goto(`${address}&league=${encodeURIComponent(league)}`);
  await expect(page.locator(".m-facts")).toBeVisible();
  for (const [width, name] of [320, 360, 768, 1024, 1280].flatMap((w) => TABS.map((t) => [w, t] as const))) {
    await page.setViewportSize({ width, height: 800 });
    await page.getByRole("tab", { name }).click();
    const wrong = await page.evaluate(() => {
      const cut = [...document.querySelectorAll(".page-tabs, .hero-tile, .m-fact, .m-chips .order-btn, .rate-list li")]
        .filter((part) => part.scrollWidth > part.clientWidth + 9) // A line's touch area is 8px wider.
        .map((part) => part.textContent);
      const wide = document.documentElement.scrollWidth > document.documentElement.clientWidth;
      return { cut, wide };
    });
    expect(wrong, `${name} at ${width}px`).toEqual({ cut: [], wide: false });
  }
});

test("a draw is counted on the line, in the heading and in the facts", async ({ page }) => {
  // Some group matches at the World Cup end 2-2.
  const drew = leaderboard.men.players
    .slice(0, 50)
    .map(({ player_sk }) => ({ player_sk, points: historyOf(player_sk).points }))
    .find(({ points }) => points.some((p) => p.result === "D" && p.league === "wtt"));
  test.skip(!drew, "Nobody at the top has a draw.");
  if (!drew) return;
  const own = drew.points.filter((p) => leagueOf(p.league).name === leagueOf("wtt").name);
  const count = (result: string): number => own.filter((p) => p.result === result).length;
  const record = `${count("W")} W / ${count("L")} L / ${count("D")} D`;
  const percent = formatPercent((100 * count("W")) / (count("W") + count("L")));

  await page.goto(`player?player=${drew.player_sk}`);
  const line = page
    .locator(".rate-list li")
    .filter({ hasText: leagueOf("wtt").name })
    .first();
  await expect(line).toContainText(percent);
  await line.getByRole("button").click();
  await expect(page.locator(".pl-matches h2")).toHaveText(`${own.length} of ${drew.points.length} rated matches`);
  await expect(page.locator(".m-facts")).toContainText(record);
  await expect(page.locator(".m-facts")).toContainText(percent);
});

test("a type of opponent opens its matches, and so does a card under Clutch", async ({ page }) => {
  await page.goto(`${overview}&tab=opponents`);
  const against = points.filter((p) => p.kinds?.includes("left_handers"));
  expect(against.length).toBeGreaterThan(0);
  await page.getByRole("button", { name: /^Left-handers: .*see these matches/ }).click();
  await expectMatches(page, against.length);
  await expect(page).toHaveURL(/kind=Left-handers/);
  await page.getByRole("button", { name: "Remove Left-handers" }).click();
  await expectMatches(page, points.length);

  await page.getByRole("tab", { name: "Stats" }).click();
  await page.getByRole("button", { name: /^Deciding sets: .*see these matches/ }).click();
  await expectMatches(page, points.filter((p) => p.kinds?.includes("deciders")).length);
});
