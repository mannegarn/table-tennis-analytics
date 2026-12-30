import type { Locator, Page } from "@playwright/test";
import { BEFORE_AND_AFTER } from "@/components/change-lists";
import type { AboutData, RecentData, RecordsData } from "@/data/types";
import { formatWhole } from "@/lib/format";
import { countText, type LeagueCoverage, leagueCoverage, listEvents } from "@/stats/events-view";
import { COMING_LEAGUES } from "@/stats/leagues";
import { biggestDrops, biggestRises, mostWins, ratedOnly } from "@/stats/player-lists";
import { events, expect, first, listTab, readData, test } from "./site";

const recent = readData<RecentData>("recent.json");
const records = readData<RecordsData>("records.json");

test("About, Data: Details opens the competitions of a league", async ({ page }) => {
  await page.goto("coverage");
  await page.getByRole("button", { name: "Show the competitions in WTT + ITTF" }).click();
  await expect(page.locator(".league-group.is-open .competition-row").first()).toBeVisible();
});

test("About, Data: a league still to come has no numbers and no button", async ({ page }) => {
  await page.goto("coverage");
  for (const { name } of COMING_LEAGUES) {
    const row = page.locator("#covered").getByRole("row", { name: new RegExp(name) });
    // One cell for all columns, so there are no empty ones.
    await expect(row.getByRole("cell")).toHaveText(["Coming soon"]);
    await expect(row.getByRole("button")).toHaveCount(0);
  }
  await expect(page.locator("#covered tbody tr").last()).toContainText("Coming soon");
});

test("About, Data: the table has the numbers of the data, and both tables agree", async ({ page }) => {
  const about = readData<AboutData>("about.json");
  await page.goto("coverage");
  const [total, years] = [page.locator(".totals table").first(), page.locator(".totals table").last()];
  const { men, women } = about.years;
  const sum = (rows: typeof men, what: "matches" | "every_point"): number => rows.reduce((n, row) => n + row[what], 0);
  const whole = (n: number): string => n.toLocaleString("en");
  const numbers = (what: "matches" | "every_point"): string[] =>
    [sum(men, what), sum(women, what), sum([...men, ...women], what)].map(whole);
  await expect(total.getByRole("row", { name: /^Matches/ }).locator("td")).toHaveText(numbers("matches"));
  await expect(total.getByRole("row", { name: /^Point breakdown/ }).locator("td")).toContainText(
    numbers("every_point"),
  );
  await expect(years.locator("tbody tr")).toHaveCount(men.length);
  const newest = years.locator("tbody tr").first();
  await expect(newest.locator("th")).toHaveText(String(men.at(-1)?.year));
  await expect(newest.locator("td").first()).toHaveText(whole(men.at(-1)?.matches ?? 0));
  // The league table below counts the same matches.
  expect(sum([...men, ...women], "matches")).toBe(about.events.reduce((n, event) => n + event.men + event.women, 0));
});

