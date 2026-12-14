import assert from "node:assert/strict";
import test from "node:test";
import type { SQL } from "drizzle-orm";
import { PgDialect } from "drizzle-orm/pg-core";
import {
  compareReadbacks, FINAL_CLOSE_EXPECTATION, readRelease, sampleTables, validatePpaEvidence, type Readback,
} from "./release-readback.ts";
import { loadReleaseById } from "./season-release-context.ts";
import { RECORDED_PROJECTION_SETS } from "./season-release-query.ts";

type Rows = Array<Record<string, unknown>>;

const releaseRow = (overrides: Record<string, unknown> = {}) => ({
  release_id: "ppa-release", environment: "preview", season: 2026, active_week: 15,
  activated_at: "2026-12-07T00:00:00Z", status: "active", missing_projections: [],
  projection_keys: [...RECORDED_PROJECTION_SETS.resume_v1.keys], charts_v2_relations: true, charts_v3_relations: true,
  ...overrides,
});

/** Answers queries in order and records the SQL each one compiled to. */
function database(...responses: Rows[]) {
  const queries: Array<{ sql: string; params: unknown[] }> = [];
  const execute = async (query: SQL) => {
    queries.push(new PgDialect().sqlToQuery(query));
    const rows = responses.shift();
    assert.ok(rows, "unexpected database query");
    return { rows };
  };
  return { execute, queries };
}

/** The PPA release's sample tables, in read order. */
const ppaRows = (): Rows[] => [
  [{ season: 2026, game_id: "401", team: "A", off_plays: 70, off_epa_n: 68, off_epa_sum: 9.5, def_epa_n: 61, def_epa_sum: -2.25 }],
  // A numeric that arrives as a string still counts as a value.
  [{ season: 2026, as_of_week: 15, team: "A", role: "offense", metric: "ppa_per_play", value: "0.14", n: 800 }],
  [
    { season: 2026, as_of_week: 15, team: "A", role: "offense", metric: "epa_per_play", value: 0.12, numerator: 96, denominator: 800 },
    { season: 2026, as_of_week: 15, team: "A", role: "offense", metric: "epa_per_possession", value: 1.9, numerator: 190, denominator: 100 },
  ],
  [{ season: 2026, as_of_week: 15, team: "A", role: "offense", raw_epa_per_play: 0.14, opponent_adjustment: 0.01, adjusted_epa_per_play: 0.15, epa_n: 800, adjusted_rank: 3 }],
];

const readPpa = ({ status = "active", activeId = "ppa-release", samples = ppaRows() } = {}) => readRelease(
  database([releaseRow({ status })], [releaseRow({ release_id: activeId })], ...samples).execute, "ppa-release", "preview",
);

const expectation = { ...FINAL_CLOSE_EXPECTATION, successorReleaseId: "epa-release" };
const pair = async () => ({ pre: await readPpa(), post: await readPpa({ status: "superseded", activeId: "epa-release" }) });

test("a release is resolved by its bound ID with no status filter", async () => {
  const { execute, queries } = database([releaseRow({ status: "superseded" })]);
  const release = await loadReleaseById(execute, "ppa-release'; --", "preview");
  assert.equal(release.status, "superseded");
  assert.equal(release.chartSet, "charts_v2");
  const [{ sql, params }] = queries;
  assert.match(sql, /FROM season_releases WHERE release_id = \$\d+\s*$/);
  assert.equal(sql.includes("ppa-release"), false);
  assert.ok(params.includes("ppa-release'; --"));
});

test("an unknown ID, another environment's release and missing projections are refused", async () => {
  await assert.rejects(loadReleaseById(database([]).execute, "nope", "preview"), /^Error: Unknown season release nope$/);
  await assert.rejects(
    loadReleaseById(database([releaseRow({ environment: "production" })]).execute, "ppa-release", "preview"),
    /Release ppa-release is not a preview release/,
  );
  await assert.rejects(
    loadReleaseById(database([releaseRow({ missing_projections: ["season_release_games"] })]).execute, "ppa-release", "preview"),
    /missing serving projections/,
  );
});

test("a release without a chart set is rejected before any sample query", async () => {
  const { execute, queries } = database([releaseRow({ projection_keys: ["games"] })]);
  await assert.rejects(readRelease(execute, "ppa-release", "preview"), /no readable chart set/);
  assert.equal(queries.length, 1);
});

