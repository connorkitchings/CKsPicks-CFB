/**
 * Reads one season release by ID into an evidence file, and compares the reads taken
 * before and after its successor's activation. Run from `web/`:
 *
 *   node --experimental-strip-types scripts/release-readback.ts read --release-id <id> --environment preview --out <file>
 *   node --experimental-strip-types scripts/release-readback.ts compare <pre> <post> --successor <id>
 *
 * `read` needs DATABASE_URL. Exit codes: 0 pass, 1 comparison failed, 2 anything else.
 */
import { mkdirSync, readFileSync, realpathSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import { pathToFileURL } from "node:url";
import { parseArgs } from "node:util";
import { neon } from "@neondatabase/serverless";
import type { SQL } from "drizzle-orm";
import { PgDialect } from "drizzle-orm/pg-core";
import { compareReadbacks, FINAL_CLOSE_EXPECTATION, readRelease } from "../src/lib/release-readback.ts";

const USAGE = `Usage:
  release-readback.ts read --release-id <id> --environment <preview|production> --out <file>
  release-readback.ts compare <pre> <post> --successor <id>`;

type Dependencies = { execute: (query: SQL) => Promise<unknown>; now: () => Date };

/**
 * Runs each query in its own READ ONLY transaction: the driver applies `readOnly` only to
 * `transaction()`, not to single queries. The client is created on the first query.
 */
export function neonExecutor(connectionString: string | undefined): Dependencies["execute"] {
  const dialect = new PgDialect();
  let client: ReturnType<typeof neon> | undefined;
  return async (query) => {
    if (!connectionString) throw new Error("DATABASE_URL is not set");
    client ??= neon(connectionString);
    const { sql, params } = dialect.sqlToQuery(query);
    const [rows] = await client.transaction([client.query(sql, params)], { readOnly: true });
    return rows;
  };
}

/** Driver errors can echo the connection string. */
function sanitize(message: string): string {
  const url = process.env.DATABASE_URL;
  return (url ? message.replaceAll(url, "<redacted>") : message).replace(/postgres(ql)?:\/\/[^\s'"]+/gi, "<redacted>");
}

async function run(argv: string[], { execute, now }: Dependencies): Promise<number> {
  const { positionals, values } = parseArgs({
    args: argv,
    allowPositionals: true,
    options: {
      "release-id": { type: "string" },
      environment: { type: "string" },
      out: { type: "string" },
      successor: { type: "string" },
    },
  });
  const [command, ...files] = positionals;
  const { "release-id": releaseId, environment, out, successor } = values;

  if (command === "read" && files.length === 0 && releaseId && out
    && (environment === "preview" || environment === "production")) {
    const readback = await readRelease(execute, releaseId, environment);
    mkdirSync(dirname(out), { recursive: true });
    // `wx` fails if the file exists, so a saved baseline is never overwritten.
    writeFileSync(out, `${JSON.stringify({ read_at: now().toISOString(), ...readback }, null, 2)}\n`, { flag: "wx" });
    console.log(`Wrote ${out}`);
    return 0;
  }
  if (command === "compare" && files.length === 2 && successor) {
    const [pre, post] = files.map((file): unknown => JSON.parse(readFileSync(file, "utf8")));
    const result = compareReadbacks(pre, post, { ...FINAL_CLOSE_EXPECTATION, successorReleaseId: successor });
    console.log(JSON.stringify(result, null, 2));
    return result.passed ? 0 : 1;
  }
  console.error(USAGE);
  return 2;
}

export async function main(argv: string[], dependencies: Dependencies): Promise<number> {
  try {
    return await run(argv, dependencies);
  } catch (error) {
    console.error(sanitize(error instanceof Error ? error.message : String(error)));
    return 2;
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(realpathSync(process.argv[1])).href) {
  process.exitCode = await main(process.argv.slice(2), {
    execute: neonExecutor(process.env.DATABASE_URL),
    now: () => new Date(),
  });
}
