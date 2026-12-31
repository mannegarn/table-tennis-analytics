import type { Locator, Page } from "@playwright/test";
import type { HistoryFile, HistoryPoint } from "@/data/types";
import { formatPercent, formatScore, formatSigned, formatWhole } from "@/lib/format";
import { expect, first, leaderboard, pickPlayer, readData, test } from "./site";

const rows = ".scroll-box tbody tr";

test("a player opens with the chart and the last matches", async ({ page }) => {
  await page.goto(`player?player=${first.player_sk}`);
  await expect(page.getByRole("heading", { level: 1 })).toContainText(first.name);
  await expect(page.locator(".chart canvas")).toBeVisible();
  await expect(page.getByRole("link", { name: `All ${first.matches} matches` })).toBeVisible();
});

test("the win rates of matches, sets and points are together, and only the matches open", async ({ page }) => {
  const { totals } = readData<HistoryFile>(`history/${first.player_sk}.json`);
  await page.goto(`player?player=${first.player_sk}`);
  const lines = page.locator(".singles-rates .rate-list").first().getByRole("listitem");
  await expect(lines).toHaveCount(3);
  for (const [i, label, total] of [
    [1, "Sets", totals?.sets],
    [2, "Points", totals?.points],
  ] as const) {
    if (!total) throw new Error(`No ${label} for ${first.name}.`);
    const { won, lost } = total;
    await expect(lines.nth(i)).toContainText(label);
    await expect(lines.nth(i)).toContainText(formatPercent((100 * won) / (won + lost)));
    await expect(lines.nth(i)).toContainText(`${formatWhole(won)} W / ${formatWhole(lost)} L`);
    await expect(lines.nth(i).getByRole("button")).toHaveCount(0);
  }
  await lines.first().getByRole("button").click();
  await expect(page.getByRole("heading", { level: 2, name: `All ${first.matches} rated matches` })).toBeVisible();
});

