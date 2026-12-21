import type { Game } from "./queries";
import { deriveSpreadView, deriveTotalView } from "./publication.ts";

export const CFP_ROUNDS = [1, 2, 3, 4] as const;
export type CfpRound = typeof CFP_ROUNDS[number];
export const CFP_ROUND_LABELS: Record<CfpRound, string> = {
  1: "First round",
  2: "Quarterfinals",
  3: "Semifinals",
  4: "National championship",
};
export const CFP_ROUND_SHORT: Record<CfpRound, string> = {
  1: "R1",
  2: "QF",
  3: "SF",
  4: "Final",
};

export type CfpView = "games" | "bracket";
export type CfpRecordScope = "prospective" | "retrospective" | "all";
type Grade = "win" | "loss" | "push" | null;

export type CfpBracketSlot = {
  id: string;
  round: CfpRound;
  bowlName: string;
  location: string | null;
  venue?: string | null;
  startDate: string;
  feedsInto: string | null;
  feedsSide: "home" | "away" | null;
  byeTeam: string | null;
  gameId: number | null;
};

export type CfpBracketTopology = {
  seeds: Record<string, number>;
  slots: CfpBracketSlot[];
};

export type CfpGame = {
  gameId: number;
  round: CfpRound;
  startDate: string;
  homeTeam: string;
  awayTeam: string;
  neutralSite: boolean | null;
  homePoints: number | null;
  awayPoints: number | null;
  predictedSpread: number | null;
  predictedTotal: number | null;
  homeTeamSpreadLine: number | null;
  totalLine: number | null;
  forecastAt: string | null;
  spreadCapturedAt: string | null;
  totalCapturedAt: string | null;
  spreadResult: Grade;
  totalResult: Grade;
  retrospective?: boolean;
  slotId?: string | null;
  bowlName?: string | null;
  venue?: string | null;
  location?: string | null;
  homeSeed?: number | null;
  awaySeed?: number | null;
  homeBye?: boolean | null;
  awayBye?: boolean | null;
  homeRestDays?: number | null;
  awayRestDays?: number | null;
};

export type CfpProjection = {
  season: number;
  updatedAt: string;
  games: CfpGame[];
  bracket?: CfpBracketTopology | null;
};

export type CfpTeamRating = {
  team: string;
  week: number;
  cutoffUtc: string;
  overallRating: number;
  overallRank: number;
  offenseRating: number;
  offenseRank: number;
  defenseRating: number;
  defenseRank: number;
  cohortSize: number;
};

export type RawRatingSnapshot = {
  team: string;
  week: number;
  cutoffUtc: Date | string;
  overallRating: number;
  offenseRating: number;
  defenseRating: number;
};

export function cfpView(requested: string | undefined): CfpView {
  return requested === "bracket" ? "bracket" : "games";
}

export function cfpRound(games: CfpGame[], requested: string | undefined, now: Date): CfpRound {
  const explicit = CFP_ROUNDS.find((round) => String(round) === requested);
  if (explicit !== undefined) return explicit;
  const unfinished = games.filter((game) => game.homePoints === null || game.awayPoints === null);
  return CFP_ROUNDS.find((round) => unfinished.some((game) => game.round === round && new Date(game.startDate) > now))
    ?? CFP_ROUNDS.find((round) => unfinished.some((game) => game.round === round))
    ?? [...CFP_ROUNDS].reverse().find((round) => games.some((game) => game.round === round))
    ?? 1;
}

export function showCfp(projection: CfpProjection, params: { week?: string; cfp?: string; view?: string }, season: number): boolean {
  return projection.season === season && projection.games.length > 0
    && (params.cfp !== undefined || params.view === "bracket" || params.week === undefined);
}

/** Full-precision projected scores derived from predicted home margin and total. */
export function projectedScores(
  predictedSpread: number | null,
  predictedTotal: number | null,
): { home: number; away: number } | null {
  if (predictedSpread === null || predictedTotal === null) return null;
  if (!Number.isFinite(predictedSpread) || !Number.isFinite(predictedTotal)) return null;
  return {
    home: (predictedTotal + predictedSpread) / 2,
    away: (predictedTotal - predictedSpread) / 2,
  };
}

/** Full-precision predicted outright winner (+margin favors home, -margin favors away). */
export function predictedWinner(game: Pick<CfpGame, "predictedSpread">): "home" | "away" | null {
  if (game.predictedSpread === null || !Number.isFinite(game.predictedSpread) || game.predictedSpread === 0) return null;
  return game.predictedSpread > 0 ? "home" : "away";
}

/** Full-precision market outright favorite (-line favors home, +line favors away). */
export function marketFavorite(game: Pick<CfpGame, "homeTeamSpreadLine">): "home" | "away" | null {
  if (game.homeTeamSpreadLine === null || !Number.isFinite(game.homeTeamSpreadLine) || game.homeTeamSpreadLine === 0) return null;
  return game.homeTeamSpreadLine < 0 ? "home" : "away";
}

