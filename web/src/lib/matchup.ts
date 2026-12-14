import { cache } from "react";
import { and, eq, inArray } from "drizzle-orm";
import { schema } from "./db.ts";
import { getMetricSource, getSeasonDb } from "./season-release";
import { releaseCached } from "./release-cache.ts";
import { getRatingsAsOf } from "./v5.ts";
import { ratingName } from "./rating-names.ts";
import {
  matchupRatingQuery,
  ratingComponentsQuery,
  renderedRatingSource,
  teamScheduleQuery,
} from "./matchup-rating-query.ts";
import {
  buildUnitBreakdown,
  componentId,
  type ComponentRow,
  type RatingBreakdown,
  type ScheduledGame,
  type UnitRole,
} from "./rating-breakdown.ts";
import {
  displaySystemName,
  isAllowedSeason,
  isPublishedWeek,
  publicationScope,
} from "./publication.ts";
import {
  getGamesForWeek,
  getMarketGamesForWeek,
  getTeamPossessionStats,
  getTeamSeasonStats,
} from "./queries.ts";
import {
  buildMatchupStats,
  type MatchupStats,
} from "./team-stats.ts";
import { selectMatchupView } from "./matchup-visibility.ts";
import { matchupLineage, type MatchupLineageStatus } from "./matchup-lineage.ts";
import { RowContractError } from "./row-guard.ts";
import {
  marketSpreadView,
  modelSpreadView,
  spreadEdge,
  spreadLabel,
  totalEdge,
} from "./betting-format.ts";

export interface TeamRatingSummary {
  team: string;
  rank: number | null;
  overallRating: number | null;
  offenseRating: number | null;
  offenseRank: number | null;
  defenseRating: number | null;
  defenseRank: number | null;
}

export interface MatchupData {
  gameId: number;
  season: number;
  week: number;
  startDate: Date;
  /** When this game's forecast row was last updated (not the kickoff time). */
  updatedAt: Date;
  homeTeam: string;
  awayTeam: string;
  /** Season W-L as of kickoff (null before a team's first game). */
  homeRecord: string | null;
  awayRecord: string | null;
  venueCity: string | null;
  venueState: string | null;
  neutralSite: boolean | null;
  /** Null in market mode: no model is published, so no system is named. */
  systemName: string | null;
  modelId: string | null;
  publicationMode: "predictions" | "market";
  // Odds & Model
  marketSpread: string;
  marketSpreadLine: number | null;
  modelSpread: string;
  marketTotal: number | null;
  modelTotal: number | null;
  spreadLean: "home" | "away" | null;
  totalLean: "over" | "under" | null;
  edgeSpread: number | null;
  edgeTotal: number | null;
  /** Model minus market, as the Picks cards show it (null in market mode). */
  modelSpreadEdge: number | null;
  modelTotalEdge: number | null;
  /** Sportsbook behind each best line when the run recorded one. */
  spreadSource: string | null;
  totalSource: string | null;
  spreadCapturedAt?: Date | null;
  totalCapturedAt?: Date | null;
  highConfidence: boolean;
  // Final results if game completed
  homeFinalPoints: number | null;
  awayFinalPoints: number | null;
  spreadResult: "win" | "loss" | "push" | null;
  totalResult: "win" | "loss" | "push" | null;
  // Ratings
  awayRating: TeamRatingSummary;
  homeRating: TeamRatingSummary;
  /** Pre-game team stats; null when no snapshot is published for this week. */
  stats: MatchupStats | null;
  /** True when stored stat rows broke their contract; distinct from "not published". */
  statsUnavailable: boolean;
  lineageStatus: MatchupLineageStatus;
  lineageReason: string;
  /** Per-unit prior and per-game evidence behind the four displayed ratings. */
  ratingBreakdown: RatingBreakdown;
}

/** Silver-based and V5 possession stats for the two teams (raw values only). */
async function getMatchupStatRows(season: number, week: number, teams: string[]) {
  try {
    const [silver, possession] = await Promise.all([
      getTeamSeasonStats(season, week, teams),
      getTeamPossessionStats(season, week, teams),
    ]);
    return { rows: [...silver, ...possession], unavailable: false };
  } catch (error) {
    // Never show partial or coerced stats when the stored rows broke their contract.
    if (error instanceof RowContractError) return { rows: [], unavailable: true };
    throw error;
  }
}