test("the chart shows the match under the mouse", async ({ page }) => {
  await page.goto(`player?player=${first.player_sk}`);
  const chart = page.locator(".chart canvas").first();
  await expect(chart).toBeVisible();
  await expect(async () => {
    await chart.hover({ position: { x: 150, y: 120 } });
    await expect(page.locator(".tt-player")).toHaveText(first.name, { timeout: 500 });
  }).toPass();
  await expect(page.locator(".tt")).toContainText(/(Won|Lost|Drew) .* vs .*Rating [\d,.]+ \(/);
});

test.describe("with many matches on one date", () => {
  // The other tests ask for less motion. That turns off the animation that once put the chart
  // in a layer below the page header, so these tests leave the motion on.
  test.use({ contextOptions: { reducedMotion: "no-preference" } });

  const event = "Paris 2024 Olympic Games";
  const match = (number: number, date = "2024-07-26"): HistoryPoint => ({
    date,
    rating: 2000 + number,
    rd: 70,
    delta: 1,
    result: "W",
    score: "4-1",
    opponent: `Opponent ${number}`,
    opponent_org: "SWE",
    opponent_sk: String(number),
    event,
    event_sk: "1",
    league: "wtt",
    competition: "WTT Feeder",
    team: false,
    round: number % 2 ? "R16" : "QF",
    expected_win: 0.5,
    match_rd: 70,
    before: [2000, 2000],
  });
  // 11 is the most in the real data: the Olympic Games have one date for every match.
  const eleven = Array.from({ length: 11 }, (_, i) => match(i + 1));

  /** Point at the date of these matches, in a window so low that a long box only fits over the tabs above the chart. */
  async function openBox(page: Page, matches: HistoryPoint[]): Promise<Locator> {
    const points = [match(0, "2024-01-10"), ...matches, match(12, "2025-02-10")];
    const history: HistoryFile = { player_sk: first.player_sk, points };
    await page.route(`**/data/history/${first.player_sk}.json*`, (route) => route.fulfill({ json: history }));
    await page.goto(`player?player=${first.player_sk}`);
    const chart = page.locator(".chart");
    await expect(chart.locator("canvas")).toBeVisible();
    const size = page.viewportSize();
    const before = await chart.boundingBox();
    if (!size || !before) throw new Error("The chart has no place on the page.");
    await page.setViewportSize({ width: size.width, height: Math.round(before.y) + 120 });
    await expect(async () => {
      const now = await chart.boundingBox();
      if (now) await page.mouse.move(now.x + now.width / 2, now.y + 60, { steps: 2 });
      await expect(page.locator(".tt").first()).toContainText("26 Jul 2024", { timeout: 500 });
    }).toPass();
    return page.locator(".tt").first().locator("..");
  }

  test("the box in the chart says the name, date and event once", async ({ page }) => {
    const box = await openBox(page, eleven);
    await expect(box.locator(".tt-player")).toHaveText([first.name]);
    const text = (await box.textContent()) ?? "";
    expect(text.split("26 Jul 2024")).toHaveLength(2);
    expect(text.split(event)).toHaveLength(2);
    await expect(box.locator(".tt-match")).toHaveCount(7);
    await expect(box.locator(".tt-match").first()).toContainText(/Won 4–1.*vs Opponent 1 \(SWE\)/);
    await expect(box).toContainText("and 4 more");
    // The rating after the last match, and the change over all 11.
    await expect(box).toContainText("Rating 2,011 (+11.0) ±70");
  });

  test("the box in the chart names each event of the day, and the round", async ({ page }) => {
    const box = await openBox(page, [
      { ...match(1), rating: 1817.4, delta: 4.3 },
      { ...match(2), rating: 1813.1, delta: -4.3, result: "L" },
      { ...match(3), rating: 1813.1, delta: 0, event: "Pacific Cup", round: "F" },
    ]);
    await expect(box.locator(".tt-muted")).toHaveText([`26 Jul 2024 · ${event}`, "Pacific Cup (Final)"]);
    await expect(box.getByText("Quarter-final")).toBeVisible();
    // Computers add these up to -0.0000000000002, which once read "−0.0".
    await expect(box).toContainText("Rating 1,813 (+0.0) ±70");
  });

  test("the box in the chart shows a match, also with the mouse nearer to a month end", async ({ page }) => {
    const box = await openBox(page, eleven);
    const chart = await page.locator(".chart").boundingBox();
    if (!chart) throw new Error("The chart has no place on the page.");
    // About a month after the first match: the line has a point nearby, but the box is about matches.
    await page.mouse.move(chart.x + chart.width * 0.2, chart.y + 60, { steps: 2 });
    await expect(box).toContainText("10 Jan 2024");
    await expect(box.locator(".tt-match")).toHaveCount(1);
  });

  test("the box in the chart is on the screen and on top of the page", async ({ page }) => {
    const box = await openBox(page, eleven);
    // It glides to its place, so try until it is there.
    await expect(async () => {
      const seen = await box.evaluate((node: HTMLElement) => {
        const { left, top, width, height } = node.getBoundingClientRect();
        const tabs = document.querySelector(".page-tabs")?.getBoundingClientRect();
        const layer = (part: Element | null): number => (part ? Number(getComputedStyle(part).zIndex) : Number.NaN);
        // The mouse goes through the box. Without this the browser skips it in elementFromPoint().
        node.style.setProperty("pointer-events", "auto", "important");
        const shares = [0.02, 0.25, 0.5, 0.75, 0.98];
        const covered = shares.flatMap((x) =>
          shares
            .map((y) => document.elementFromPoint(left + x * width, top + y * height))
            .filter((found) => !node.contains(found))
            .map((found) => found?.className ?? "off the screen"),
        );
        return {
          covered,
          overTabs: tabs !== undefined && top < tabs.bottom,
          // It scrolls with the page, so it must go under the top bar like the rest.
          underTopBar: layer(node) < layer(document.querySelector(".topbar")),
        };
      });
      expect(seen).toEqual({ covered: [], overTabs: true, underTopBar: true });
    }).toPass({ timeout: 5000 });
  });
});

test("a finger that starts on the chart scrolls the page", async ({ page, isMobile }) => {
  test.skip(!isMobile, "Only with a finger.");
  await page.goto(`player?player=${first.player_sk}`);
  const chart = page.locator(".chart");
  await expect(chart).toHaveAttribute("aria-label", new RegExp(`${first.name} now [\\d,.]+`));
  await chart.scrollIntoViewIfNeeded();
  const box = await chart.boundingBox();
  if (!box) throw new Error("The chart has no place on the page.");
  const before = await page.evaluate(() => window.scrollY);
  const finger = await page.context().newCDPSession(page);
  const x = box.x + box.width / 2;
  const y = box.y + box.height / 2;
  await finger.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });
  for (let step = 1; step <= 10; step++) {
    await finger.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x, y: y - step * 15 }] });
  }
  await finger.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(before + 80);
});

test("Clutch shows a win rate, a few without one, and leaves out what was never played", async ({ page }) => {
  const history: HistoryFile = {
    player_sk: first.player_sk,
    points: [],
    clutch: {
      deciders: { played: 3, won: 2, expected: 1.5, other_played: 30, other_won: 20 },
      deuce: { played: 40, won: 30, expected: 20, other_played: 100, other_won: 60 },
    },
  };
  await page.route(`**/data/history/${first.player_sk}.json*`, (route) => route.fulfill({ json: history }));
  await page.goto(`player?player=${first.player_sk}&tab=stats`);
  const cards = page.locator(".compare-cards li");
  await expect(cards).toHaveCount(2);
  await expect(cards.first()).toContainText("2 of 3 won");
  await expect(cards.first()).not.toContainText("%");
  await expect(cards.last()).toContainText("75%30 W / 10 L");
  await expect(cards.last()).toContainText("Better than expectedExpected50%Other sets60%");

  // With too few of everything there is no panel, and without another panel no tab.
  delete history.clutch?.deuce;
  await page.reload();
  await expect(page.getByRole("tab")).toHaveText(["Overview", "Matches"]);
  await expect(cards).toHaveCount(0);
});

