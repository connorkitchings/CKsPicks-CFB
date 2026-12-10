import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test, { type TestContext } from "node:test";
import { sql } from "drizzle-orm";
import { RECORDED_PROJECTION_SETS } from "../src/lib/season-release-query.ts";
import { main, neonExecutor } from "./release-readback.ts";

const releaseRow = (release_id: string, status: string) => ({
  release_id, environment: "preview", season: 2026, active_week: 15, activated_at: "2026-12-07T00:00:00Z", status,
  missing_projections: [], projection_keys: [...RECORDED_PROJECTION_SETS.resume_v1.keys], charts_v2_relations: true,
});

/** The PPA release's queries in order: by ID, active release, then its four sample tables. */
function database(status: string, activeId: string, { offPlays = 70, possessionMetrics = ["epa_per_play", "epa_per_possession"] } = {}) {
  const window = { season: 2026, as_of_week: 15, team: "A", role: "offense" };
  const responses = [
    [releaseRow("ppa-release", status)],
    [releaseRow(activeId, "active")],
    [{ season: 2026, game_id: 401, team: "A", off_plays: offPlays, off_epa_n: 68, off_epa_sum: 9.5, def_epa_n: 61, def_epa_sum: -2 }],
    [{ ...window, metric: "ppa_per_play", value: 0.14, n: 800 }],
    possessionMetrics.map((metric) => ({ ...window, metric, value: 0.12, numerator: 96, denominator: 800 })),
    [{ ...window, raw_epa_per_play: 0.14, adjusted_epa_per_play: 0.15 }],
  ];
  return { execute: async () => ({ rows: responses.shift() }), now: () => new Date("2026-12-10T12:00:00Z") };
}

function workspace(t: TestContext) {
  const directory = mkdtempSync(join(tmpdir(), "release-readback-"));
  t.after(() => rmSync(directory, { recursive: true, force: true }));
  const output: string[] = [];
  const errors: string[] = [];
  t.mock.method(console, "log", (line: string) => output.push(line));
  t.mock.method(console, "error", (line: string) => errors.push(line));
  return { path: (name: string) => join(directory, name), output, errors };
}

const read = (out: string) => ["read", "--release-id", "ppa-release", "--environment", "preview", "--out", out];
const compare = (pre: string, post: string) => ["compare", pre, post, "--successor", "epa-release"];

test("read writes evidence; compare passes a matching pair and fails a changed value", async (t) => {
  const { path, output } = workspace(t);
  const pre = path("nested/pre.json");
  assert.equal(await main(read(pre), database("active", "ppa-release")), 0);
  const evidence = JSON.parse(readFileSync(pre, "utf8"));
  assert.equal(evidence.format, "retained_release_readback_v1");
  assert.equal(evidence.read_at, "2026-12-10T12:00:00.000Z");
  assert.equal(evidence.release.release_id, "ppa-release");

  assert.equal(await main(read(path("post.json")), database("superseded", "epa-release")), 0);
  assert.equal(await main(compare(pre, path("post.json")), database("", "")), 0);
  assert.deepEqual(JSON.parse(output.at(-1)!), { passed: true, failures: [] });

  assert.equal(await main(read(path("changed.json")), database("superseded", "epa-release", { offPlays: 71 })), 0);
  assert.equal(await main(compare(pre, path("changed.json")), database("", "")), 1);
  assert.deepEqual(JSON.parse(output.at(-1)!).failures, ["team_game_stats sha256 changed", "team_game_stats sample changed"]);
});

test("compare fails saved evidence that has no PPA per-possession rows", async (t) => {
  const { path, output } = workspace(t);
  const possessionMetrics = ["epa_per_play"];
  assert.equal(await main(read(path("pre.json")), database("active", "ppa-release", { possessionMetrics })), 0);
  assert.equal(await main(read(path("post.json")), database("superseded", "epa-release", { possessionMetrics })), 0);
  assert.equal(JSON.parse(readFileSync(path("pre.json"), "utf8")).labels.per_possession, "PPA/poss");

  assert.equal(await main(compare(path("pre.json"), path("post.json")), database("", "")), 1);
  assert.deepEqual(JSON.parse(output.at(-1)!).failures, [
    "pre: team_possession_stats.epa_per_possession has no PPA values",
    "post: team_possession_stats.epa_per_possession has no PPA values",
  ]);
});

test("read never overwrites an existing file", async (t) => {
  const { path } = workspace(t);
  writeFileSync(path("pre.json"), "baseline");
  assert.equal(await main(read(path("pre.json")), database("active", "ppa-release")), 2);
  assert.equal(readFileSync(path("pre.json"), "utf8"), "baseline");
});

test("unreadable input and bad usage exit 2", async (t) => {
  const { path } = workspace(t);
  writeFileSync(path("broken.json"), "{");
  writeFileSync(path("other.json"), JSON.stringify({ format: "something_else" }));
  for (const argv of [
    compare(path("broken.json"), path("broken.json")),
    compare(path("other.json"), path("other.json")),
    compare(path("absent.json"), path("absent.json")),
    [],
    ["compare", path("other.json")],
    ["read", "--release-id", "ppa-release"],
    ["read", "--release-id", "ppa-release", "--environment", "local", "--out", path("x.json")],
    ["read", "--unknown"],
  ]) {
    assert.equal(await main(argv, database("active", "ppa-release")), 2, argv.join(" "));
  }
});

test("a database error exits 2 without printing the connection string", async (t) => {
  const { path, errors } = workspace(t);
  const execute = async () => { throw new Error("cannot reach postgresql://reader:hunter2@host/db today"); };
  assert.equal(await main(read(path("pre.json")), { execute, now: () => new Date() }), 2);
  assert.deepEqual(errors, ["cannot reach <redacted> today"]);
});

test("a database query runs in a read-only transaction with bound parameters", async (t) => {
  let request: { headers: Record<string, string>; body: string } | undefined;
  t.mock.method(globalThis, "fetch", async (_url: unknown, init: unknown) => {
    request = init as typeof request;
    return Response.json({ results: [{ fields: [], rows: [], command: "SELECT", rowCount: 0 }] });
  });
  await neonExecutor("postgresql://reader:secret@host.example/db")(sql`SELECT ${"ppa-release"}`);
  assert.equal(request!.headers["Neon-Batch-Read-Only"], "true");
  assert.deepEqual(JSON.parse(request!.body).queries, [{ query: "SELECT $1", params: ["ppa-release"] }]);
});

test("a missing DATABASE_URL is reported on the first query", async () => {
  await assert.rejects(neonExecutor(undefined)(sql`SELECT 1`), /DATABASE_URL is not set/);
});
