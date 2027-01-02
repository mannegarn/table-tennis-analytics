// The Rating distributions page: toggling curves, Show all / Clear all, scale switching and
// the cross-scale hint.

import type { Page } from "@playwright/test";
import { expect, test } from "./site";

const chip = (page: Page, name: string) => page.locator(".dist-picker").getByRole("button", { name, exact: true });

const scaleButton = (page: Page, name: string) =>
  page.getByRole("group", { name: "Scale" }).getByRole("button", { name, exact: true });

test("opens with Match, Sets and Points active, renders the chart and summary table", async ({ page }) => {
  await page.goto("distributions");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Rating distributions");

  for (const name of ["Match", "Sets", "Points"]) {
    await expect(chip(page, name)).toHaveAttribute("aria-pressed", "true");
  }
  await expect(page.locator('.dist-chip[aria-pressed="true"]')).toHaveCount(3);
  await expect(page.locator('.dist-chip[aria-pressed="false"]')).toHaveCount(9);

  const men = page.locator(".board-men");
  await expect(men.locator(".count")).toContainText("3 curves");
  await expect(men.locator(".dist-summary tbody tr")).toHaveCount(3);
  await expect(men.locator(".dist-chart canvas")).toBeVisible();
  await expect(men.locator(".dist-empty")).toBeHidden();
  await expect(men.locator(".dist-note")).toBeHidden();
});

test("toggling Serve on and off updates aria-pressed, URL and summary table", async ({ page }) => {
  await page.goto("distributions");
  const serve = chip(page, "Serve");
  const rows = page.locator(".board-men .dist-summary tbody tr");

  await expect(serve).toHaveAttribute("aria-pressed", "false");
  await serve.click();
  await expect(serve).toHaveAttribute("aria-pressed", "true");
  await expect(page).toHaveURL(/kinds=match,sets,points,serve/);
  await expect(rows).toHaveCount(4);
  await expect(page.locator(".board-men .dist-summary")).toContainText("Serve");

  await serve.click();
  await expect(serve).toHaveAttribute("aria-pressed", "false");
  await expect(page).not.toHaveURL(/kinds=/);
  await expect(rows).toHaveCount(3);
});

test("Show all turns all 12 on and Clear all shows the empty state", async ({ page }) => {
  await page.goto("distributions");
  const men = page.locator(".board-men");

  await chip(page, "Show all").click();
  await expect(page.locator('.dist-chip[aria-pressed="true"]')).toHaveCount(12);
  await expect(men.locator(".count")).toContainText("12 curves");
  await expect(men.locator(".dist-summary tbody tr")).toHaveCount(12);

  await chip(page, "Clear all").click();
  await expect(page.locator('.dist-chip[aria-pressed="true"]')).toHaveCount(0);
  await expect(page).toHaveURL(/kinds=none/);
  await expect(men.locator(".count")).toContainText("0 curves");
  await expect(men.locator(".dist-empty")).toBeVisible();
  await expect(men.locator(".dist-empty")).toHaveText("Turn on one or more ratings above to compare their curves.");
  await expect(men.locator(".dist-summary")).toHaveCount(0);

  await page.reload();
  await expect(page.locator('.dist-chip[aria-pressed="true"]')).toHaveCount(0);
  await expect(men.locator(".dist-empty")).toBeVisible();
});

test("switching Raw, Same mean and Standardised persists in the URL across reload", async ({ page }) => {
  await page.goto("distributions");
  await expect(scaleButton(page, "Raw")).toHaveAttribute("aria-pressed", "true");
  await expect(page).not.toHaveURL(/scale=/);

  await scaleButton(page, "Same mean").click();
  await expect(scaleButton(page, "Same mean")).toHaveAttribute("aria-pressed", "true");
  await expect(page).toHaveURL(/scale=mean/);

  await scaleButton(page, "Standardised").click();
  await expect(scaleButton(page, "Standardised")).toHaveAttribute("aria-pressed", "true");
  await expect(page).toHaveURL(/scale=standard/);

  await page.reload();
  await expect(scaleButton(page, "Standardised")).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".board-men .dist-chart canvas")).toBeVisible();

  await scaleButton(page, "Raw").click();
  await expect(scaleButton(page, "Raw")).toHaveAttribute("aria-pressed", "true");
  await expect(page).not.toHaveURL(/scale=/);
});

test("shows the cross-scale hint when Consistency and ratings are mixed off Standardised", async ({ page }) => {
  await page.goto("distributions");
  const note = page.locator(".board-men .dist-note");
  await expect(note).toBeHidden();

  await chip(page, "Consistency").click();
  await expect(note).toBeVisible();
  await expect(note).toContainText("Switch to Standardised");

  await scaleButton(page, "Same mean").click();
  await expect(note).toBeVisible();

  await scaleButton(page, "Standardised").click();
  await expect(note).toBeHidden();

  await scaleButton(page, "Raw").click();
  await expect(note).toBeVisible();

  // Consistency alone has its own scale, so the cross-scale hint hides.
  await chip(page, "Match").click();
  await chip(page, "Sets").click();
  await chip(page, "Points").click();
  await expect(note).toBeHidden();
});

test("fits at 360px with all 12 series active without horizontal overflow", async ({ page, isMobile }) => {
  test.skip(!isMobile, "Only a phone is this narrow.");
  await page.setViewportSize({ width: 360, height: 780 });
  await page.goto("distributions");
  await chip(page, "Show all").click();
  await expect(page.locator(".board-men .dist-summary tbody tr")).toHaveCount(12);

  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(0);
});