// Release-scoped lookups, cached per release. Their keys are real runs, teams and manifests
// (never the URL's game id), so arbitrary request paths cannot create cache entries. The
// stat-provenance lookups throw on failure: the caller turns that into "lookup unavailable"
// and a failure is never cached.
const getRunRatingManifest = releaseCached("getMatchupRunRatingManifest", async (season: number, runId: string) => {
  const db = await getSeasonDb(season);
  const rows = await db.select({ ratingManifestSha256: schema.predictionRuns.ratingManifestSha256 })
    .from(schema.predictionRuns).where(eq(schema.predictionRuns.runId, runId)).limit(1);
  return rows[0]?.ratingManifestSha256 ?? null;
});

const getRatingProvenance = releaseCached("getMatchupRatingProvenance", async (
  season: number, kickoffMs: number, teams: string[], sourceManifestSha256: string,
) => {
  const db = await getSeasonDb(season);
  const rows = await matchupRatingQuery(db, season, new Date(kickoffMs), teams, sourceManifestSha256);
  return rows.map(({ team, sourceManifestSha256: sha }) => ({ team, sourceManifestSha256: sha }));
});

// Component rows are insert-only per release and keyed by the rendered snapshot ids; the
// schedule is the release's games table. Both throw on failure and are never cached then.
const getRatingComponents = releaseCached("getMatchupRatingComponents", async (
  season: number, sourceManifestSha256: string, componentIds: string[],
): Promise<ComponentRow[]> => {
  const db = await getSeasonDb(season);
  return ratingComponentsQuery(db, season, sourceManifestSha256, componentIds);
});

const getTeamSchedule = releaseCached("getMatchupTeamSchedule", async (season: number, teams: string[]) => {
  const db = await getSeasonDb(season);
  return teamScheduleQuery(db, season, teams);
});

const getStatProvenance = releaseCached("getMatchupStatProvenance", async (season: number, week: number, teams: string[]) => {
  const db = await getSeasonDb(season);
  return db.selectDistinct({
    team: schema.teamPossessionStats.team,
    ratingManifestSha256: schema.teamPossessionStats.ratingManifestSha256,
    measurementManifestSha256: schema.teamPossessionStats.measurementManifestSha256,
  }).from(schema.teamPossessionStats).where(and(
    eq(schema.teamPossessionStats.season, season),
    eq(schema.teamPossessionStats.asOfWeek, week),
    inArray(schema.teamPossessionStats.team, teams),
  ));
});

const getPublishedMeasurement = releaseCached("getMatchupPublishedMeasurement", async (
  season: number, ratingManifestSha256: string, measurementManifestSha256: string,
) => {
  const db = await getSeasonDb(season);
  const published = await db.select({ measurementManifestSha256: schema.matchupDataPublications.measurementManifestSha256 })
    .from(schema.matchupDataPublications).where(and(
      eq(schema.matchupDataPublications.season, season),
      eq(schema.matchupDataPublications.ratingManifestSha256, ratingManifestSha256),
      eq(schema.matchupDataPublications.measurementManifestSha256, measurementManifestSha256),
    )).limit(1);
  return published[0]?.measurementManifestSha256 ?? null;
});

/**
 * Fetch and construct authentic matchup breakdown for a specific gameId.
 * Never produces synthetic or mocked statistical metrics. Model fields follow
 * the same publication boundary as the Picks page: only the explicitly selected
 * public run for a published week, and only in "predictions" mode.
 */
