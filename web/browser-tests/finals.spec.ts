import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import type { FinalsData } from "@/data/types";
import { expect, test } from "./site";

const data = JSON.parse(readFileSync(resolve(import.meta.dirname, "../public/data/finals.json"), "utf8")) as FinalsData;

const recordOf = (sk: string) => {
  const won = data.finals.filter((f) => f.winner === sk).length;
  const lost = data.finals.filter((f) => f.loser === sk).length;
  return { sk, won, lost, name: data.players[sk]?.name ?? "" };
};
const records = Object.keys(data.players).map(recordOf);
/** With many finals, won and lost: has the Clutch panel too. */
const busy = records.filter((r) => r.lost > 0).sort((a, b) => b.won - a.won)[0] as (typeof records)[number];

test("the finals record of a player opens those finals, and Back returns", async ({ page }) => {
  await page.goto(`player?player=${busy.sk}`);
  // Under "By round", and on the Stats tab under "Clutch".
  const link = page.getByRole("link", { name: /see these finals$/ });
  await expect(link).toHaveText(`${busy.won} W / ${busy.lost} L`);
  await page.getByRole("tab", { name: "Stats" }).click();
  await expect(link).toHaveText(`${busy.won} W / ${busy.lost} L`);
  await link.click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(`Finals of ${busy.name}`);
  await expect(page.locator(".finals-year .is-won")).toHaveCount(busy.won);
  await expect(page.locator(".finals-year .is-lost")).toHaveCount(busy.lost);
  await page.goBack();
  await expect(link).toBeInViewport();
  await expect(page.getByRole("tab", { selected: true })).toHaveText("Stats");
});

test("a lost final shows the player's own sets first, and a final opens the two players", async ({ page }) => {
  await page.goto(`finals?player=${busy.sk}`);
  const lost = page.locator(".finals-year .is-lost strong").first();
  const [, own, other] = /^Lost (\d)–(\d)$/.exec((await lost.textContent()) ?? "") ?? [];
  expect(Number(own)).toBeLessThan(Number(other));
  await page.locator(".finals-year a").first().click();
  await expect(page.locator(".card")).toHaveCount(2);
});

test("the records open the finals, and a player there opens theirs", async ({ page }) => {
  await page.goto("records");
  await page.getByRole("link", { name: /^All singles finals/ }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Finals");
  const row = page.locator("#most-won a").first();
  const won = Number(await row.locator("strong").textContent());
  await row.click();
  await expect(page.locator(".finals-year .is-won")).toHaveCount(won);
  await page.getByRole("link", { name: /^Everyone's finals/ }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Finals");
});

test("Show more adds finals, until all are there", async ({ page }) => {
  await page.goto("finals");
  const rows = page.locator("#newest li");
  const more = page.getByRole("button", { name: "Show more" });
  await expect(rows).toHaveCount(20);
  await more.click();
  await expect(rows).toHaveCount(60);
  // The other taps in one go: one by one, each with a snapshot for the trace, a busy computer needs 30 seconds.
  await more.evaluate((button: HTMLButtonElement) => {
    for (let taps = 0; !button.hidden && taps < 500; taps++) button.click();
  });
  await expect(more).toBeHidden();
  await expect(rows).toHaveCount(data.finals.length);
});

test("a player without a final, or an unknown one, gets the finals of everyone", async ({ page }) => {
  await page.goto("finals?player=1");
  await expect(page.locator(".lead")).toContainText("That player has no singles final.");
  await expect(page.locator("#newest li")).toHaveCount(20);
});