test("a table outside the chart set's scope is refused before anything is queried", async () => {
  const { execute, queries } = database();
  const spec = (table: "teamGameStats" | "teamAdjustedEpa") => ({ table, key: ["team"], columns: [], values: [] });
  await assert.rejects(
    sampleTables(execute, "epa-release", "charts_v3", [spec("teamGameStats"), spec("teamAdjustedEpa")]),
    /team_adjusted_epa is not release-scoped under charts_v3/,
  );
  assert.equal(queries.length, 0);
});

test("a PPA release reads back as PPA evidence with every sample scoped to its ID", async () => {
  const { execute, queries } = database([releaseRow()], [releaseRow()], ...ppaRows());
  const readback = await readRelease(execute, "ppa-release", "preview");
  assert.deepEqual(validatePpaEvidence(readback, FINAL_CLOSE_EXPECTATION), []);
  assert.equal(readback.active_release_id, "ppa-release");
  assert.deepEqual(Object.keys(readback.tables), ["team_game_stats", "team_season_stats", "team_possession_stats", "team_adjusted_epa"]);
  assert.equal(readback.tables.team_game_stats.sample[0].off_plays, 70);
  assert.deepEqual(readback.tables.team_possession_stats.non_null_by_metric, {
    epa_per_play: { value: 1 }, epa_per_possession: { value: 1 },
  });
  // Metrics without rows are absent, and tables without a metric restriction carry no breakdown.
  assert.deepEqual(readback.tables.team_season_stats.non_null_by_metric, { ppa_per_play: { value: 1 } });
  assert.equal("non_null_by_metric" in readback.tables.team_game_stats, false);
  for (const [index, name] of Object.keys(readback.tables).entries()) {
    const { sql, params } = queries[index + 2];
    assert.ok(sql.includes(`"${name}" as (SELECT`), name);
    assert.ok(sql.includes(`FROM "season_release_${name}" AS "${name}" WHERE release_id = $`), name);
    assert.ok(params.includes("ppa-release"));
  }
  assert.deepEqual(await readPpa(), readback, "the same rows give the same evidence");
});

test("an EPA release reads back its EPA tables and labels, and is not PPA evidence", async () => {
  const row = releaseRow({ release_id: "epa-release", projection_keys: [...RECORDED_PROJECTION_SETS.resume_v2.keys] });
  const { execute } = database(
    [row], [row],
    [{ season: 2026, game_id: 401, team: "A", off_plays: 71 }],
    [{ season: 2026, game_id: 401, team: "A", off_retained_plays: 66, off_epa_sum: 7, def_retained_plays: 60, def_epa_sum: -1 }],
    [{ season: 2026, as_of_week: 15, team: "A", role: "offense", metric: "epa_per_play", numerator: 7, denominator: 66, raw: 0.1, adjusted: null }],
  );
  const readback = await readRelease(execute, "epa-release", "preview");
  assert.equal(readback.release.metric_source, "cfbfastr");
  assert.equal(readback.labels.per_play, "EPA/play");
  assert.deepEqual(Object.keys(readback.tables), ["team_game_stats", "team_game_epa", "team_epa_snapshots"]);
  assert.deepEqual(readback.tables.team_epa_snapshots.non_null, { raw: 1, adjusted: 0 });
  assert.ok(validatePpaEvidence(readback, FINAL_CLOSE_EXPECTATION).some((failure) => failure.startsWith("chart set")));
});

test("matching reads around the successor's activation pass", async () => {
  const { pre, post } = await pair();
  assert.deepEqual(compareReadbacks(pre, post, expectation), { passed: true, failures: [] });
});

test("empty required tables fail", async () => {
  for (const [index, name] of [[0, "team_game_stats"], [1, "team_season_stats"], [3, "team_adjusted_epa"]] as const) {
    const samples = ppaRows();
    samples[index] = [];
    assert.deepEqual(validatePpaEvidence(await readPpa({ samples }), FINAL_CLOSE_EXPECTATION), [`${name} is empty or missing`]);
  }
});

