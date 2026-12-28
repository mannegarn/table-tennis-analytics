import type { Page } from "@playwright/test";
import type { EventData } from "@/data/types";
import { formatScore } from "@/lib/format";
import { events, expect, first, readData, smash, test } from "./site";

const open = (sk: string): EventData => readData<EventData>(`events/${sk}.json`);
const smashData = open(smash.event_sk);
/** The longest league season, so the match lists have thousands of rows. */
const season = [...events].sort((a, b) => b.men + b.women - a.men - a.women)[0] as (typeof events)[number];
const seasonData = open(season.event_sk);

/** A women's league with a season of its own. */
const womenOnly = events.find((e) => e.women > 40 && e.men === 0) as (typeof events)[number];
/** Both / Men / Women in the top bar. */
const choose = (page: Page, name: string) => page.locator(".show-toggle").getByRole("button", { name, exact: true });

const heading = { level: 1 } as const;
const whole = (n: number): string => n.toLocaleString("en-US");

test("a singles event shows both podiums, and the rounds up to the final on a tap", async ({ page }) => {
  await page.goto(`event?id=${smash.event_sk}`);
  for (const gender of ["men", "women"] as const) {
    const title = smashData.titles[gender];
    if (!title) throw new Error(`No ${gender}'s winner in ${smash.name}`);
    const [winner, loser] = [smashData.players[title.winner]?.name ?? "", smashData.players[title.loser]?.name ?? ""];
    const row = page.locator("#winners .is-winner").filter({ hasText: winner });
    // \u2060 is the invisible joiner that keeps a score on one line.
    const line = (await row.textContent())?.replaceAll("\u2060", "");
    expect(line).toContain(`Beat ${loser} ${formatScore(title.score)}`);
  }
  // Winner, runner-up and two more, for men and women.
  await expect(page.locator("#winners .podium li")).toHaveCount(8);
  const first = page.locator("#winners .podium").first();
  await expect(first.locator("li").nth(0).locator(".medal.is-gold")).toHaveCount(1);
  await expect(first.locator("li").nth(1).locator(".medal.is-silver")).toHaveCount(1);
  await expect(first.locator(".medal.is-bronze")).not.toHaveCount(0);
  const rounds = page.locator("#winners details").filter({ hasText: "Final rounds" });
  await expect(rounds).toHaveCount(2);
  for (const [at, each] of (await rounds.all()).entries()) {
    await choose(page, at === 0 ? "Men" : "Women").click();
    await expect(each.locator("li").first()).toBeHidden();
    await each.locator("summary").click();
    await expect(each.locator("h4")).toHaveText(["Quarter-finals", "Semi-finals", "Final"]);
    await expect(each.locator("li")).toHaveCount(7);
  }
  await expect(page.locator("#rounds")).toHaveCount(0);
  await expect(page.locator("#wins")).toHaveCount(0);
  await expect(page.locator(".hero-tile")).toContainText([whole(smash.men), whole(smash.women)]);
});

test("a league season has no winner, but who won the most matches", async ({ page }) => {
  await page.goto(`event?id=${season.event_sk}`);
  await expect(page.getByRole("heading", heading)).toHaveText(season.name);
  await expect(page.locator("#winners, #rounds")).toHaveCount(0);
  const wins = await page.locator("#wins ol").first().locator("strong").allTextContents();
  const counts = wins.map(Number);
  expect(counts).toHaveLength(5);
  expect(counts).toEqual([...counts].sort((a, b) => b - a));
});

test("the chance of a title is the one on Records, and opens to show each win", async ({ page }) => {
  await page.goto("records");
  const record = page.locator("#titles details").first();
  const chance = (await record.locator("summary strong").textContent()) ?? "";
  await record.locator("summary").click();
  const wins = await record.locator("ol a").allTextContents();
  await record.getByRole("link", { name: /^All matches of/ }).click();
  const line = page
    .locator("#winners details")
    .filter({ hasText: "Chance of winning this title" })
    .filter({ hasText: chance });
  await expect(line.locator("summary")).toContainText(/About 1 in \d/);
  await line.locator("summary").press("Enter");
  await expect(line.locator("ol a")).toHaveText(wins);
  await line.locator("ol a").first().click();
  await expect(page.locator(".card")).toHaveCount(2);
});

test("rating gained and lost: three of each, for the men and the women", async ({ page }) => {
  await page.goto(`event?id=${smash.event_sk}`);
  const values = (change: string): Promise<string[]> => page.locator(`#changes .is-${change} strong`).allTextContents();
  await expect(page.locator("#changes")).toBeVisible();
  expect(await values("gained")).toHaveLength(6);
  for (const value of await values("gained")) expect(value).toMatch(/^\+\d/);
  expect(await values("lost")).toHaveLength(6);
  for (const value of await values("lost")) expect(value).toMatch(/^−\d/);
});

/** The matches of the men or the women, newest first. */
const matchRows = (page: Page, gender: "men" | "women") => page.locator(`#matches .board-${gender} .row`);

