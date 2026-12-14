import assert from "node:assert/strict";
import { test } from "node:test";
import {
  adjustedConfig,
  adjustedExportSlug,
  chartDefinition,
  chartEmptyMessage,
  CHART_REGISTRY,
  describeDownsPoint,
  describePossessionPoint,
  downsConfig,
  efficiencyConfig,
  exportFilename,
  gameLogFootnote,
  gameLogMetricText,
  possessionConfig,
  possessionMetricText,
  possessionPopulation,
  readyKinds,
} from "./chart-config.ts";
import { buildMatchupStats, metricExposureLabel, sampleSizeText, unitMetrics, type TeamStatRow } from "./team-stats.ts";
import type { MetricSource, PossessionRow } from "./charts.ts";

/** Every user-facing string of the EPA-bearing chart surfaces for one source. */
function chartStrings(source: MetricSource): string {
  return JSON.stringify([
    readyKinds().map((kind) => chartDefinition(kind, source)),
    efficiencyConfig("offense", "ppa", source), efficiencyConfig("defense", "ppa", source),
    adjustedConfig(source),
    possessionConfig("epa_per_possession", source),
    downsConfig("offense", source), downsConfig("defense", source),
    gameLogMetricText("ppa", source).label, gameLogFootnote("ppa", source),
    chartEmptyMessage("adjusted", source),
  ]);
}

test("a PPA release never says EPA and a cfbfastR release never says PPA", () => {
  assert.doesNotMatch(chartStrings("ppa"), /\bEPA\b/);
  assert.doesNotMatch(chartStrings("cfbfastr"), /\bPPA\b/);
});

test("the PPA chart definitions are the registry itself", () => {
  for (const kind of readyKinds()) assert.equal(chartDefinition(kind, "ppa"), CHART_REGISTRY[kind]);
});

test("labels read EPA/play and EPA/poss for cfbfastR and PPA otherwise", () => {
  assert.equal(chartDefinition("adjusted", "cfbfastr").title, "Adjusted EPA/play");
  assert.equal(chartDefinition("adjusted", "ppa").title, "Adjusted PPA/play");
  assert.equal(gameLogMetricText("ppa", "cfbfastr").label, "EPA/play");
  assert.equal(gameLogMetricText("ppa", "ppa").label, "PPA/play");
  assert.equal(possessionMetricText("epa_per_possession", "cfbfastr").unit, "EPA per possession");
  assert.equal(possessionConfig("epa_per_possession", "cfbfastr").shortYLabel, "Def EPA/poss allowed");
  assert.equal(possessionConfig("epa_per_possession", "ppa").shortYLabel, "Def PPA/poss allowed");
});

test("sample wording names retained plays and complete possessions for cfbfastR only", () => {
  assert.equal(efficiencyConfig("offense", "ppa", "cfbfastr").ySample, "retained plays");
  assert.equal(efficiencyConfig("offense", "ppa", "ppa").ySample, "plays with PPA");
  assert.equal(adjustedConfig("cfbfastr").xSample, "offense retained plays");
  assert.equal(downsConfig("offense", "cfbfastr").xSample, "retained early-down plays");
  assert.equal(possessionConfig("epa_per_possession", "cfbfastr").xSample, "offensive complete possessions");
  assert.equal(possessionConfig("ppp", "cfbfastr").xSample, "offensive possessions");
});

test("only the cfbfastR EPA per possession is described as FBS-vs-FBS", () => {
  assert.match(possessionConfig("epa_per_possession", "cfbfastr").footnote, /FBS vs FBS games/);
  assert.match(possessionConfig("ppp", "cfbfastr").footnote, /FCS opponents included/);
  assert.match(possessionConfig("epa_per_possession", "ppa").footnote, /FCS opponents included/);
  assert.equal(possessionPopulation("epa_per_possession", "cfbfastr"), "FBS teams, FBS vs FBS games");
  assert.equal(possessionPopulation("ppp", "cfbfastr"), "FBS teams, all games");
});

