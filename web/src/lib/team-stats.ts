/** Pure helpers for the pre-game team stats shown on matchup pages (contract 10). */

import type { MetricSource } from "./charts.ts";

export type StatRole = "offense" | "defense";

export interface TeamStatRow {
  team: string;
  role: StatRole;
  metric: string;
  value: number | null;
  n: number;
  games: number;
  rank: number | null;
  cohortSize: number | null;
  /** Another team in the same cohort shares this rank (the publisher ranks ties by minimum rank). */
  tied: boolean;
  /** cfbfastR EPA per possession only: possessions left out of `n` because an eligible play has no value. */
  incomplete?: number;
}

/** Which side of a row holds the statistical edge, and how big it is. */
export interface RowEdge {
  side: "offense" | "defense" | "even";
  /** null when the sides are even. */
  strength: "slight" | "strong" | null;
}

export interface UnitMatchupRow {
  key: string;
  name: string;
  /** What `offenseN` / `defenseN` count; `metricExposureLabel(key)` when absent. */
  exposure?: string;
  offenseValue: string;
  offenseRank: number | null;
  /** Teams ranked on this metric/role (early weeks rank fewer than 138). */
  offenseCohort: number | null;
  offenseTied: boolean;
  offenseN?: number | null;
  offenseGames?: number | null;
  offenseIncomplete?: number;
  defenseValue: string;
  defenseRank: number | null;
  defenseCohort: number | null;
  defenseTied: boolean;
  defenseN?: number | null;
  defenseGames?: number | null;
  defenseIncomplete?: number;
  /** Offense rank against the opposing defense's rank; null when either is unranked. */
  edge: RowEdge | null;
  section: MetricSection;
}

type Format = "epa" | "pct" | "pts" | "yds" | "field";

/** Matchup table sections, in display order. */
export type MetricSection = "possession" | "situational" | "drive";

export const SECTION_LABELS: Record<MetricSection, string> = {
  possession: "Core possession efficiency",
  situational: "Situational / down and distance",
  drive: "Drive context",
};

/**
 * Display order, grouped into sections so the table stays readable on a phone.
 * Defense values describe what that defense allowed. Points/possession and
 * PPA/possession are the raw (not opponent-adjusted) measures behind the V5
 * ratings, from `team_possession_stats`; everything else, including PPA/play,
 * comes from `team_season_stats`. PPA/play is deliberately not the V5
 * `epa_per_play` companion: that one counts returned punts as plays (a Silver
 * `st` flag gap, fixed for future builds) and so reads slightly low. Team stats
 * excludes kicking plays, so it is the number shown here.
 *
 * Yards/play (`ypp`) is raw. Adjusted yards/play (`adj_ypp`) is opponent- and
 * venue-adjusted for display only; it is not a rating input.
 */
type UnitMetric = {
  key: string;
  label: string;
  format: Format;
  section: MetricSection;
  /** Omitted from the table when the loaded rows hold no value for it (not yet in the active release). */
  optional?: true;
};

const PPA_UNIT_METRICS: UnitMetric[] = [
  { key: "ppp", label: "Points/possession", format: "pts", section: "possession" },
  { key: "epa_per_possession", label: "PPA/possession", format: "epa", section: "possession" },
  { key: "ppa_per_play", label: "PPA/play", format: "epa", section: "possession" },
  { key: "ypp", label: "Yards/play", format: "yds", section: "possession", optional: true },
  { key: "adj_ypp", label: "Adj. yards/play", format: "yds", section: "possession", optional: true },
  { key: "success_rate", label: "Success rate", format: "pct", section: "situational" },
  { key: "explosive_rate", label: "Explosive plays (20+)", format: "pct", section: "situational" },
  { key: "conv_rate_3rd_4th", label: "3rd/4th down conv.", format: "pct", section: "situational" },
  { key: "early_down_epa", label: "Early-down PPA", format: "epa", section: "situational" },
  { key: "epa_pass", label: "Pass PPA/play", format: "epa", section: "situational" },
  { key: "epa_rush", label: "Rush PPA/play", format: "epa", section: "situational" },
  { key: "scoring_opp_rate", label: "Scoring opps/drive", format: "pct", section: "drive" },
  { key: "pts_per_scoring_opp", label: "Pts/scoring opp", format: "pts", section: "drive" },
  { key: "avg_start_field_pos", label: "Avg start", format: "field", section: "drive" },
];

