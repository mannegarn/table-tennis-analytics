// The points of every set, on each page with a list of matches.

import type { EventData, HistoryFile, HistoryPoint } from "@/data/types";
import { formatScore } from "@/lib/format";
import { expect, first, listTab, readData, smash, test } from "./site";

const { points } = readData<HistoryFile>(`history/${first.player_sk}.json`);
/** With points of the sets, the newest first. */
const known = points.filter((p) => p.sets).reverse();
const lost = known.find((p) => p.result === "L") as HistoryPoint;

/** "11-8 9-11" as on the page. flip: the other player first. */
const shown = (sets: string, flip = false): string =>
  sets
    .split(" ")
    .map((set) => formatScore(set, flip))
    .join(" ");

test("the matches of a player have the points of every set, the player's own first", async ({ page }) => {
  await page.goto(`player?player=${first.player_sk}&tab=matches`);
  const [last] = known as [HistoryPoint];
  const line = page.locator(".pl-matches .set-points").first();
  await expect(line).toHaveText(shown(last.sets ?? ""));
  // As many dark ones as sets won.
  await expect(line.locator(".is-won")).toHaveCount(Number(last.score?.split("-")[0]));
});

test("head to head has the winner's points first, also after a loss of the first player", async ({ page }) => {
  await page.goto(`h2h?player=${first.player_sk}&compare=${lost.opponent_sk}`);
  const row = page.locator(".h2h-match", { hasText: shown(lost.sets ?? "", true) }).first();
  await expect(row).toContainText(`${lost.opponent} won`);
  await expect(row).toContainText(formatScore(lost.score, true));
});

test("an event has them in the final rounds and in the list of all matches", async ({ page }) => {
  const event = readData<EventData>(`events/${smash.event_sk}.json`);
  const final = event.men.find(([, round, team]) => round === "F" && !team);
  const sets = shown(final?.[11] ?? "");
  expect(sets).not.toBe("");
  await page.goto(`event?id=${smash.event_sk}`);
  await page.locator(".board-men .open-line", { hasText: "Final rounds" }).locator("summary").click();
  await expect(page.locator(".board-men .round-match").last()).toContainText(sets);
  await listTab(page, "Matches").click();
  await expect(page.locator(".board-men .match-row").first().locator(".set-points")).toHaveText(sets);
});
