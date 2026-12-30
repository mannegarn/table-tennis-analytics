import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import type { FinalsData } from "@/data/types";
import { expect, listTab, loadLines, test } from "./site";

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
  await page.goto("records?list=titles");
  await page.locator(".board-men").getByRole("button", { name: "About this list" }).click();
  await page.getByRole("link", { name: /^All winners of singles events/ }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Winners");
  const row = page.locator(".board-men li a").first();
  const won = Number(await row.locator("strong").textContent());
  await row.click();
  await expect(page.locator(".finals-year .is-won")).toHaveCount(won);
  await page.getByRole("link", { name: /^All winners/ }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Winners");
});

test("Runners-up: who lost the most finals, and a player there opens them", async ({ page }) => {
  await page.goto("finals?show=men");
  await listTab(page, "Runners-up").click();
  await expect(page).toHaveURL(/list=runners-up/);
  const most = Math.max(...records.map(({ lost }) => lost));
  const men = new Set(data.finals.filter((final) => final.gender === "men").map((final) => final.loser));
  await expect(page.locator(".board-men .count")).toContainText(`${men.size} players`);
  const row = page.locator(".board-men li a").first();
  const lost = Number(await row.locator("strong").textContent());
  expect(lost).toBeLessThanOrEqual(most);
  expect(lost).toBe(Math.max(...records.filter(({ sk }) => men.has(sk)).map((r) => r.lost)));
  await row.click();
  await expect(page.locator(".finals-year .is-lost")).toHaveCount(lost);
});

test("Newest has every final, more and more as you scroll", async ({ page }) => {
  await page.goto("finals?show=men");
  await listTab(page, "Newest").click();
  const rows = page.locator(".board-men li");
  const men = data.finals.filter((final) => final.gender === "men");
  await expect(rows).toHaveCount(50);
  await expect(page.locator(".board-men .count")).toContainText(`${men.length} finals`);
  await loadLines(page, rows, men.length);
  await expect(rows).toHaveCount(men.length);
});

test("a player without a final, or an unknown one, gets the finals of everyone", async ({ page }) => {
  await page.goto("finals?player=1");
  await expect(page.locator(".lead")).toContainText("That player has no singles final.");
  await expect(page.locator(".board-men li")).toHaveCount(50);
});