/** cfbfastR EPA keys and labels replacing the PPA ones; all come from `team_epa_snapshots` (raw). */
const EPA_OVERRIDES: Record<string, Pick<UnitMetric, "key" | "label">> = {
  epa_per_possession: { key: "epa_per_possession", label: "EPA/possession" },
  ppa_per_play: { key: "epa_per_play", label: "EPA/play" },
  early_down_epa: { key: "early_down_epa", label: "Early-down EPA" },
  epa_pass: { key: "epa_pass", label: "Pass EPA/play" },
  epa_rush: { key: "epa_rush", label: "Rush EPA/play" },
};
const CFBFASTR_UNIT_METRICS = PPA_UNIT_METRICS.map((metric) => ({ ...metric, ...EPA_OVERRIDES[metric.key] }));

/** The unit table's metrics, in display order, for the release's EPA model. */
export const unitMetrics = (source: MetricSource): readonly UnitMetric[] =>
  source === "cfbfastr" ? CFBFASTR_UNIT_METRICS : PPA_UNIT_METRICS;

export function formatMetric(format: Format, value: number | null): string {
  if (value === null || !Number.isFinite(value)) return "—";
  switch (format) {
    case "epa": {
      const magnitude = Math.abs(value).toFixed(2);
      // A value that rounds to zero carries no sign ("−0.00" reads as a defect).
      if (Number(magnitude) === 0) return magnitude;
      return `${value >= 0 ? "+" : "−"}${magnitude}`;
    }
    case "pct":
      return `${(value * 100).toFixed(1)}%`;
    case "pts":
    case "yds":
      return value.toFixed(2);
    case "field":
      return `Own ${value.toFixed(1)}`;
  }
}

/** Rank text: "#75", "T-75" for a tie, "—" when unranked. */
export function rankLabel(rank: number | null, tied: boolean): string {
  if (rank === null) return "—";
  return tied ? `T-${rank}` : `#${rank}`;
}

/** Tooltip for a rank badge. */
export function rankTitle(rank: number | null, tied: boolean, cohort: number | null): string {
  if (rank === null) return "Not ranked";
  const of = cohort ? ` of ${cohort}` : "";
  return tied ? `Tied for #${rank}${of}` : `National rank #${rank}${of}`;
}

/** Gap in rank percentile (0 to 1) below which a row counts as even / above which it is strong. */
export const EDGE_EVEN_GAP = 0.1;
export const EDGE_STRONG_GAP = 0.3;

function percentile(rank: number, cohort: number): number {
  return cohort > 1 ? 1 - (rank - 1) / (cohort - 1) : 1; // 1 = best in the nation
}

/**
 * Signed rank-percentile gap for one row: positive when the offense is ranked
 * better than the opposing defense, negative when the defense is ahead. Null
 * when either side is unranked (no sample, a zero, or early weeks).
 */
export function rowGap(
  offenseRank: number | null,
  offenseCohort: number | null,
  defenseRank: number | null,
  defenseCohort: number | null,
): number | null {
  if (offenseRank === null || defenseRank === null) return null;
  return percentile(offenseRank, offenseCohort ?? 138) - percentile(defenseRank, defenseCohort ?? 138);
}

/**
 * Which side of the row has the edge: the offense when its national rank beats
 * the opposing defense's by more than the even band, the defense when it is
 * ahead. Null when either side is unranked.
 */
export function rowEdge(
  offenseRank: number | null,
  offenseCohort: number | null,
  defenseRank: number | null,
  defenseCohort: number | null,
): RowEdge | null {
  const gap = rowGap(offenseRank, offenseCohort, defenseRank, defenseCohort);
  if (gap === null) return null;
  const size = Math.abs(gap);
  if (size < EDGE_EVEN_GAP) return { side: "even", strength: null };
  return {
    side: gap > 0 ? "offense" : "defense",
    strength: size >= EDGE_STRONG_GAP ? "strong" : "slight",
  };
}

/** One side of a mismatch: a team's unit and where it ranks on the metric. */
export interface MismatchSide {
  team: string;
  unit: StatRole;
  rank: number;
  cohort: number | null;
  tied: boolean;
}

/** One of the most lopsided rows across the offense-vs-defense panels. */
export interface Mismatch {
  metric: string;
  /** The side holding the advantage, and the other team's opposing unit. */
  favored: MismatchSide;
  other: MismatchSide;
  /** Rank places between the two sides (for example 106 places). */
  spots: number;
  /** Absolute percentile gap (0 to 1); orders the list. */
  gap: number;
}