export const getMatchupData = cache(async (gameId: number): Promise<MatchupData | null> => {
  if (process.env.CFB_UI_TEST_MODE === "1") {
    const fx = await import("@/test/fixtures/matchup");
    return fx.fixtureMatchupForId(gameId);
  }
  const db = await getSeasonDb(publicationScope.season);
  const identity = await db
    .select({ season: schema.games.season, week: schema.games.week })
    .from(schema.games)
    .where(eq(schema.games.gameId, gameId))
    .limit(1);
  if (identity.length === 0) return null;
  const { season, week } = identity[0];

  // Unpublished seasons/weeks do not exist as far as the public site is concerned.
  if (!isAllowedSeason(season) || !isPublishedWeek(season, week)) return null;

  const mode = publicationScope.mode;
  const games =
    mode === "predictions"
      ? await getGamesForWeek(season, week)
      : await getMarketGamesForWeek(season, week);
  const game = games.find((g) => g.gameId === gameId);
  const view = selectMatchupView(game, mode);
  if (!game || !view) return null;

  const homeFinalPoints = view.homePoints;
  const awayFinalPoints = view.awayPoints;

  const selectedRunId = game.publicationMode === "predictions" ? game.runId : null;
  const ratingTeams = [ratingName(game.homeTeam), ratingName(game.awayTeam)];
  const teams = [game.homeTeam, game.awayTeam];

  // Independent lookups run together. Ratings are those known before kickoff, matching the
  // pre-game stats snapshot (never post-game ratings that already include this result).
  const [forecastRatingManifestSha256, ratings, statRows, statProvenance] = await Promise.all([
    selectedRunId ? getRunRatingManifest(season, selectedRunId) : Promise.resolve(null),
    getRatingsAsOf(season, game.startDate.getTime()),
    getMatchupStatRows(season, week, teams),
    getStatProvenance(season, week, teams).then((rows) => ({ rows, unavailable: false }), () => ({ rows: [], unavailable: true })),
  ]);
  const statProvenanceRows = statProvenance.rows;
  let lineageLookupUnavailable = statProvenance.unavailable;

  const statRatingManifests = new Set(statProvenanceRows.map((row) => row.ratingManifestSha256));
  const statMeasurementManifests = new Set(statProvenanceRows.map((row) => row.measurementManifestSha256));
  const statRatingManifestSha256 = statRatingManifests.size === 1 ? [...statRatingManifests][0] : null;
  const statMeasurementManifestSha256 = statMeasurementManifests.size === 1 ? [...statMeasurementManifests][0] : null;

  const renderedSource = renderedRatingSource(ratings, ratingTeams);
  const renderedRow = (team: string) => ratings.find((r) => r.team === ratingName(team));
  const units = ([game.awayTeam, game.homeTeam] as const).flatMap((team) =>
    (["offense", "defense"] as const).map((role) => ({ team, role, snapshotId: renderedRow(team)?.snapshotId })));
  const componentIds = units.flatMap(({ role, snapshotId }) => (snapshotId ? [componentId(snapshotId, role)] : []));
  const [ratingProvenanceRows, publishedMeasurementManifestSha256, components, schedule] = await Promise.all([
    renderedSource ? getRatingProvenance(season, game.startDate.getTime(), ratingTeams, renderedSource) : Promise.resolve([]),
    statRatingManifestSha256 && statMeasurementManifestSha256 && !lineageLookupUnavailable
      ? getPublishedMeasurement(season, statRatingManifestSha256, statMeasurementManifestSha256).catch(() => {
        lineageLookupUnavailable = true;
        return null;
      })
      : Promise.resolve(null),
    // The breakdown never fails the page: a failed lookup becomes "unavailable" per unit.
    renderedSource && componentIds.length > 0
      ? getRatingComponents(season, renderedSource, componentIds).catch(() => null)
      : Promise.resolve([]),
    getTeamSchedule(season, teams).catch(() => null),
  ]);
  const latestRatingManifestByTeam = new Map<string, string>();
  for (const row of ratingProvenanceRows) {
    if (!latestRatingManifestByTeam.has(row.team)) latestRatingManifestByTeam.set(row.team, row.sourceManifestSha256);
  }
  const ratingManifests = new Set(latestRatingManifestByTeam.values());
  const ratingManifestSha256 = latestRatingManifestByTeam.size === 2 && ratingManifests.size === 1
    ? [...ratingManifests][0]
    : null;

  const rankBy = (key: "overallRating" | "offenseRating" | "defenseRating") => {
    const ranks = new Map<string, number>();
    [...ratings]
      .sort((a, b) => b[key] - a[key])
      .forEach((r, idx) => ranks.set(r.team, idx + 1));
    return ranks;
  };
  const overallRanks = rankBy("overallRating");
  const offenseRanks = rankBy("offenseRating");
  const defenseRanks = rankBy("defenseRating");

  // Nine teams are stored in v5_rating_snapshots under legacy names ("San Jose
  // State", "Hawai_i", ...); TEAM_LOGO_MAP maps the game's CFBD name to them.
  const summarize = (team: string): TeamRatingSummary => {
    const key = ratingName(team);
    const row = ratings.find((r) => r.team === key);
    return {
      team,
      rank: overallRanks.get(key) ?? null,
      overallRating: row?.overallRating ?? null,
      offenseRating: row?.offenseRating ?? null,
      offenseRank: offenseRanks.get(key) ?? null,
      defenseRating: row?.defenseRating ?? null,
      defenseRank: defenseRanks.get(key) ?? null,
    };
  };

  const componentsById = components && new Map(components.map((row) => [row.componentId, row]));
  const scheduleById = schedule && new Map<number, ScheduledGame>(schedule.map((scheduled) => [scheduled.gameId, scheduled]));
  const breakdownUnit = (team: string, role: UnitRole) => {
    const row = renderedRow(team);
    const ranks = role === "offense" ? offenseRanks : defenseRanks;
    return buildUnitBreakdown({
      role,
      team,
      rendered: row && {
        snapshotId: row.snapshotId,
        sourceManifestSha256: row.sourceManifestSha256,
        ratingTeam: row.team,
        rating: role === "offense" ? row.offenseRating : row.defenseRating,
        rank: ranks.get(row.team) ?? null,
      },
      components: componentsById,
      schedule: scheduleById,
    });
  };

  const marketView = marketSpreadView(game.homeTeam, game.awayTeam, view.marketSpreadLine);
  const modelView = modelSpreadView(game.homeTeam, game.awayTeam, view.predictedSpread);

  const lineage = matchupLineage({
    forecastRunId: view.publicationMode === "predictions" ? selectedRunId : null,
    forecastRatingManifestSha256,
    ratingManifestSha256,
    statRatingManifestSha256,
    statMeasurementManifestSha256,
    publishedMeasurementManifestSha256,
    requiredStatRows: 2,
    presentStatRows: new Set(statProvenanceRows.map((row) => row.team)).size,
    statsUnavailable: statRows.unavailable || lineageLookupUnavailable,
  });

  return {
    gameId: game.gameId,
    season: game.season,
    week: game.week,
    startDate: game.startDate,
    updatedAt: game.updatedAt,
    homeTeam: game.homeTeam,
    awayTeam: game.awayTeam,
    homeRecord: game.homeRecord ?? null,
    awayRecord: game.awayRecord ?? null,
    venueCity: game.venueCity ?? null,
    venueState: game.venueState ?? null,
    neutralSite: game.neutralSite ?? null,
    systemName: displaySystemName(view.systemName),
    modelId: view.modelId,
    publicationMode: view.publicationMode,
    marketSpread: spreadLabel(marketView),
    marketSpreadLine: view.marketSpreadLine,
    modelSpread: spreadLabel(modelView),
    marketTotal: view.marketTotal,
    modelTotal: view.predictedTotal,
    spreadLean: view.spreadLean,
    totalLean: view.totalLean,
    edgeSpread: view.edgeSpread,
    edgeTotal: view.edgeTotal,
    modelSpreadEdge: spreadEdge(modelView, marketView),
    modelTotalEdge: totalEdge(view.predictedTotal, view.marketTotal),
    spreadSource: view.spreadSource,
    totalSource: view.totalSource,
    spreadCapturedAt: view.spreadCapturedAt,
    totalCapturedAt: view.totalCapturedAt,
    highConfidence: view.highConfidence,
    homeFinalPoints,
    awayFinalPoints,
    spreadResult: view.spreadResult,
    totalResult: view.totalResult,
    awayRating: summarize(game.awayTeam),
    homeRating: summarize(game.homeTeam),
    stats: statRows.unavailable
      ? null
      : buildMatchupStats(statRows.rows, week, game.awayTeam, game.homeTeam, await getMetricSource(season)),
    statsUnavailable: statRows.unavailable,
    lineageStatus: lineage.status,
    lineageReason: lineage.reason,
    ratingBreakdown: {
      awayOffense: breakdownUnit(game.awayTeam, "offense"),
      awayDefense: breakdownUnit(game.awayTeam, "defense"),
      homeOffense: breakdownUnit(game.homeTeam, "offense"),
      homeDefense: breakdownUnit(game.homeTeam, "defense"),
    },
  };
});
