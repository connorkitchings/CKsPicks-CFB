import { expect, test } from "@playwright/test";

const fixture = "/?fixture=cfp&now=2026-12-20T12%3A00%3A00Z";

test("CFP defaults to upcoming round, shows split records, winner disagreement, matchup sheet and regular-season link", async ({ page }) => {
  await page.goto(fixture);
  await expect(page.getByRole("heading", { name: "College Football Playoff" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Quarterfinals" })).toHaveAttribute("aria-current", "page");
  await expect(page.getByText("No market line").first()).toBeVisible();
  await expect(page.getByText("Ohio State -8.0")).toBeVisible();
  await expect(page.getByTestId("cfp-record-prospective-spread")).toHaveText("0–0–0");
  await expect(page.getByTestId("cfp-record-spread")).toHaveText("1–0–0");
  await expect(page.getByTestId("cfp-winner-disagreement-1004")).toBeVisible();

  // Open Matchup Comparison Drawer from a Quarterfinal card
  await page.getByTestId("cfp-details-1004").click();
  const sheet = page.getByTestId("cfp-matchup-sheet");
  await expect(sheet).toBeVisible();
  await expect(sheet.getByRole("heading", { name: "Week 15 V5 ratings" })).toBeVisible();
  await expect(sheet.getByText("First-round bye")).toBeVisible();
  await expect(sheet.getByText("27 days rest")).toBeVisible();
  await page.getByTestId("cfp-matchup-close").click();
  await expect(sheet).toBeHidden();

  // First round retrospective & unforecasted card
  await page.getByRole("link", { name: "First round" }).click();
  await expect(page.getByText("Retrospective", { exact: true })).toBeVisible();
  await expect(page.getByText("No pregame forecast").first()).toBeVisible();
  await expect(page.getByTestId("matchup-link")).toHaveCount(0);

  // Unconfirmed round
  await page.getByRole("link", { name: "National championship" }).click();
  await expect(page.getByText("Matchups will appear after they are confirmed.")).toBeVisible();

  // Regular season archive link
  await page.getByRole("link", { name: "Regular season" }).click();
  await expect(page.getByRole("heading", { name: "Week 4 games" })).toBeAttached();
  await expect(page.getByTestId("cfp-record-spread")).toHaveCount(0);
  await expect(page.getByRole("link", { name: "College Football Playoff" })).toBeVisible();
});

test("CFP interactive bracket works on desktop with path highlighting and matchup sheet", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 860 });
  await page.goto(fixture);
  await page.getByTestId("cfp-view-bracket").click();
  await expect(page).toHaveURL(/view=bracket/);
  const bracket = page.getByTestId("cfp-bracket");
  await expect(bracket).toBeVisible();

  // Select Oregon to trace championship path (scope to visible desktop bracket)
  const desktop = bracket.locator(".hidden.lg\\:block");
  await desktop.locator('[data-slot-id="r1-1"] button[aria-pressed]').filter({ hasText: "Oregon" }).click();
  await expect(page.getByTestId("cfp-path-pill")).toContainText("Path: Oregon");
  await expect(desktop.locator('[data-slot-id="ncg"]')).toHaveAttribute("data-highlighted", "true");

  // Escape clears the path
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("cfp-path-pill")).toHaveCount(0);

  // Open Matchup Sheet from bracket node
  await desktop.locator('[data-slot-id="qf-2"]').getByRole("button", { name: /Inspect/ }).click();
  await expect(page.getByTestId("cfp-matchup-sheet")).toBeVisible();
  await page.getByTestId("cfp-matchup-close").click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(1280);
});

test("CFP mobile bracket carousel and market mode hide model data with zero overflow", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  await page.goto(`${fixture}&mode=market&cfp=1`);
  await expect(page.getByRole("heading", { name: "College Football Playoff" })).toBeVisible();
  await expect(page.getByTestId("cfp-record-spread")).toHaveCount(0);
  await expect(page.getByText("Oregon -8.0")).toHaveCount(0);
  await expect(page.getByText("Retrospective", { exact: true })).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);

  // Switch to mobile bracket in market mode
  await page.getByTestId("cfp-view-bracket").click();
  await expect(page.getByTestId("cfp-bracket-mobile")).toBeVisible();
  await expect(page.getByText("Week 15 V5 ratings")).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
});