/** "New Mexico State offense by 106 spots". */
export function mismatchSummary(m: Mismatch): string {
  return `${m.favored.team} ${m.favored.unit} by ${m.spots} ${m.spots === 1 ? "spot" : "spots"}`;
}

/**
 * The `count` rows with the biggest rank-percentile gap, largest first. Rows
 * inside the even band or with an unranked side are skipped; ties keep display
 * order (panel order, then row order). Pass one panel to get that panel's edges.
 */
export function topMismatches(
  panels: { offenseTeam: string; defenseTeam: string; rows: UnitMatchupRow[] }[],
  count = 3,
): Mismatch[] {
  const found: { mismatch: Mismatch; order: number }[] = [];
  let order = 0;
  for (const { offenseTeam, defenseTeam, rows } of panels) {
    for (const row of rows) {
      order += 1;
      const gap = rowGap(row.offenseRank, row.offenseCohort, row.defenseRank, row.defenseCohort);
      if (gap === null || Math.abs(gap) < EDGE_EVEN_GAP) continue;
      if (row.offenseRank === null || row.defenseRank === null) continue;
      const offense: MismatchSide = {
        team: offenseTeam,
        unit: "offense",
        rank: row.offenseRank,
        cohort: row.offenseCohort,
        tied: row.offenseTied,
      };
      const defense: MismatchSide = {
        team: defenseTeam,
        unit: "defense",
        rank: row.defenseRank,
        cohort: row.defenseCohort,
        tied: row.defenseTied,
      };
      const offenseFavored = gap > 0;
      found.push({
        order,
        mismatch: {
          metric: row.name,
          favored: offenseFavored ? offense : defense,
          other: offenseFavored ? defense : offense,
          spots: Math.abs(row.offenseRank - row.defenseRank),
          gap: Math.abs(gap),
        },
      });
    }
  }
  return found
    .sort((a, b) => b.mismatch.gap - a.mismatch.gap || a.order - b.order)
    .slice(0, count)
    .map((item) => item.mismatch);
}

/** Row counts per side, for the summary above each table. */
export function edgeSummary(rows: UnitMatchupRow[]): { offense: number; defense: number; even: number } {
  const out = { offense: 0, defense: 0, even: 0 };
  for (const row of rows) if (row.edge) out[row.edge.side] += 1;
  return out;
}

/**
 * Rows from the first of `[week, week - 1]` that has any, so one source can fall back without
 * dragging the other along. Only `[week]` when week is 0; never queries a negative week.
 */
export async function firstNonEmptyWeek<T>(week: number, load: (asOfWeek: number) => Promise<T[]>): Promise<T[]> {
  const weeks = week > 0 ? [week, week - 1] : [week];
  for (const asOfWeek of weeks) {
    const rows = await load(asOfWeek);
    if (rows.length > 0) return rows;
  }
  return [];
}

function find(rows: TeamStatRow[], team: string, role: StatRole, metric: string) {
  return rows.find((r) => r.team === team && r.role === role && r.metric === metric) ?? null;
}

/**
 * Offense of `offenseTeam` against the defense of `defenseTeam`; missing data shows "—".
 * An optional metric with no value on either side (offense or defense) in `rows` is left out entirely.
 */
export function buildUnitRows(
  rows: TeamStatRow[],
  offenseTeam: string,
  defenseTeam: string,
  source: MetricSource = "ppa",
): UnitMatchupRow[] {
  const published = new Set(rows.filter((r) => r.value !== null && Number.isFinite(r.value)).map((r) => r.metric));
  return unitMetrics(source).filter((m) => !m.optional || published.has(m.key)).map(({ key, label, format, section }) => {
    const off = find(rows, offenseTeam, "offense", key);
    const def = find(rows, defenseTeam, "defense", key);
    // An exact zero is no ranking signal (many teams share it): show the value, not a rank.
    const offRank = off?.value === 0 ? null : (off?.rank ?? null);
    const defRank = def?.value === 0 ? null : (def?.rank ?? null);
    return {
      key,
      name: label,
      exposure: metricExposureLabel(key, source),
      offenseValue: formatMetric(format, off?.value ?? null),
      offenseN: off?.n ?? null,
      offenseGames: off?.games ?? null,
      offenseIncomplete: off?.incomplete,
      offenseRank: offRank,
      offenseCohort: offRank === null ? null : (off?.cohortSize ?? null),
      offenseTied: offRank !== null && Boolean(off?.tied),
      defenseValue: formatMetric(format, def?.value ?? null),
      defenseN: def?.n ?? null,
      defenseGames: def?.games ?? null,
      defenseIncomplete: def?.incomplete,
      defenseRank: defRank,
      defenseCohort: defRank === null ? null : (def?.cohortSize ?? null),
      defenseTied: defRank !== null && Boolean(def?.tied),
      edge: rowEdge(offRank, off?.cohortSize ?? null, defRank, def?.cohortSize ?? null),
      section,
    };
  });
}