test("a line of the match list has the change of the rating, and its set score opens the two players", async ({
  page,
}) => {
  await page.goto(`player?player=${first.player_sk}&tab=matches`);
  const { points } = readData<HistoryFile>(`history/${first.player_sk}.json`);
  const last = points.at(-1) as HistoryFile["points"][number];
  const row = page.locator(".pl-matches tbody").getByRole("row").first();
  await expect(row.locator(".m-change")).toHaveText(formatSigned(last.delta));
  // The opponent only: the player's own name is already on top of the page.
  await expect(row.locator(".m-opponent").getByRole("link", { name: last.opponent, exact: true })).toBeVisible();
  await expect(row).not.toContainText(first.name);
  await expect(row.locator(".m-sets")).toHaveText(formatScore(last.score) || "–");
  // Also on a phone, where the headings are not on the screen.
  await expect(page.locator(".pl-matches").getByRole("columnheader")).toHaveCount(6);
  await row.locator(".m-sets a").click();
  await expect(page.locator(".card")).toHaveCount(2);
});

const withMatches = (from: number, to: number) => {
  const found = leaderboard.men.players.find(({ matches }) => matches >= from && matches <= to);
  if (!found) throw new Error(`Nobody with ${from} to ${to} matches`);
  return `player?player=${found.player_sk}`;
};

test("with a few matches there is no chart, and the matches come first", async ({ page }) => {
  await page.goto(withMatches(1, 4));
  await expect(page.locator(".page-head + * > .pl-matches:first-child")).toBeVisible();
  await expect(page.locator("canvas")).toHaveCount(0);
  await expect(page.locator(".status")).toHaveCount(0);
});

test("with up to ten matches the chart has no slider", async ({ page }) => {
  await page.goto(withMatches(6, 10));
  await expect(page.locator("canvas").first()).toBeVisible();
  await expect(page.locator(".chart-hint")).not.toContainText("zoom");
  await page.goto(withMatches(30, 60));
  await expect(page.locator(".chart-hint")).toContainText("zoom");
});

test("the ± opens what it means", async ({ page }) => {
  await page.goto(`player?player=${first.player_sk}`);
  await page.getByRole("link", { name: /^±\d+, how sure/ }).click();
  await expect(page).toHaveURL(/how-it-works#plus-minus$/);
  await expect(page.locator("#plus-minus")).toBeInViewport();
});

test("the order button turns the list round, and says the order", async ({ page }) => {
  await page.goto(`player?player=${first.player_sk}&tab=matches`);
  const newest = await page.locator(rows).first().textContent();
  await page.getByRole("button", { name: "Newest first" }).click();
  await expect(page.getByRole("button", { name: "Oldest first" })).toBeVisible();
  await page.keyboard.press("Control+f"); // Draws the rows down to the last.
  await expect(page.locator(rows).last()).toHaveText(newest ?? "");
  await expect(page).toHaveURL(/order=first/);
});

test("the search finds a name with ł without that letter", async ({ page }) => {
  await page.goto("player?player=1");
  await page.getByRole("combobox", { name: "Search for a player" }).fill("wesolowski");
  await expect(page.getByRole("option", { name: "WESOŁOWSKI" }).first()).toBeVisible();
});

test("an unknown player gets a search box", async ({ page }) => {
  await page.goto("player?player=1");
  await expect(page.getByText("That player is not on the list.")).toBeVisible();
  await pickPlayer(page, first);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(first.name);
});

for (const query of ["", "?player="]) {
  test(`without a player the address "player${query}" forwards to the ratings`, async ({ page }) => {
    await page.goto("about");
    await page.goto(`player${query}`);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Table tennis player ratings");
    expect(new URL(page.url()).pathname).not.toContain("player");
    await page.goBack();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("About PingPongStats");
  });
}

test.describe("without the match history", () => {
  test.use({ allowErrors: true });

  test('it says so, and "Try again" works', async ({ page }) => {
    await page.route("**/data/history/**", (route) => route.abort());
    await page.goto(`player?player=${first.player_sk}`);
    await expect(page.locator(".status")).toContainText("Could not load the matches");
    await page.unroute("**/data/history/**");
    await page.getByRole("button", { name: "Try again" }).click();
    await expect(page.getByRole("heading", { name: "Last 5 matches" })).toBeVisible();
  });
});
