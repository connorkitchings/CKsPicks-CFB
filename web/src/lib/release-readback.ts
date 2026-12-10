/**
 * By-ID readback of a season release: the data and labels the reader would serve for it,
 * resolved and scoped the way the reader does it, whether or not the release is active.
 * Every read goes through the caller's `execute`, one query at a time.
 */
import { createHash } from "node:crypto";
import { isDeepStrictEqual } from "node:util";
import { asc, getTableColumns, getTableName, inArray, type SQL } from "drizzle-orm";
import { drizzle } from "drizzle-orm/neon-http";
import { adjustedExportSlug, possessionMetricText, SOURCE_TEXT } from "./chart-config.ts";
import type { MetricSource } from "./charts.ts";
import { rowsOf } from "./db-result.ts";
import * as schema from "./schema.ts";
import { loadReleaseById, loadReleaseContext, metricSource, type ReleaseEnvironment } from "./season-release-context.ts";
import { CHART_TABLE_SETS, CORE_RELEASE_TABLES, seasonReleaseDb, type ChartSet } from "./season-release-query.ts";
import { unitMetrics } from "./team-stats.ts";

export const READBACK_FORMAT = "retained_release_readback_v1";
const SAMPLE_ROWS = 5;

type Execute = (query: SQL) => Promise<unknown>;
type Row = Record<string, unknown>;

export type ReadbackLabels = {
  name: string;
  per_play: string;
  per_possession: string;
  possession_slug: string;
  adjusted_export_slug: string | null;
  unit_metrics: string[];
};

export type ReadbackTable = {
  key: string[];
  columns: string[];
  count: number;
  /** SHA-256 of every selected row as canonical JSON, ordered by key. */
  sha256: string;
  /** Number of rows holding a value, per PPA or EPA column. */
  non_null: Record<string, number>;
  /** The same counts per `metric` id, on metric-restricted tables. A metric with no rows is absent. */
  non_null_by_metric?: Record<string, Record<string, number>>;
  sample: Row[];
};

export type Readback = {
  format: typeof READBACK_FORMAT;
  requested_release_id: string;
  /** The active release of the same environment and season at read time. */
  active_release_id: string | null;
  release: {
    release_id: string;
    status: string;
    environment: ReleaseEnvironment;
    season: number;
    active_week: number;
    chart_set: ChartSet;
    metric_source: MetricSource;
  };
  labels: ReadbackLabels;
  tables: Record<string, ReadbackTable>;
};

export type PpaExpectation = {
  environment: ReleaseEnvironment;
  season: number;
  activeWeek: number;
  /** Tables that must be nonempty and hold PPA values. */
  requiredTables: string[];
  /** Metric ids, by table, whose every value column must hold PPA values. */
  requiredMetrics: Record<string, string[]>;
};
export type CompareExpectation = PpaExpectation & { successorReleaseId: string };

/** The retained final-close PPA release of 2026. */
export const FINAL_CLOSE_EXPECTATION: PpaExpectation = {
  environment: "preview",
  season: 2026,
  activeWeek: 15,
  requiredTables: ["team_game_stats", "team_season_stats", "team_adjusted_epa"],
  requiredMetrics: { team_possession_stats: ["epa_per_possession"] },
};

/** Written out, not derived from the reader, so the same wrong labels in both files still fail. */
const PPA_LABELS: ReadbackLabels = {
  name: "PPA",
  per_play: "PPA/play",
  per_possession: "PPA/poss",
  possession_slug: "ppa-per-possession",
  adjusted_export_slug: null,
  unit_metrics: [
    "Points/possession", "PPA/possession", "PPA/play", "Yards/play", "Adj. yards/play",
    "Success rate", "Explosive plays (20+)", "3rd/4th down conv.", "Early-down PPA",
    "Pass PPA/play", "Rush PPA/play", "Scoring opps/drive", "Pts/scoring opp", "Avg start",
  ],
};

type ReleaseTableKey = (typeof CORE_RELEASE_TABLES)[number] | (typeof CHART_TABLE_SETS)[ChartSet][number];
export type SampleSpec = {
  table: ReleaseTableKey;
  key: string[];
  /** Selected columns besides the key. */
  columns: string[];
  /** The columns among them that carry PPA or EPA values. */
  values: string[];
  /** Restricts the rows to these `metric` ids. */
  metrics?: string[];
};

const GAME_KEY = ["season", "game_id", "team"];
const WINDOW_KEY = ["season", "as_of_week", "team", "role"];
const PPA_GAME_COLUMNS = ["off_epa_n", "off_epa_sum", "def_epa_n", "def_epa_sum"];

