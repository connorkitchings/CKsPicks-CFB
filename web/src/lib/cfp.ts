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

type Grade = "win" | "loss" | "push" | null;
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
};
export type CfpProjection = { season: number; updatedAt: string; games: CfpGame[] };

export function cfpRound(games: CfpGame[], requested: string | undefined, now: Date): CfpRound {
  const explicit = CFP_ROUNDS.find((round) => String(round) === requested);
  if (explicit !== undefined) return explicit;
  const unfinished = games.filter((game) => game.homePoints === null || game.awayPoints === null);
  return CFP_ROUNDS.find((round) => unfinished.some((game) => game.round === round && new Date(game.startDate) > now))
    ?? CFP_ROUNDS.find((round) => unfinished.some((game) => game.round === round))
    ?? [...CFP_ROUNDS].reverse().find((round) => games.some((game) => game.round === round))
    ?? 1;
}

export function showCfp(projection: CfpProjection, params: { week?: string; cfp?: string }, season: number): boolean {
  return projection.season === season && projection.games.length > 0
    && (params.cfp !== undefined || params.week === undefined);
}

export function cfpRecord(games: CfpGame[], kind: "spread" | "total") {
  const record = { win: 0, loss: 0, push: 0 };
  for (const game of games) {
    const result = kind === "spread" ? game.spreadResult : game.totalResult;
    if (result && game.homePoints !== null && game.awayPoints !== null) record[result]++;
  }
  return record;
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
  const spread = deriveSpreadView(game.predictedSpread, game.homeTeamSpreadLine);
  const total = deriveTotalView(game.predictedTotal, game.totalLine);
  return {
    ...base, publicationMode: "predictions", runId: null,
    runState: "published", predictedSpread: game.predictedSpread, predictedTotal: game.predictedTotal,
    predictedSpreadStdDev: null, predictedTotalStdDev: null,
    spreadLean: spread.edge === 0 ? null : spread.lean, totalLean: total.edge === 0 ? null : total.lean,
    edgeSpread: spread.edge, edgeTotal: total.edge, highConfidence: false,
    systemName: "Blitzkrieg", modelId: null, regime: "established",
    homeCompletedGames: 0, awayCompletedGames: 0, spreadModelVersion: null, totalModelVersion: null,
    spreadResult: game.spreadResult, totalResult: game.totalResult,
    spreadCapturedAt: game.spreadCapturedAt ? new Date(game.spreadCapturedAt) : null,
    totalCapturedAt: game.totalCapturedAt ? new Date(game.totalCapturedAt) : null,
  };
}