test("Show more adds matches, and the order can start with the first one", async ({ page }) => {
  await page.goto(`event?id=${season.event_sk}&show=men`);
  const rows = matchRows(page, "men");
  await expect(rows).toHaveCount(20);
  await expect(page.locator("#matches .board-men .count")).toContainText(`${whole(season.men)} matches`);
  await page.locator("#matches").getByRole("button", { name: "Show more" }).click();
  await expect(rows).toHaveCount(40);

  const list = seasonData.men;
  const winner = (match: (typeof list)[number] | undefined): string => seasonData.players[match?.[3] ?? -1]?.name ?? "";
  await expect(rows.first()).toContainText(winner(list.at(-1)));
  await page.locator("#matches").getByRole("button", { name: "Newest first" }).click();
  await expect(rows.first()).toContainText(winner(list[0]));
  await expect(page.locator("#matches .board-men .count")).toContainText("oldest first");
  await expect(page).toHaveURL(/order=first/);
});

test("the switch in the top bar chooses for every pair, also the matches", async ({ page, isMobile }) => {
  await page.goto(`event?id=${smash.event_sk}`);
  await expect(choose(page, "Both")).toBeVisible({ visible: !isMobile });
  for (const gender of ["men", "women"] as const) {
    await expect(page.locator(`#matches .board-${gender} .count`)).toContainText(`${whole(smash[gender])} matches`);
  }
  await choose(page, "Women").click();
  await expect(matchRows(page, "women").first().locator(".em-when")).toContainText("Final");
  // Singles, upsets, rating gained and lost, and the matches.
  await expect(page.locator(".board-men.is-back")).toHaveCount(4);
  await expect(page.locator(".board-women.is-back")).toHaveCount(0);

  // A second choice in the address leaves the first one there, and a reload and Back keep both.
  await page.locator("#matches").getByRole("button", { name: "Newest first" }).click();
  await expect(page).toHaveURL(/show=women/);
  await expect(page).toHaveURL(/order=first/);
  const [match] = smashData.women;
  const winner = smashData.players[match?.[3] ?? -1]?.name ?? "";
  const top = matchRows(page, "women").first();
  await expect(top).toContainText(winner);
  await page.reload();
  await expect(top).toContainText(winner);
  await page.locator("#winners .board-women a").first().click();
  await expect(page).toHaveURL(/player/);
  await page.goBack();
  await expect(choose(page, "Women")).toHaveAttribute("aria-pressed", "true");
  await expect(top).toContainText(winner);
});

test("the choice made on Events goes along to an event, and an address with a choice wins", async ({ page }) => {
  await page.goto("events");
  await choose(page, "Women").click();
  await page.goto(`event?id=${smash.event_sk}`);
  await expect(choose(page, "Women")).toHaveAttribute("aria-pressed", "true");
  await page.goto(`event?id=${smash.event_sk}&show=men`);
  await expect(choose(page, "Men")).toHaveAttribute("aria-pressed", "true");
});

test("an event of only women has no switch, whatever was chosen, and says so", async ({ page }) => {
  await page.goto("events");
  await choose(page, "Men").click();
  await page.goto(`event?id=${womenOnly.event_sk}`);
  const bar = page.locator(".show-toggle");
  await expect(bar).toHaveText("Women only");
  await expect(bar.getByRole("button")).toHaveCount(0);
  await expect(page.locator(".deck")).toHaveCount(0);
  await expect(page.locator(".board-men")).toHaveCount(0);
  await expect(page.locator("#matches .board-women .count")).toContainText(`${whole(womenOnly.women)} matches`);
  // One list, as wide as one list is anywhere, and in the middle.
  const box = await page.locator("#matches .board-women").boundingBox();
  const width = page.viewportSize()?.width ?? 0;
  expect(box?.width).toBeLessThanOrEqual(862);
  expect(Math.abs((box?.x ?? 0) + (box?.width ?? 0) / 2 - width / 2)).toBeLessThan(12);
  await expect(page.locator("#wins a").first()).toBeVisible();
});

for (const width of [1366, 1100, 760, 375]) {
  test(`the small tabs stay where they are from Events to an event, at ${width}px`, async ({ page, isMobile }) => {
    test.skip(isMobile !== width < 600, "A phone has no scrollbar beside the page.");
    await page.setViewportSize({ width, height: 800 });
    await page.goto("events");
    const tabs = page.locator(".subnav");
    await expect(page.locator(".show-toggle")).toBeVisible();
    const before = (await tabs.boundingBox())?.y;
    for (const { event_sk } of [smash, womenOnly]) {
      let send = (): void => undefined;
      const sent = new Promise<void>((resolve) => {
        send = resolve;
      });
      await page.route("**/data/events/*.json", async (route) => {
        await sent;
        await route.continue();
      });
      await page.goto(`event?id=${event_sk}`);
      // Before the data is there, and after.
      await expect(page.locator(".loading")).toBeVisible();
      expect((await tabs.boundingBox())?.y).toBe(before);
      send();
      await expect(page.locator(".show-toggle")).toBeVisible();
      expect((await tabs.boundingBox())?.y).toBe(before);
      await page.unroute("**/data/events/*.json");
    }
  });
}