/** Completed FBS games behind a team's snapshot (0 when it has no rows). */
export function gamesBehind(rows: TeamStatRow[], team: string): number {
  return rows.reduce((max, r) => (r.team === team ? Math.max(max, r.games) : max), 0);
}

/** True when any row shows "—" for a value (no clean data to compute it), on either side. */
export function hasMissingValue(...panels: UnitMatchupRow[][]): boolean {
  return panels.some((rows) => rows.some((row) => row.offenseValue === "—" || row.defenseValue === "—"));
}

/** Rows grouped by section, preserving the display order. */
export function groupUnitRows(
  rows: UnitMatchupRow[],
): { section: MetricSection; label: string; rows: UnitMatchupRow[] }[] {
  const groups: { section: MetricSection; label: string; rows: UnitMatchupRow[] }[] = [];
  for (const row of rows) {
    const last = groups[groups.length - 1];
    if (last && last.section === row.section) last.rows.push(row);
    else groups.push({ section: row.section, label: SECTION_LABELS[row.section], rows: [row] });
  }
  return groups;
}

export function cohortSizeOf(rows: TeamStatRow[]): number | null {
  const sizes = rows.map((r) => r.cohortSize).filter((n): n is number => n !== null);
  return sizes.length ? Math.max(...sizes) : null;
}

export interface MatchupStats {
  /** Snapshot covers FBS-vs-FBS games completed before this week's slate. */
  asOfWeek: number;
  awayGames: number;
  homeGames: number;
  cohortSize: number | null;
  awayOffVsHomeDef: UnitMatchupRow[];
  homeOffVsAwayDef: UnitMatchupRow[];
}

/** Build the stats block from raw rows; null when nothing was published. */
export function buildMatchupStats(
  rows: TeamStatRow[],
  week: number,
  awayTeam: string,
  homeTeam: string,
  source: MetricSource = "ppa",
): MatchupStats | null {
  if (rows.length === 0) return null;
  return {
    asOfWeek: week,
    awayGames: gamesBehind(rows, awayTeam),
    homeGames: gamesBehind(rows, homeTeam),
    cohortSize: cohortSizeOf(rows),
    awayOffVsHomeDef: buildUnitRows(rows, awayTeam, homeTeam, source),
    homeOffVsAwayDef: buildUnitRows(rows, homeTeam, awayTeam, source),
  };
}

/** The sample-size line under a unit value: count, what it counts, any excluded possessions, and games. */
export function sampleSizeText(n: number, exposure: string, games: number | null | undefined, incomplete?: number): string {
  const excluded = incomplete === undefined ? "" : ` (${incomplete.toLocaleString("en-US")} incomplete excluded)`;
  return `${n.toLocaleString("en-US")} ${exposure}${excluded} · ${games ?? "—"} games`;
}

/**
 * Denominator of each published metric, matching its producer's valid observations. A cfbfastR
 * release counts only retained plays (those on complete possessions) and complete possessions.
 */
export function metricExposureLabel(key: string, source: MetricSource = "ppa"): string {
  if (source === "cfbfastr") {
    if (key === "epa_per_possession") return "complete possessions";
    if (key === "epa_per_play") return "retained plays";
    if (key === "early_down_epa") return "retained early-down plays";
    if (key === "epa_pass") return "retained pass plays";
    if (key === "epa_rush") return "retained rush plays";
  }
  if (key === "ppp" || key === "epa_per_possession") return "possessions";
  if (key === "scoring_opp_rate" || key === "avg_start_field_pos") return "drives";
  if (key === "pts_per_scoring_opp") return "scoring opportunities";
  if (key === "conv_rate_3rd_4th") return "3rd/4th-down attempts";
  if (key === "early_down_epa") return "early-down plays";
  if (key === "epa_pass") return "pass plays";
  if (key === "epa_rush") return "rush plays";
  return "plays";
}