const PPA_SAMPLES: SampleSpec[] = [
  { table: "teamGameStats", key: GAME_KEY, columns: ["off_plays", ...PPA_GAME_COLUMNS], values: PPA_GAME_COLUMNS },
  {
    table: "teamSeasonStats", key: [...WINDOW_KEY, "metric"], columns: ["value", "n"], values: ["value"],
    metrics: ["ppa_per_play", "epa_pass", "epa_rush", "early_down_epa"],
  },
  {
    table: "teamPossessionStats", key: [...WINDOW_KEY, "metric"], columns: ["value", "numerator", "denominator"],
    values: ["value"], metrics: ["epa_per_play", "epa_per_possession"],
  },
  {
    table: "teamAdjustedEpa", key: WINDOW_KEY,
    columns: ["raw_epa_per_play", "opponent_adjustment", "adjusted_epa_per_play", "epa_n", "adjusted_rank"],
    values: ["raw_epa_per_play", "adjusted_epa_per_play"],
  },
];

const EPA_SAMPLES: SampleSpec[] = [
  { table: "teamGameStats", key: GAME_KEY, columns: ["off_plays"], values: [] },
  {
    table: "teamGameEpa", key: GAME_KEY,
    columns: ["off_retained_plays", "off_epa_sum", "def_retained_plays", "def_epa_sum"],
    values: ["off_epa_sum", "def_epa_sum"],
  },
  {
    table: "teamEpaSnapshots", key: [...WINDOW_KEY, "metric"], columns: ["numerator", "denominator", "raw", "adjusted"],
    values: ["raw", "adjusted"],
  },
];

const SAMPLES: Partial<Record<ChartSet, SampleSpec[]>> = { charts_v2: PPA_SAMPLES, charts_v3: EPA_SAMPLES };

const tableName = (key: ReleaseTableKey) => getTableName(schema[key]);

/** Only builds SQL; it never connects. */
const builder = drizzle.mock({ schema });

async function sampleTable(execute: Execute, releaseId: string, chartSet: ChartSet, spec: SampleSpec): Promise<ReadbackTable> {
  const table = schema[spec.table];
  const byName = new Map(Object.values(getTableColumns(table)).map((column) => [column.name, column]));
  const column = (name: string) => {
    const found = byName.get(name);
    if (!found) throw new Error(`No column ${name} on ${tableName(spec.table)}`);
    return found;
  };
  const columns = [...spec.key, ...spec.columns];
  const query = seasonReleaseDb(builder, releaseId, { chartSet })
    .select(Object.fromEntries(columns.map((name) => [name, column(name)])))
    .from(table)
    .where(spec.metrics ? inArray(column("metric"), spec.metrics) : undefined)
    .orderBy(...spec.key.map((name) => asc(column(name))));
  const rows = rowsOf(await execute(query.getSQL()))
    .map((row) => Object.fromEntries(columns.map((name) => [name, row[name] ?? null])));
  // Drivers return numbers as numbers or strings; either counts as a value.
  const countValues = (counted: Row[]) => Object.fromEntries(spec.values.map((name) =>
    [name, counted.filter((row) => row[name] !== null && Number.isFinite(Number(row[name]))).length]));
  const byMetric = spec.metrics?.flatMap((metric) => {
    const own = rows.filter((row) => row.metric === metric);
    return own.length ? [[metric, countValues(own)] as const] : [];
  });
  return {
    key: spec.key,
    columns,
    count: rows.length,
    sha256: createHash("sha256").update(JSON.stringify(rows)).digest("hex"),
    non_null: countValues(rows),
    ...(byMetric && { non_null_by_metric: Object.fromEntries(byMetric) }),
    sample: rows.slice(0, SAMPLE_ROWS),
  };
}

/**
 * Reads each spec's rows within the release. A table the chart set does not scope would
 * resolve to the live table, so any such spec is refused before the first query.
 */
export async function sampleTables(
  execute: Execute, releaseId: string, chartSet: ChartSet, specs: SampleSpec[],
): Promise<Record<string, ReadbackTable>> {
  const scoped: readonly ReleaseTableKey[] = [...CORE_RELEASE_TABLES, ...CHART_TABLE_SETS[chartSet]];
  for (const { table } of specs) {
    if (!scoped.includes(table)) throw new Error(`${tableName(table)} is not release-scoped under ${chartSet}`);
  }
  const tables: Record<string, ReadbackTable> = {};
  for (const spec of specs) tables[tableName(spec.table)] = await sampleTable(execute, releaseId, chartSet, spec);
  return tables;
}

function labelsOf(source: MetricSource): ReadbackLabels {
  const { name, perPlay, perPoss } = SOURCE_TEXT[source];
  return {
    name,
    per_play: perPlay,
    per_possession: perPoss,
    possession_slug: possessionMetricText("epa_per_possession", source).slug,
    adjusted_export_slug: adjustedExportSlug(source) ?? null,
    unit_metrics: unitMetrics(source).map((metric) => metric.label),
  };
}

