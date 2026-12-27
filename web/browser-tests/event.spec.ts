import type { EventData } from "@/data/types";
import { formatScore } from "@/lib/format";
import { events, expect, first, readData, smash, test } from "./site";

const open = (sk: string): EventData => readData<EventData>(`events/${sk}.json`);
const smashData = open(smash.event_sk);
/** The longest league season, so the match table has thousands of rows. */
const season = [...events].sort((a, b) => b.men + b.women - a.men - a.women)[0] as (typeof events)[number];
const seasonData = open(season.event_sk);

const heading = { level: 1 } as const;
const whole = (n: number): string => n.toLocaleString("en-US");

test("a singles event shows both winners, and the rounds up to the final", async ({ page }) => {
  await page.goto(`event?id=${smash.event_sk}`);
  for (const gender of ["men", "women"] as const) {
    const title = smashData.titles[gender];
    if (!title) throw new Error(`No ${gender}'s winner in ${smash.name}`);
    const [winner, loser] = [smashData.players[title.winner]?.name ?? "", smashData.players[title.loser]?.name ?? ""];
    const row = page.locator("#winners a").filter({ hasText: winner });
    // \u2060 is the invisible joiner that keeps a score on one line.
    const line = (await row.textContent())?.replaceAll("\u2060", "");
    expect(line).toContain(`Beat ${loser} ${formatScore(title.score)}`);
  }
  await expect(page.locator("#rounds h4")).toHaveText([
    ...["Quarter-finals", "Semi-finals", "Final"],
    ...["Quarter-finals", "Semi-finals", "Final"],
  ]);
  // Four quarter-finals, two semi-finals and a final, for men and women.
  await expect(page.locator("#rounds li")).toHaveCount(14);
  await expect(page.locator("#wins")).toHaveCount(0);
  await expect(page.locator(".hero-tile")).toContainText([whole(smash.men), whole(smash.women)]);
});

test("a league season has no winner, but who won the most matches", async ({ page }) => {
  await page.goto(`event?id=${season.event_sk}`);
  await expect(page.getByRole("heading", heading)).toHaveText(season.name);
  await expect(page.locator("#winners, #rounds")).toHaveCount(0);
  const wins = await page.locator("#wins .info-pair > div:first-child strong").allTextContents();
  const counts = wins.map(Number);
  expect(counts).toHaveLength(5);
  expect(counts).toEqual([...counts].sort((a, b) => b - a));
});

test("the match table adds rows as you scroll, and can start with the first match", async ({ page }) => {
  await page.goto(`event?id=${season.event_sk}`);
  const box = page.locator("#matches .scroll-box");
  const rows = box.locator("tbody tr");
  await expect(rows).toHaveCount(40);
  await box.evaluate((el) => {
    el.scrollTop = el.scrollHeight;
  });
  await expect.poll(() => rows.count()).toBeGreaterThan(40);

  const list = season.men > 0 ? seasonData.men : seasonData.women;
  const winner = (match: (typeof list)[number] | undefined): string => seasonData.players[match?.[3] ?? -1]?.name ?? "";
  await expect(rows.first()).toContainText(winner(list.at(-1)));
  await page.locator("#matches").getByRole("button", { name: /first/i }).click();
  await expect(rows.first()).toContainText(winner(list[0]));
  await expect(page).toHaveURL(/order=first/);
});

test("Women shows the women's matches, and a reload keeps that", async ({ page }) => {
  await page.goto(`event?id=${smash.event_sk}`);
  const summary = page.locator(".em-summary");
  await expect(summary).toContainText(`${whole(smash.men)} men's matches`);
  await page.locator("#matches").getByText("Women", { exact: true }).click();
  await expect(summary).toContainText(`${whole(smash.women)} women's matches`);
  await page.reload();
  await expect(summary).toContainText(`${whole(smash.women)} women's matches`);
});

test("a match opens the two players, and Back keeps your place in the table", async ({ page }) => {
  await page.goto(`event?id=${season.event_sk}`);
  const box = page.locator("#matches .scroll-box");
  await box.scrollIntoViewIfNeeded();
  // Far enough that the first rows alone could not hold it.
  for (let i = 0; i < 4; i++) {
    const before = await box.locator("tbody tr").count();
    await box.evaluate((el) => {
      el.scrollTop = el.scrollHeight;
    });
    await expect.poll(() => box.locator("tbody tr").count()).toBeGreaterThan(before);
  }
  const place = await box.evaluate((el) => {
    el.scrollTop = 6000;
    return el.scrollTop;
  });
  expect(place).toBe(6000);
  // The first match that is fully in view.
  const link = await box.evaluateHandle((el) => {
    const top = el.getBoundingClientRect().top + 60;
    return [...el.querySelectorAll<HTMLElement>(".em-sets a")].find((a) => a.getBoundingClientRect().top > top);
  });
  await link.asElement()?.click();
  await expect(page.locator(".card")).toHaveCount(2);
  await page.goBack();
  await expect.poll(() => box.evaluate((el) => el.scrollTop)).toBe(6000);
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
  await page.goto("about");
  await page.getByRole("searchbox").fill(smash.name);
  await page.locator(".event-table").getByRole("link", { name: smash.name, exact: true }).click();
  await expect(page.getByRole("heading", heading)).toHaveText(smash.name);
  await page.getByRole("link", { name: "All events and league seasons" }).click();
  await expect(page.locator(".event-table")).toBeInViewport();
});

test("a season with a men's and a women's league has a link to both", async ({ page }) => {
  await page.goto("about");
  await page.getByRole("searchbox").fill("Bundesliga 2024");
  const row = page
    .locator(".event-table tbody tr")
    .filter({ has: page.locator(".gender-links") })
    .first();
  await row.getByRole("link", { name: /Women$/ }).click();
  await expect(page.locator(".hero-tile")).toHaveCount(1);
  await expect(page.locator(".hero-tile")).toContainText("Women's matches");
});

test("the event opens from a match of a player, a title, and a streak", async ({ page }) => {
  const h1 = page.getByRole("heading", heading);
  await page.goto(`player?player=${first.player_sk}`);
  const cell = page.locator(".m-event a").first();
  const event = (await cell.textContent()) ?? "";
  await cell.click();
  await expect(h1).toHaveText(event);

  await page.goto("recent");
  const title = page.locator(".title-list b a").first();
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
    .locator("#matches .flag-name > span, #rounds .flag-name > span, #winners .flag-name > span")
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
      await expect(page.getByRole("heading", heading)).toHaveText("About PingPongStats");
    });
  }
});