test("a match opens the two players, and Back keeps your place in the list", async ({ page }) => {
  await page.goto(`event?id=${season.event_sk}&show=men`);
  const rows = matchRows(page, "men");
  for (const count of [40, 80, 160]) {
    await page.locator("#matches").getByRole("button", { name: "Show more" }).click();
    await expect(rows).toHaveCount(count);
  }
  // Far enough that the first rows alone could not hold it.
  await rows.nth(100).evaluate((row) => scrollTo(0, scrollY + row.getBoundingClientRect().top - 300));
  const place = await page.evaluate(() => Math.round(scrollY));
  await rows.nth(100).locator(".em-sets a").click();
  await expect(page.locator(".card")).toHaveCount(2);
  await page.goBack();
  await expect(rows).toHaveCount(160);
  await expect.poll(() => page.evaluate(() => Math.round(scrollY))).toBe(place);
});

test("a player and an upset open their pages", async ({ page }) => {
  await page.goto(`event?id=${smash.event_sk}`);
  const winner = page.locator("#winners a").first();
  const name = (await winner.locator(".flag-name").first().textContent()) ?? "";
  await winner.click();
  await expect(page.getByRole("heading", heading)).toContainText(name);
  await page.goBack();
  await page.locator("#upsets a").first().click();
  await expect(page.locator(".card")).toHaveCount(2);
});

test("the event opens from the list of events, and the link at the end goes back there", async ({ page }) => {
  await page.goto("events");
  await page.getByRole("searchbox").fill(smash.name);
  await page.locator(".board-men").getByRole("link", { name: smash.name, exact: true }).click();
  await expect(page.getByRole("heading", heading)).toHaveText(smash.name);
  await page.getByRole("link", { name: "All events and league seasons" }).click();
  await expect(page.locator(".board-men")).toBeInViewport();
});

test("a season with a men's and a women's league: each list opens its own", async ({ page }) => {
  for (const [gender, name] of [
    ["women", "Women's matches"],
    ["men", "Men's matches"],
  ] as const) {
    await page.goto(`events?q=Bundesliga+2024%2F25&show=${gender}`);
    await page
      .locator(`.board-${gender} a`)
      .filter({ hasText: /^Bundesliga 2024\/25$/ })
      .click();
    await expect(page.locator(".hero-tile")).toHaveCount(1);
    await expect(page.locator(".hero-tile")).toContainText(name);
  }
});

test("the event opens from a match of a player, a title, and a streak", async ({ page }) => {
  const h1 = page.getByRole("heading", heading);
  await page.goto(`player?player=${first.player_sk}`);
  const cell = page.locator(".m-event a").first();
  const event = (await cell.textContent()) ?? "";
  await cell.click();
  await expect(h1).toHaveText(event);

  await page.goto("recent");
  const title = page.locator("#titles .fact-line a").first();
  const newest = (await title.textContent()) ?? "";
  await title.click();
  await expect(h1).toHaveText(newest);

  await page.goto("records");
  const record = page.locator("#titles details").first();
  await record.locator("summary").click();
  await record.getByRole("link", { name: /^All matches of/ }).click();
  await expect(page.locator("#winners")).toBeVisible();

  await page.goto("records");
  const streak = page.locator("#streaks details").first();
  await streak.locator("summary").click();
  const played = streak.locator("h4 a").first();
  const name = (await played.textContent()) ?? "";
  await played.click();
  await expect(h1).toHaveText(name);
});

test("no name is cut", async ({ page }) => {
  await page.goto(`event?id=${smash.event_sk}`);
  const cut = await page
    .locator("#matches .flag-name > span, #winners .flag-name > span")
    .evaluateAll((names) => names.filter((n) => n.scrollWidth > n.clientWidth + 1).map((n) => n.textContent));
  expect(cut).toEqual([]);
  // Nor is a word split over two lines, such as "VERDONSCHO" and "T".
  await page.goto(`event?id=${season.event_sk}`);
  const split = await page.locator(".flag-name > span").evaluateAll((names) =>
    names.flatMap((name) => {
      const text = name.firstChild;
      if (!(text instanceof Text)) return [];
      return [...text.data.matchAll(/\S+/g)].flatMap((word) => {
        const range = document.createRange();
        range.setStart(text, word.index);
        range.setEnd(text, word.index + word[0].length);
        return new Set([...range.getClientRects()].map((r) => Math.round(r.top))).size > 1 && !word[0].includes("-")
          ? [word[0]]
          : [];
      });
    }),
  );
  expect(split).toEqual([]);
});

test.describe("an event that is not there", () => {
  // The browser logs the missing file.
  test.use({ allowErrors: true });

  for (const query of ["?id=1", "?id=abc", ""]) {
    test(`says so for "event${query}", with a link to all events`, async ({ page }) => {
      await page.goto(`event${query}`);
      await expect(page.getByRole("heading", heading)).toHaveText("Event not found");
      await expect(page).toHaveTitle("Event not found · PingPongStats");
      await page.getByRole("link", { name: "All events and league seasons" }).click();
      await expect(page.getByRole("heading", heading)).toHaveText("Events");
    });
  }
});