export async function readRelease(execute: Execute, releaseId: string, environment: ReleaseEnvironment): Promise<Readback> {
  const release = await loadReleaseById(execute, releaseId, environment);
  const { chartSet } = release;
  const specs = chartSet && SAMPLES[chartSet];
  if (!chartSet || !specs) throw new Error(`Release ${releaseId} has no readable chart set (${chartSet})`);
  const active = await loadReleaseContext(execute, release.season, environment);
  const source = metricSource(chartSet);
  return {
    format: READBACK_FORMAT,
    requested_release_id: releaseId,
    active_release_id: active?.releaseId ?? null,
    release: {
      release_id: release.releaseId,
      status: release.status,
      environment: release.environment,
      season: release.season,
      active_week: release.activeWeek,
      chart_set: chartSet,
      metric_source: source,
    },
    labels: labelsOf(source),
    tables: await sampleTables(execute, release.releaseId, chartSet, specs),
  };
}

const isObject = (value: unknown): value is Row => typeof value === "object" && value !== null && !Array.isArray(value);

/** Throws unless `value` has the shape of an evidence file. */
function assertReadback(value: unknown): asserts value is Readback {
  if (
    !isObject(value) || value.format !== READBACK_FORMAT || typeof value.requested_release_id !== "string"
    || !isObject(value.release) || !isObject(value.labels)
    || !isObject(value.tables) || !Object.values(value.tables).every(isObject)
  ) {
    throw new Error(`Not a ${READBACK_FORMAT} evidence file`);
  }
}

/** Why one evidence file is not PPA evidence for the expected release; empty when it is. */
export function validatePpaEvidence(evidence: Readback, expect: PpaExpectation): string[] {
  const failures: string[] = [];
  const check = (what: string, actual: unknown, expected: unknown) => {
    if (!isDeepStrictEqual(actual, expected)) {
      failures.push(`${what} is ${JSON.stringify(actual)}, expected ${JSON.stringify(expected)}`);
    }
  };
  const { release } = evidence;
  check("resolved release ID", release.release_id, evidence.requested_release_id);
  check("environment", release.environment, expect.environment);
  check("season", release.season, expect.season);
  check("active week", release.active_week, expect.activeWeek);
  check("chart set", release.chart_set, "charts_v2");
  check("metric source", release.metric_source, "ppa");
  check("labels", evidence.labels, PPA_LABELS);
  for (const name of expect.requiredTables) {
    const spec = PPA_SAMPLES.find((candidate) => tableName(candidate.table) === name);
    const table = evidence.tables[name];
    if (!spec) failures.push(`${name} is not a PPA table`);
    else if (!table || !(table.count > 0)) failures.push(`${name} is empty or missing`);
    else {
      for (const column of spec.values) {
        if (!(table.non_null?.[column] > 0)) failures.push(`${name}.${column} has no PPA values`);
      }
    }
  }
  for (const [name, metrics] of Object.entries(expect.requiredMetrics)) {
    const spec = PPA_SAMPLES.find((candidate) => tableName(candidate.table) === name);
    for (const metric of metrics) {
      const counts = evidence.tables[name]?.non_null_by_metric?.[metric];
      if (!spec?.values.every((column) => (counts?.[column] ?? 0) > 0)) {
        failures.push(`${name}.${metric} has no PPA values`);
      }
    }
  }
  return failures;
}

/**
 * Checks the reads taken before and after the successor's activation: both are PPA evidence,
 * the release went from active to superseded, and nothing sampled from it changed.
 * Throws when either argument is not an evidence file.
 */
export function compareReadbacks(pre: unknown, post: unknown, expect: CompareExpectation): { passed: boolean; failures: string[] } {
  assertReadback(pre);
  assertReadback(post);
  const failures = [
    ...validatePpaEvidence(pre, expect).map((failure) => `pre: ${failure}`),
    ...validatePpaEvidence(post, expect).map((failure) => `post: ${failure}`),
  ];
  const requireThat = (condition: boolean, failure: string) => {
    if (!condition) failures.push(failure);
  };
  const retained = pre.requested_release_id;
  requireThat(post.requested_release_id === retained, "pre and post requested different releases");
  requireThat(post.release.release_id === pre.release.release_id, "pre and post resolved different releases");
  requireThat(pre.release.status === "active", `pre: status is ${pre.release.status}, expected active`);
  requireThat(pre.active_release_id === retained, `pre: active release is ${pre.active_release_id}, expected ${retained}`);
  requireThat(post.release.status === "superseded", `post: status is ${post.release.status}, expected superseded`);
  requireThat(
    post.active_release_id === expect.successorReleaseId,
    `post: active release is ${post.active_release_id}, expected successor ${expect.successorReleaseId}`,
  );
  requireThat(isDeepStrictEqual(pre.labels, post.labels), "labels changed");
  for (const name of new Set([...Object.keys(pre.tables), ...Object.keys(post.tables)])) {
    for (const field of ["count", "sha256", "non_null", "non_null_by_metric", "sample"] as const) {
      requireThat(isDeepStrictEqual(pre.tables[name]?.[field], post.tables[name]?.[field]), `${name} ${field} changed`);
    }
  }
  return { passed: failures.length === 0, failures };
}
