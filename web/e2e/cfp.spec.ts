import { expect, test } from "@playwright/test";

const fixture = "/?fixture=cfp&now=2026-12-20T12%3A00%3A00Z";

test("CFP defaults to the upcoming round, displays unlined forecasts, and links to regular-season results", async ({ page }) => {
  await page.goto(fixture);
  await expect(page.getByRole("heading", { name: "College Football Playoff" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Quarterfinals" })).toHaveAttribute("aria-current", "page");
  await expect(page.getByText("No market line").first()).toBeVisible();
  await expect(page.getByText("Ohio State -8.0")).toBeVisible();
  await expect(page.getByTestId("cfp-record-spread")).toHaveText("1–0–0");
  await page.getByRole("link", { name: "First round" }).click();
  await expect(page.getByText("Retrospective", { exact: true })).toBeVisible();
  await expect(page.getByText("No pregame forecast").first()).toBeVisible();
  await expect(page.getByTestId("matchup-link")).toHaveCount(0);
  await page.getByRole("link", { name: "National championship" }).click();
  await expect(page.getByText("Matchups will appear after they are confirmed.")).toBeVisible();
  await page.getByRole("link", { name: "Regular season" }).click();
  await expect(page.getByRole("heading", { name: "Week 4 games" })).toBeAttached();
  await expect(page.getByTestId("cfp-record-spread")).toHaveCount(0);
  await expect(page.getByRole("link", { name: "College Football Playoff" })).toBeVisible();
});

test("CFP market mode hides model output, and the phone layout fits 320px", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  await page.goto(`${fixture}&mode=market&cfp=1`);
  await expect(page.getByRole("heading", { name: "College Football Playoff" })).toBeVisible();
  await expect(page.getByTestId("cfp-record-spread")).toHaveCount(0);
  await expect(page.getByText("Oregon -8.0")).toHaveCount(0);
  await expect(page.getByText("Retrospective", { exact: true })).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
});