test("About, Project: three stages with their tools, and the code", async ({ page }) => {
  await page.goto("about");
  await expect(page.locator(".stage h3")).toHaveText(["Collection", "Processing", "Front end"]);
  for (const tool of ["Python", "PostgreSQL", "dbt and SQL", "TypeScript and Vite"]) {
    await expect(page.locator(".stage dt").filter({ hasText: tool }).first()).toBeVisible();
  }
  await expect(page.locator("main")).not.toContainText("Streamlit"); // It is only in the menu and the footer.
  // Each tool has its logo, and a screen reader hears its name once.
  const tools = page.locator(".stage dt");
  await expect(tools.locator("svg")).toHaveCount(await tools.count());
  await expect(tools.locator("[aria-hidden=true] svg")).toHaveCount(await tools.count());
  await expect(page.getByRole("link", { name: "Code on GitHub" })).toHaveAttribute("href", /^https:\/\/github\.com\//);
});

test("About, Project: the totals in the header are those of the data", async ({ page }) => {
  await page.goto("about");
  const matches = events.reduce((sum, e) => sum + e.men + e.women, 0);
  await expect(page.locator(".score-tile strong").first()).toHaveText(formatWhole(matches));
  // And under it the men and the women.
  const numbers = page.locator(".score-tile").first().locator("small");
  const of = (gender: "men" | "women"): number => events.reduce((sum, e) => sum + e[gender], 0);
  await expect(numbers).toHaveText([`${formatWhole(of("men"))} men`, `${formatWhole(of("women"))} women`]);
});

test("About, Data: the link under the table opens the Events page", async ({ page }) => {
  await page.goto("coverage");
  await page.getByRole("link", { name: "All events and league seasons" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Events");
});

/** The league with the most events, and one of a few competitions. */
const rows = leagueCoverage(events);
const [largest] = rows as [LeagueCoverage];
const small = rows.find((r) => r.competitions.length === 2 && r.seasons + r.events < 30) as LeagueCoverage;
const listing = listEvents(events);
const countOf = (row: LeagueCoverage): number => row.seasons + row.events;
const countButton = (page: Page, row: LeagueCoverage): Locator =>
  page.getByRole("button", { name: `${countText(row)}: ${row.league.name}`, exact: true });

test("About, Data: a count opens a window with all events of that league, each with a link", async ({ page }) => {
  await page.goto("coverage");
  await countButton(page, largest).click();
  const window = page.getByRole("dialog", { name: largest.league.name });
  await expect(window).toBeVisible();
  await expect(window.locator(".pop-events-count")).toHaveText(countText(largest));
  const lines = window.locator("li");
  await expect(lines).toHaveCount(40);
  const box = window.locator(".pop-events-box");
  await expect
    .poll(
      async () => {
        await box.evaluate((el) => {
          el.scrollTop = el.scrollHeight;
        });
        return lines.count();
      },
      { intervals: [50], timeout: 15_000 },
    )
    .toBe(countOf(largest));
  for (const line of [lines.first(), lines.last()]) await expect(line.getByRole("link").first()).toBeVisible();

  await window.getByRole("searchbox").fill("zzzz");
  await expect(window.locator(".pop-events-count")).toHaveText("Nothing found");
  await window.getByRole("searchbox").fill("");
  const [competition] = largest.competitions;
  await window.getByLabel("Competition").selectOption(competition?.name ?? "");
  await expect(window.locator(".pop-events-count")).toHaveText(countText(competition ?? largest));
});

test("About, Data: a small league has buttons for its competitions and no search", async ({ page }) => {
  await page.goto("coverage");
  await countButton(page, small).click();
  const window = page.getByRole("dialog", { name: small.league.name });
  await expect(window.locator("li")).toHaveCount(countOf(small));
  await expect(window.getByRole("searchbox")).toHaveCount(0);
  const before = await window.boundingBox();
  for (const competition of small.competitions) {
    await window.getByRole("button", { name: competition.name, exact: true }).click();
    await expect(window.locator("li")).toHaveCount(competition.seasons + competition.events);
    // The window keeps its size.
    expect(await window.boundingBox()).toEqual(before);
  }
});

test("About, Data: the count of one competition opens the window on that competition", async ({ page }) => {
  await page.goto("coverage");
  await page.getByRole("button", { name: `Show the competitions in ${largest.league.name}` }).click();
  const competition = largest.competitions[1] as LeagueCoverage["competitions"][number];
  await page
    .getByRole("button", { name: `${countText(competition)}: ${largest.league.name}, ${competition.name}` })
    .click();
  const window = page.getByRole("dialog", { name: largest.league.name });
  await expect(window.getByLabel("Competition")).toHaveValue(competition.name);
  await expect(window.locator(".pop-events-count")).toHaveText(countText(competition));
  // A tap on the count did not close the competitions again.
  await expect(page.locator(".league-group.is-open")).toHaveCount(1);
});

test("About, Data: ×, Esc, a tap outside and Back close the window, and the focus returns", async ({ page }) => {
  await page.goto("coverage");
  const button = countButton(page, largest);
  const window = page.getByRole("dialog", { name: largest.league.name });
  const ways: (() => Promise<unknown>)[] = [
    () => window.getByRole("button", { name: "Close" }).click(),
    () => page.keyboard.press("Escape"),
    // The first Esc in a search box with text must do it too.
    async () => {
      await window.getByRole("searchbox").fill("a");
      await page.keyboard.press("Escape");
    },
    () => page.mouse.click(5, 5),
    () => page.goBack(),
  ];
  for (const close of ways) {
    // With the keyboard only.
    await button.focus();
    await page.keyboard.press("Enter");
    await expect(window).toBeVisible();
    await expect.poll(() => page.evaluate(() => history.state?.popup)).toBe("pps-events");
    await close();
    await expect(window).toBeHidden();
    await expect(button).toBeFocused();
    await expect.poll(() => page.evaluate(() => history.state?.popup)).toBeUndefined();
  }
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("What is covered");
});

test("About, Data: Back from an event finds the window as it was, and then the page", async ({ page }) => {
  await page.goto("coverage");
  const button = countButton(page, largest);
  await button.scrollIntoViewIfNeeded();
  const place = await page.evaluate(() => Math.round(scrollY));
  await button.click();
  const window = page.getByRole("dialog", { name: largest.league.name });
  const [competition] = largest.competitions;
  if (!competition) throw new Error("No competition");
  await window.getByLabel("Competition").selectOption(competition.name);
  // Far enough that the first lines alone could not hold it.
  await window.locator(".pop-events-box").evaluate((el) => {
    el.scrollTop = el.scrollHeight;
  });
  await expect.poll(() => window.locator("li").count()).toBeGreaterThan(40);
  const scrolled = await window.locator(".pop-events-box").evaluate((el) => {
    el.scrollTop = el.scrollHeight / 2;
    return el.scrollTop;
  });
  const link = await window.locator(".pop-events-box").evaluateHandle((el) => {
    const top = el.getBoundingClientRect().top;
    return [...el.querySelectorAll("a")].find((a) => a.getBoundingClientRect().top > top + 40);
  });
  await link.asElement()?.click();
  await expect(page.locator(".hero-tile").first()).toBeVisible();

  await page.goBack();
  await expect(window).toBeVisible();
  await expect(window.getByLabel("Competition")).toHaveValue(competition.name);
  await expect.poll(() => window.locator(".pop-events-box").evaluate((el) => el.scrollTop)).toBe(scrolled);
  await page.goBack();
  await expect(window).toBeHidden();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("What is covered");
  await expect.poll(() => page.evaluate(() => Math.round(scrollY))).toBe(place);
});

test("About, Data: the window fits for every league, and its list has every line", async ({ page }) => {
  await page.goto("coverage");
  for (const row of rows) {
    await countButton(page, row).click();
    const window = page.getByRole("dialog", { name: row.league.name });
    await expect(window).toBeVisible();
    const tooWide = await window.evaluate((el) =>
      Math.max(...[el, ...el.querySelectorAll("*")].map((part) => part.getBoundingClientRect().right - innerWidth)),
    );
    expect(tooWide, row.league.name).toBeLessThanOrEqual(0);
    expect(listing.filter((l) => l.league === row.league.name)).toHaveLength(countOf(row));
    await page.keyboard.press("Escape");
    await expect(window).toBeHidden();
    await expect.poll(() => page.evaluate(() => history.state?.popup)).toBeUndefined();
  }
});

test("Records: a title opens to show each win, and a win opens the two players", async ({ page }) => {
  await page.goto("records?list=titles");
  const title = page.locator(".open-line").first();
  await expect(title.locator("ol")).toBeHidden();
  await title.locator("summary").click();
  await expect(title.locator("ol")).toContainText("Final");
  await title.locator("ol a").first().click();
  await expect(page.locator(".card")).toHaveCount(2);
});

test("Records: the number one of now is the one on the Ratings page", async ({ page }) => {
  await page.goto("records");
  await expect(page.locator(".number-one a").filter({ hasText: first.name })).toContainText(/since/i);
});

test("Records: a winning streak is the same on the page of the player", async ({ page }) => {
  await page.goto("records?list=streaks");
  const streak = page.locator(".open-line").first();
  const wins = Number.parseInt((await streak.locator("strong").textContent()) ?? "", 10);
  await streak.locator("summary").click();
  await expect(streak.locator("li:not(.is-end)")).toHaveCount(wins);
  await streak.locator(".details-link").click();
  await expect(page.locator(".streak-line b")).toHaveText(`${wins} matches`);
});

test("Records: losing streaks are one tap away, open the same way, and stay after a reload", async ({ page }) => {
  await page.goto("records?list=streaks&show=men");
  const line = page.locator(".board-men .open-line").first();
  await expect(line.locator(".fact-value")).toContainText("wins");
  await page.getByRole("group", { name: "Which streaks" }).getByRole("button", { name: "Losses" }).click();
  await expect(page).toHaveURL(/streaks=losses/);
  await page.reload();
  await expect(line.locator(".fact-value")).toContainText("losses");
  const losses = Number.parseInt((await line.locator("strong").textContent()) ?? "", 10);
  await line.locator("summary").click();
  await expect(line.locator("li:not(.is-end)")).toHaveCount(losses);
  // The win that ended one is not in red, like a loss.
  const ended = records.men.losing_streaks.findIndex(({ ended_by }) => ended_by);
  const other = page.locator(".board-men .open-line").nth(ended);
  if (ended > 0) await other.locator("summary").click();
  await expect(other.locator("li.is-end")).toHaveClass(/is-win/);
  await expect(other.locator("li.is-end")).toContainText("Beat ");
});

test("Records: a streak opens below its line, and a match opens the two players", async ({ page }) => {
  await page.goto("records?list=streaks");
  const streak = page.locator(".open-line").first();
  const summary = streak.locator("summary");
  await expect(streak.locator(".scroll-box")).toBeHidden();
  await summary.scrollIntoViewIfNeeded();
  const before = await summary.boundingBox();
  await summary.click();
  await expect(streak.locator(".scroll-box")).toBeVisible();
  expect(await summary.boundingBox()).toEqual(before);
  await streak.locator("li a").last().click();
  await expect(page.locator(".card")).toHaveCount(2);
});

test("Last 30 days: a title is with the men or the women, with links to the winner, the event and the final", async ({
  page,
}) => {
  await page.goto("recent");
  const titles = page.locator(".list-tabs");
  for (const gender of ["men", "women"] as const) {
    const won = recent.titles.filter((title) => title[gender]);
    await expect(titles.locator(`.board-${gender} .fact-row`)).toHaveCount(won.length);
    await expect(titles.locator(`.board-${gender} .fact-line`)).toHaveText(won.map(({ event }) => event));
  }
  const [title] = recent.titles.filter(({ men }) => men?.score);
  if (!title?.men) throw new Error("No final with a score in recent.json");
  const line = titles.locator(".board-men .fact-row").filter({ hasText: title.event });
  await line.getByRole("link", { name: title.men.winner.name, exact: true }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(title.men.winner.name);
  await page.goBack();
  await line.getByRole("link", { name: title.event }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(title.event);
  await page.goBack();
  await line.getByRole("link", { name: /^Compare / }).click();
  await expect(page.locator(".card")).toHaveCount(2);
});

test("Last 30 days: the most wins, and who rose and who fell the most", async ({ page }) => {
  await page.goto("recent");
  for (const gender of ["men", "women"] as const) {
    const { players } = recent[gender];
    const rated = ratedOnly(players);
    for (const [tab, sorted] of [
      ["Wins", mostWins(players)],
      ["Risers", biggestRises(rated, BEFORE_AND_AFTER)],
      ["Fallers", biggestDrops(rated, BEFORE_AND_AFTER)],
    ] as const) {
      await listTab(page, tab).click();
      const board = page.locator(`.board-${gender}`);
      await expect(board.locator(".count")).toContainText(`${sorted.length} players`);
      await expect(board.locator(".flag-name")).toHaveText(sorted.slice(0, 50).map(({ player }) => player.name));
    }
    await expect(page.locator(`.board-${gender} strong`).first()).toHaveText(/^−\d+$/);
  }
});

test("Last 30 days: a long name of an event or a player fits, also on a small phone", async ({ page, isMobile }) => {
  await page.route("**/data/recent.json", async (route) => {
    const response = await route.fetch();
    const data: RecentData = await response.json();
    const title = data.titles.find((t) => t.men);
    if (!title?.men) throw new Error("No men's title in recent.json");
    const winner = { ...title.men.winner, photo_url: null, flag_url: null };
    data.titles = [
      { ...title, event: "A very long name of an event that needs more than one line on every screen" },
      { ...title, men: { ...title.men, winner: { ...winner, name: "Alexandre-Konstantinos VAN DER PAPADOPOULOS" } } },
    ];
    await route.fulfill({ json: data });
  });
  if (isMobile) await page.setViewportSize({ width: 320, height: 700 });
  await page.goto("recent?show=men");
  const rows = page.locator(".board-men .fact-row");
  await expect(rows).toHaveCount(2);
  const wide = await rows.evaluateAll((all) => all.map((row) => row.scrollWidth - row.clientWidth));
  expect(Math.max(...wide)).toBeLessThanOrEqual(0);
});

test("Last 30 days: an upset opens the two players side by side", async ({ page }) => {
  await page.goto("recent?list=upsets");
  await page.locator(".board-men li a").first().click();
  await expect(page.locator(".card")).toHaveCount(2);
  await expect(page.locator(".versus")).toBeVisible();
});
