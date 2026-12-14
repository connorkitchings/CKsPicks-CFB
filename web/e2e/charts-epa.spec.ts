import { expect, test, type Page } from "@playwright/test";
import { gotoHydrated, openUnitStats, unitStats } from "./helpers";

// `?fixture=epa` serves a `charts_v3` release (cfbfastR EPA); no fixture serves PPA. The EPA
// matchup is a test-only game id (`EPA_GAME_ID`).
const EPA_MATCHUP = "/matchup/987660";

const main = (page: Page) => page.locator("#main-content");

async function downloadName(page: Page): Promise<string> {
  const download = page.waitForEvent("download");
  await page.getByTestId("chart-download").click();
  return (await download).suggestedFilename();
}

test.describe("graphs of a charts_v3 release", () => {
  test("the adjusted chart is labeled and exported as EPA/play", async ({ page }) => {
    await gotoHydrated(page, "/stats?chart=adjusted&week=3&fixture=epa");
    await expect(page).toHaveTitle(/Adjusted EPA\/play graph/);
    await expect(page.getByRole("link", { name: "Adjusted EPA/play" })).toHaveAttribute("aria-current", "page");
    await expect(page.getByText("Adjusted offense EPA/play", { exact: true })).toBeVisible();
    await expect(page.getByTestId("chart-footnote")).toContainText("expected points added (cfbfastR model)");
    await expect(page.getByTestId("scatter-chart").locator("g[data-team]")).toHaveCount(16);
    await expect(main(page)).not.toContainText("PPA");
    expect(await downloadName(page)).toBe("stratum-adjusted-epa-per-play-2026-through-week-3.png");
  });

  test("the possession chart serves EPA per possession over FBS-vs-FBS games", async ({ page }) => {
    await gotoHydrated(page, "/stats?chart=possession&week=3&fixture=epa&metric=epa_per_possession");
    await expect(page.getByText("Adjusted defense EPA per possession allowed", { exact: true })).toBeVisible();
    await expect(page.getByTestId("chart-subtitle")).toHaveText("2026 · FBS teams, FBS vs FBS games · Through Week 3");
    await expect(page.getByTestId("scatter-chart").locator("g[data-team]")).toHaveCount(16);
    await expect(main(page)).not.toContainText("PPA");
    expect(await downloadName(page)).toBe("stratum-possession-epa-per-possession-2026-through-week-3.png");

    await page.getByTestId("possession-metric-ppp").click();
    await expect(page.getByTestId("chart-subtitle")).toHaveText("2026 · FBS teams, all games · Through Week 3");
  });

  test("the game log offers EPA/play", async ({ page }) => {
    await gotoHydrated(page, "/stats?chart=game-log&fixture=epa&team=Alabama&metric=ppa");
    await expect(page.getByTestId("game-log-metric-ppa")).toHaveText("EPA/play");
    await expect(page.getByTestId("game-log-header")).toContainText("EPA/play");
    await expect(page.getByTestId("game-log-season-offense")).not.toContainText("n/a");
    await expect(main(page)).not.toContainText("PPA");
  });

  test("the downs chart plots early-down EPA", async ({ page }) => {
    await gotoHydrated(page, "/stats?chart=downs&week=3&fixture=epa");
    await expect(page.getByText("Early Down EPA/play (1st & 2nd)", { exact: true })).toBeVisible();
    await expect(page.getByTestId("scatter-chart").locator("g[data-team]")).toHaveCount(16);
    await expect(main(page)).not.toContainText("PPA");
  });

  test("a PPA release keeps its PPA labels and filename", async ({ page }) => {
    await gotoHydrated(page, "/stats?chart=adjusted&week=3");
    await expect(page.getByText("Adjusted offense PPA/play", { exact: true })).toBeVisible();
    await expect(main(page)).not.toContainText("EPA");
    expect(await downloadName(page)).toBe("stratum-adjusted-2026-through-week-3.png");
  });
});

test.describe("team and matchup pages of a charts_v3 release", () => {
  test("the unit profile summarizes with EPA/poss", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await gotoHydrated(page, "/teams/Texas?fixture=epa");
    const offense = page.getByTestId("unit-offense");
    await expect(offense.locator("summary")).toContainText(/EPA\/poss\s*[-−+]?\d/);
    await offense.locator("summary").click();
    await expect(offense.getByText("EPA/possession", { exact: true })).toBeVisible();
    await expect(page.locator("#team-unit-profile")).not.toContainText("PPA");
  });

  test("the matchup table shows EPA metrics and no PPA", async ({ page }) => {
    await gotoHydrated(page, EPA_MATCHUP);
    await openUnitStats(page);
    const table = unitStats(page).getByRole("table").first();
    for (const label of ["EPA/possession", "EPA/play", "Pass EPA/play"]) {
      const escaped = label.replace(/[/]/g, "\\/");
      await expect(table.locator("td").filter({ hasText: new RegExp(`^${escaped}`) }).first()).toBeVisible();
    }
    await expect(table.locator("tbody tr").filter({ has: page.locator("td") })).toHaveCount(14);
    // Not a bare "PPA": the "APP" abbreviation runs into "Appalachian" in textContent.
    await expect(unitStats(page)).not.toContainText(/PPA(?![a-z])/);
  });
});