test("export filenames say epa for cfbfastR and keep the PPA names", () => {
  const possession = (source: MetricSource) => exportFilename("possession", 2026, 3, "offense", possessionMetricText("epa_per_possession", source).slug);
  assert.equal(possession("cfbfastr"), "stratum-possession-epa-per-possession-2026-through-week-3.png");
  assert.equal(possession("ppa"), "stratum-possession-ppa-per-possession-2026-through-week-3.png");
  const adjusted = (source: MetricSource) => exportFilename("adjusted", 2026, 3, "offense", adjustedExportSlug(source));
  assert.equal(adjusted("cfbfastr"), "stratum-adjusted-epa-per-play-2026-through-week-3.png");
  assert.equal(adjusted("ppa"), "stratum-adjusted-2026-through-week-3.png");
});

test("downs tooltips name the source's metric", () => {
  const point = { team: "A", conference: "SEC", x: 0.1, y: 0.4, n: 50 };
  assert.match(describeDownsPoint(point, "offense", "cfbfastr"), /Early-down EPA \+0\.1/);
  assert.match(describeDownsPoint(point, "offense", "ppa"), /Early-down PPA \+0\.1/);
});

test("possession tooltips report incomplete possessions when the row carries them", () => {
  const row = (role: "offense" | "defense", incompletePossessions?: number): PossessionRow => ({
    asOfWeek: 4, team: "A", role, measurementId: "epa_per_possession", rawValue: 0.2, adjustedValue: 0.1,
    opponentAdjustment: 0.1, adjustedRank: 1, cohortSize: 1, primaryExposure: 33, games: 3, incompletePossessions,
  });
  const point = { team: "A", conference: "SEC", x: 0.1, y: 0.1, n: 33 };
  const tooltip = (incomplete?: number) => describePossessionPoint(point, {
    points: [point], ranks: { A: { offense: 1, defense: 1 } },
    roles: { A: { offense: row("offense", incomplete), defense: row("defense", incomplete) } },
  }, "epa_per_possession", "cfbfastr");
  assert.match(tooltip(2), /3 games, 33 complete possessions, 2 incomplete excluded/);
  assert.doesNotMatch(tooltip(undefined), /incomplete/);
});

test("unit metrics swap to the snapshot ids and EPA labels in the same order", () => {
  const ppa = unitMetrics("ppa");
  const epa = unitMetrics("cfbfastr");
  assert.equal(epa.length, ppa.length);
  const changed = epa.flatMap((metric, i) => (metric.label === ppa[i].label ? [] : [[ppa[i].key, metric.key, metric.label]]));
  assert.deepEqual(changed, [
    ["epa_per_possession", "epa_per_possession", "EPA/possession"],
    ["ppa_per_play", "epa_per_play", "EPA/play"],
    ["early_down_epa", "early_down_epa", "Early-down EPA"],
    ["epa_pass", "epa_pass", "Pass EPA/play"],
    ["epa_rush", "epa_rush", "Rush EPA/play"],
  ]);
});

test("matchup rows of a cfbfastR release read the snapshot metric and its coverage", () => {
  const stat = (team: string, role: "offense" | "defense", metric: string, extra: Partial<TeamStatRow> = {}): TeamStatRow =>
    ({ team, role, metric, value: 0.12, n: 44, games: 4, rank: 5, cohortSize: 134, tied: false, ...extra });
  const rows = [stat("A", "offense", "epa_per_play"), stat("A", "offense", "epa_per_possession", { incomplete: 3 })];
  const built = buildMatchupStats(rows, 5, "A", "B", "cfbfastr")!.awayOffVsHomeDef;
  const byKey = Object.fromEntries(built.map((row) => [row.key, row]));
  assert.equal(byKey.epa_per_play.offenseValue, "+0.12");
  assert.equal(byKey.epa_per_play.exposure, "retained plays");
  assert.equal(byKey.epa_per_possession.offenseIncomplete, 3);
  assert.equal(byKey.ppa_per_play, undefined);
});

test("the sample-size line adds excluded possessions only when known", () => {
  assert.equal(sampleSizeText(44, metricExposureLabel("epa_per_possession", "cfbfastr"), 4, 3), "44 complete possessions (3 incomplete excluded) · 4 games");
  assert.equal(sampleSizeText(44, metricExposureLabel("epa_per_possession"), 4), "44 possessions · 4 games");
});