/** True when model and market both pick an outright winner and disagree. */
export function outrightDisagreement(game: Pick<CfpGame, "predictedSpread" | "homeTeamSpreadLine">): boolean {
  const model = predictedWinner(game);
  const market = marketFavorite(game);
  return model !== null && market !== null && model !== market;
}

export function cfpRecordByProvenance(
  games: CfpGame[],
  kind: "spread" | "total",
  scope: CfpRecordScope = "all",
) {
  const record = { win: 0, loss: 0, push: 0 };
  for (const game of games) {
    const isRetro = game.retrospective === true;
    if (scope === "prospective" && isRetro) continue;
    if (scope === "retrospective" && !isRetro) continue;
    const result = kind === "spread" ? game.spreadResult : game.totalResult;
    if (result && game.homePoints !== null && game.awayPoints !== null) record[result]++;
  }
  return record;
}

export function cfpRecord(games: CfpGame[], kind: "spread" | "total") {
  return cfpRecordByProvenance(games, kind, "all");
}

/** Compute competition ranks (1-based, higher value = better rank). */
function competitionRanks(items: { team: string; value: number }[]): Map<string, number> {
  const sorted = [...items].sort((a, b) => b.value - a.value || a.team.localeCompare(b.team));
  const ranks = new Map<string, number>();
  for (let i = 0; i < sorted.length; i++) {
    if (i > 0 && sorted[i].value === sorted[i - 1].value) {
      ranks.set(sorted[i].team, ranks.get(sorted[i - 1].team)!);
    } else {
      ranks.set(sorted[i].team, i + 1);
    }
  }
  return ranks;
}

/**
 * Strictly verify that server-loaded ratings come from the Week 15 snapshot.
 * Fails closed to null if empty or if any row belongs to another week,
 * never silently substituting a different rating period.
 */
export function verifyWeek15Ratings(
  rows: readonly RawRatingSnapshot[],
): Record<string, CfpTeamRating> | null {
  if (rows.length === 0) return null;
  if (rows.some((row) => row.week !== 15)) return null;
  const overallRanks = competitionRanks(rows.map((r) => ({ team: r.team, value: r.overallRating })));
  const offenseRanks = competitionRanks(rows.map((r) => ({ team: r.team, value: r.offenseRating })));
  const defenseRanks = competitionRanks(rows.map((r) => ({ team: r.team, value: r.defenseRating })));
  const cohortSize = rows.length;
  const result: Record<string, CfpTeamRating> = {};
  for (const row of rows) {
    result[row.team] = {
      team: row.team,
      week: 15,
      cutoffUtc: row.cutoffUtc instanceof Date ? row.cutoffUtc.toISOString() : String(row.cutoffUtc),
      overallRating: row.overallRating,
      overallRank: overallRanks.get(row.team)!,
      offenseRating: row.offenseRating,
      offenseRank: offenseRanks.get(row.team)!,
      defenseRating: row.defenseRating,
      defenseRank: defenseRanks.get(row.team)!,
      cohortSize,
    };
  }
  return result;
}

export type TeamBracketPath = {
  slotIds: string[];
  edgeKeys: string[];
  completedSlotIds: string[];
  futureSlotIds: string[];
  completedEdgeKeys: string[];
  futureEdgeKeys: string[];
  eliminated: boolean;
  eliminatedRound: CfpRound | null;
};

/**
 * Strip all forecast-derived fields server-side before passing a CFP projection
 * to client components in market-only mode.
 */
export function sanitizeCfpProjection(
  projection: CfpProjection,
  mode: "predictions" | "market",
): CfpProjection {
  if (mode === "predictions") return projection;
  return {
    ...projection,
    games: projection.games.map((game) => {
      const sanitized: CfpGame = {
        ...game,
        predictedSpread: null,
        predictedTotal: null,
        forecastAt: null,
        spreadResult: null,
        totalResult: null,
      };
      delete sanitized.retrospective;
      return sanitized;
    }),
  };
}

/**
 * Trace a team's bracket path from its entry slot (R1 or QF bye).
 * Stops at elimination when the team loses a completed game, and separates
 * completed advancement from potential future slots/edges.
 */