test("PPA columns that are all null fail", async () => {
  const samples = ppaRows();
  samples[0] = [{ ...samples[0][0], off_epa_n: null, off_epa_sum: null }];
  assert.deepEqual(validatePpaEvidence(await readPpa({ samples }), FINAL_CLOSE_EXPECTATION), [
    "team_game_stats.off_epa_n has no PPA values",
    "team_game_stats.off_epa_sum has no PPA values",
  ]);
});

test("possession stats without a PPA per-possession value fail", async () => {
  const [perPlay, perPossession] = ppaRows()[2];
  for (const possession of [[perPlay], [perPlay, { ...perPossession, value: null }], []]) {
    const samples = ppaRows();
    samples[2] = possession;
    assert.deepEqual(validatePpaEvidence(await readPpa({ samples }), FINAL_CLOSE_EXPECTATION), [
      "team_possession_stats.epa_per_possession has no PPA values",
    ]);
  }
});

test("evidence lacking a required metric's table or counts fails without throwing", async () => {
  const { pre } = await pair();
  const withoutCounts = structuredClone(pre);
  delete withoutCounts.tables.team_possession_stats.non_null_by_metric;
  const withoutTable = structuredClone(pre);
  delete withoutTable.tables.team_possession_stats;
  for (const evidence of [withoutCounts, withoutTable]) {
    assert.deepEqual(validatePpaEvidence(evidence, FINAL_CLOSE_EXPECTATION), [
      "team_possession_stats.epa_per_possession has no PPA values",
    ]);
  }
});

test("each broken expectation fails the comparison", async () => {
  const cases: Array<[string, (pre: Readback, post: Readback) => void, RegExp]> = [
    ["same wrong labels in both", (pre, post) => { pre.labels.name = post.labels.name = "EPA"; }, /^pre: labels/],
    ["labels differ", (_, post) => { post.labels.per_play = "EPA/play"; }, /^labels changed$/],
    ["successor not active", (_, post) => { post.active_release_id = "other"; }, /expected successor epa-release/],
    ["rolled back", (_, post) => { post.release.status = "rolled_back"; }, /status is rolled_back/],
    ["still active", (_, post) => { post.release.status = "active"; }, /post: status is active/],
    ["not active before", (pre) => { pre.release.status = "superseded"; }, /pre: status is superseded/],
    ["another release active before", (pre) => { pre.active_release_id = "other"; }, /pre: active release is other/],
    ["resolved another ID", (_, post) => { post.release.release_id = "other"; }, /post: resolved release ID/],
    ["requested another ID", (_, post) => { post.requested_release_id = post.release.release_id = "other"; }, /requested different releases/],
    ["wrong environment", (pre) => { pre.release.environment = "production"; }, /pre: environment/],
    ["wrong season", (pre) => { pre.release.season = 2025; }, /pre: season/],
    ["wrong week", (_, post) => { post.release.active_week = 14; }, /post: active week/],
    ["table gone", (_, post) => { delete post.tables.team_possession_stats; }, /team_possession_stats count changed/],
    ["count", (_, post) => { post.tables.team_game_stats.count = 2; }, /team_game_stats count changed/],
    ["hash", (_, post) => { post.tables.team_season_stats.sha256 = "0"; }, /team_season_stats sha256 changed/],
    ["sample", (_, post) => { post.tables.team_adjusted_epa.sample[0].epa_n = 1; }, /team_adjusted_epa sample changed/],
    ["value count", (_, post) => { post.tables.team_game_stats.non_null.off_epa_n = 2; }, /^team_game_stats non_null changed$/],
    [
      "per-metric count",
      (_, post) => { post.tables.team_possession_stats.non_null_by_metric!.epa_per_possession.value = 2; },
      /^team_possession_stats non_null_by_metric changed$/,
    ],
  ];
  const reads = await pair();
  for (const [name, breakIt, failure] of cases) {
    const { pre, post } = structuredClone(reads);
    breakIt(pre, post);
    const result = compareReadbacks(pre, post, expectation);
    assert.equal(result.passed, false, name);
    assert.ok(result.failures.some((message) => failure.test(message)), `${name}: ${result.failures}`);
  }
});

test("input that is not an evidence file throws", async () => {
  const { pre } = await pair();
  for (const bad of [null, [], {}, { ...pre, format: "v0" }, { ...pre, tables: { team_game_stats: null } }]) {
    assert.throws(() => compareReadbacks(pre, bad, expectation), /Not a retained_release_readback_v1 evidence file/);
  }
});
