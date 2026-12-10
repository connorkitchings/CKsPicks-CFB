import type { AdjustedRow, PossessionRow, Side, TeamGameRow, TeamSeasonStatRow } from "./charts.ts";

/**
 * Pure adapters from the `charts_v3` EPA relations (`team_game_epa`, `team_epa_snapshots`)
 * into the row shapes the charts, team page and matchup table already consume, so a
 * cfbfastR release reuses every transform and only the source of the numbers changes.
 * Nothing here reads a database.
 */

/** `team_epa_snapshots` metric ids, which double as the unit-table keys of a cfbfastR release. */
export const EPA_SNAPSHOT_METRICS = ["epa_per_play", "epa_per_possession", "epa_pass", "epa_rush", "early_down_epa"] as const;
export type EpaSnapshotMetric = (typeof EPA_SNAPSHOT_METRICS)[number];

export type EpaSnapshotRow = {
  asOfWeek: number;
  team: string;
  role: Side;
  metric: string;
  /** Plays (or complete possessions) behind the value. */
  denominator: number;
  raw: number | null;
  venueCorrection: number | null;
  opponentAdjustment: number | null;
  adjusted: number | null;
  adjustedRank: number | null;
  cohortSize: number | null;
  games: number;
  /** Possessions left out because an eligible play in them has no value. */
  incompletePossessions: number;
};

/** One team's rank on a raw snapshot value; ties share the minimum rank, as the publisher ranks. */
export type RankedSnapshot = EpaSnapshotRow & { rank: number | null; rankCohort: number | null; tied: boolean };

/**
 * Ranks the raw value within each (window, role, metric) cohort: offense higher is better,
 * defense (the value allowed) lower is better. The snapshot table stores a rank only for the
 * adjusted values, so the raw rank is derived here from the whole cohort.
 */
export function rankRawSnapshots(rows: readonly EpaSnapshotRow[]): RankedSnapshot[] {
  const cohorts = new Map<string, EpaSnapshotRow[]>();
  for (const row of rows) {
    if (row.raw === null || !Number.isFinite(row.raw)) continue;
    const key = `${row.asOfWeek}|${row.role}|${row.metric}`;
    cohorts.set(key, [...(cohorts.get(key) ?? []), row]);
  }
  const ranked = new Map<EpaSnapshotRow, { rank: number; cohort: number; tied: boolean }>();
  for (const cohort of cohorts.values()) {
    const sign = cohort[0].role === "offense" ? -1 : 1;
    const values = cohort.map((row) => row.raw!);
    for (const row of cohort) {
      const better = values.filter((value) => sign * value < sign * row.raw!).length;
      const same = values.filter((value) => value === row.raw).length;
      ranked.set(row, { rank: better + 1, cohort: cohort.length, tied: same > 1 });
    }
  }
  return rows.map((row) => {
    const entry = ranked.get(row);
    return { ...row, rank: entry?.rank ?? null, rankCohort: entry?.cohort ?? null, tied: entry?.tied ?? false };
  });
}

/** Raw snapshots as `team_season_stats`-shaped rows (value = raw, n = plays or possessions). */
export function snapshotStatRows(rows: readonly EpaSnapshotRow[], season: number): TeamSeasonStatRow[] {
  return rankRawSnapshots(rows)
    .filter((row) => (EPA_SNAPSHOT_METRICS as readonly string[]).includes(row.metric))
    .map((row) => ({
      season, asOfWeek: row.asOfWeek, team: row.team, role: row.role, metric: row.metric,
      value: row.raw, n: row.denominator, games: row.games, rank: row.rank, cohortSize: row.rankCohort,
    }));
}

/** Adjusted EPA/play rows (the Adjusted tab); a window before the first adjustment has none. */
export function snapshotAdjustedRows(rows: readonly EpaSnapshotRow[]): AdjustedRow[] {
  return rows.flatMap((row) => {
    if (row.metric !== "epa_per_play" || row.raw === null || row.adjusted === null || row.venueCorrection === null
      || row.opponentAdjustment === null || row.adjustedRank === null || row.cohortSize === null) return [];
    return [{
      asOfWeek: row.asOfWeek, team: row.team, role: row.role,
      rawEpaPerPlay: row.raw, venueCorrection: row.venueCorrection, opponentAdjustment: row.opponentAdjustment,
      adjustedEpaPerPlay: row.adjusted, epaN: row.denominator, games: row.games,
      adjustedRank: row.adjustedRank, cohortSize: row.cohortSize,
    }];
  });
}

/** Raw and adjusted EPA per possession in the possession chart's row shape. */
export function snapshotPossessionRows(rows: readonly EpaSnapshotRow[]): PossessionRow[] {
  return rows.filter((row) => row.metric === "epa_per_possession").map((row) => ({
    asOfWeek: row.asOfWeek, team: row.team, role: row.role, measurementId: "epa_per_possession" as const,
    rawValue: row.raw, adjustedValue: row.adjusted, opponentAdjustment: row.opponentAdjustment,
    adjustedRank: row.adjustedRank, cohortSize: row.cohortSize, primaryExposure: row.denominator, games: row.games,
    incompletePossessions: row.incompletePossessions,
  }));
}

export type TeamGameEpaRow = {
  gameId: number;
  team: string;
  offRetainedPlays: number;
  offEpaSum: number;
  defRetainedPlays: number;
  defEpaSum: number;
};

/** The per-game EPA fields a `charts_v3` release takes from `team_game_epa` instead of `team_game_stats`. */
export type TeamGameStatsWithoutEpa = Omit<TeamGameRow, "offEpaN" | "offEpaSum" | "defEpaN" | "defEpaSum">;

/**
 * Join `team_game_epa` onto team-game rows by `(gameId, team)`: `epa_sum` over `retained_plays`
 * replaces the PPA `epa_sum` over `epa_n`. Both projections share one key set, so a missing or
 * extra key is a data error, as for yardage.
 */
export function withGameEpa(rows: readonly TeamGameStatsWithoutEpa[], epa: readonly TeamGameEpaRow[]): TeamGameRow[] {
  const key = (gameId: number, team: string) => `${gameId}:${team}`;
  const byKey = new Map(epa.map((entry) => [key(entry.gameId, entry.team), entry]));
  if (byKey.size !== epa.length || byKey.size !== rows.length) throw new Error("team_game_epa keys differ from team_game_stats");
  return rows.map((row) => {
    const entry = byKey.get(key(row.gameId, row.team));
    if (!entry) throw new Error("team_game_epa keys differ from team_game_stats");
    return {
      ...row,
      offEpaN: entry.offRetainedPlays, offEpaSum: entry.offEpaSum,
      defEpaN: entry.defRetainedPlays, defEpaSum: entry.defEpaSum,
    };
  });
}