export function teamBracketPath(
  bracket: CfpBracketTopology | null | undefined,
  games: readonly CfpGame[],
  team: string | null,
): TeamBracketPath {
  const empty: TeamBracketPath = {
    slotIds: [],
    edgeKeys: [],
    completedSlotIds: [],
    futureSlotIds: [],
    completedEdgeKeys: [],
    futureEdgeKeys: [],
    eliminated: false,
    eliminatedRound: null,
  };
  if (!bracket || !team) return empty;
  const byId = new Map(bracket.slots.map((s) => [s.id, s]));
  const gameById = new Map(games.map((g) => [g.gameId, g]));
  // Find the earliest round slot containing this team.
  const entry = [...bracket.slots]
    .sort((a, b) => a.round - b.round)
    .find((slot) => {
      if (slot.byeTeam === team) return true;
      const g = slot.gameId !== null ? gameById.get(slot.gameId) : undefined;
      return g ? g.homeTeam === team || g.awayTeam === team : false;
    });
  if (!entry) return empty;
  const completedSlotIds: string[] = [];
  const futureSlotIds: string[] = [];
  const completedEdgeKeys: string[] = [];
  const futureEdgeKeys: string[] = [];
  let eliminated = false;
  let eliminatedRound: CfpRound | null = null;
  let cursor: CfpBracketSlot | undefined = entry;
  const seen = new Set<string>();
  while (cursor && !seen.has(cursor.id)) {
    seen.add(cursor.id);
    const g = cursor.gameId !== null ? gameById.get(cursor.gameId) : undefined;
    const isFinal = g !== undefined && g.homePoints !== null && g.awayPoints !== null;
    if (isFinal) {
      completedSlotIds.push(cursor.id);
      const teamWon =
        (g.homeTeam === team && g.homePoints! > g.awayPoints!) ||
        (g.awayTeam === team && g.awayPoints! > g.homePoints!);
      if (!teamWon) {
        eliminated = true;
        eliminatedRound = cursor.round;
        break;
      }
      if (cursor.feedsInto) {
        completedEdgeKeys.push(`${cursor.id}->${cursor.feedsInto}`);
        cursor = byId.get(cursor.feedsInto);
      } else {
        break;
      }
    } else {
      futureSlotIds.push(cursor.id);
      if (cursor.feedsInto) {
        futureEdgeKeys.push(`${cursor.id}->${cursor.feedsInto}`);
        cursor = byId.get(cursor.feedsInto);
      } else {
        break;
      }
    }
  }
  return {
    slotIds: [...completedSlotIds, ...futureSlotIds],
    edgeKeys: [...completedEdgeKeys, ...futureEdgeKeys],
    completedSlotIds,
    futureSlotIds,
    completedEdgeKeys,
    futureEdgeKeys,
    eliminated,
    eliminatedRound,
  };
}

/** Previous-round completed game for a team, if any. */
export function previousCfpResult(games: readonly CfpGame[], team: string, beforeRound: number): CfpGame | null {
  const earlier = games
    .filter((g) => g.round < beforeRound && g.homePoints !== null && g.awayPoints !== null && (g.homeTeam === team || g.awayTeam === team))
    .sort((a, b) => b.round - a.round);
  return earlier[0] ?? null;
}

/** The public market-only view omits forecasts and forecast-derived results. */
export function cfpGameView(game: CfpGame, projection: CfpProjection, mode: "predictions" | "market"): Game {
  const base = {
    gameId: game.gameId, season: projection.season, week: game.round,
    startDate: new Date(game.startDate), homeTeam: game.homeTeam, awayTeam: game.awayTeam,
    homeTeamSpreadLine: game.homeTeamSpreadLine, totalLine: game.totalLine,
    updatedAt: new Date(projection.updatedAt), homePoints: game.homePoints, awayPoints: game.awayPoints,
    homeRecord: null, awayRecord: null, neutralSite: game.neutralSite,
  };
  if (mode === "market") return { ...base, publicationMode: "market", spreadResult: null, totalResult: null };
  // Exact zero-edge resolves to away/under, matching market_grading.py pick_direction()
  // and docs/modeling/record_methodology.md.
  const spread = deriveSpreadView(game.predictedSpread, game.homeTeamSpreadLine);
  const total = deriveTotalView(game.predictedTotal, game.totalLine);
  return {
    ...base, publicationMode: "predictions", runId: null,
    runState: "published", predictedSpread: game.predictedSpread, predictedTotal: game.predictedTotal,
    predictedSpreadStdDev: null, predictedTotalStdDev: null,
    spreadLean: spread.lean, totalLean: total.lean,
    edgeSpread: spread.edge, edgeTotal: total.edge, highConfidence: false,
    systemName: "Blitzkrieg", modelId: null, regime: "established",
    homeCompletedGames: 0, awayCompletedGames: 0, spreadModelVersion: null, totalModelVersion: null,
    spreadResult: game.spreadResult, totalResult: game.totalResult,
    spreadCapturedAt: game.spreadCapturedAt ? new Date(game.spreadCapturedAt) : null,
    totalCapturedAt: game.totalCapturedAt ? new Date(game.totalCapturedAt) : null,
  };
}
