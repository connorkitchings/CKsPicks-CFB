import type { CfpGame, CfpProjection } from "../../lib/cfp";

const game = (gameId: number, overrides: Partial<CfpGame>): CfpGame => ({
  gameId, round: 1, startDate: "2026-12-19T17:00:00Z", homeTeam: "Oregon", awayTeam: "Alabama", neutralSite: false,
  homePoints: null, awayPoints: null, predictedSpread: 8, predictedTotal: 50,
  homeTeamSpreadLine: -4, totalLine: 48, forecastAt: "2026-12-18T12:00:00Z",
  spreadCapturedAt: "2026-12-18T12:00:00Z", totalCapturedAt: "2026-12-18T12:00:00Z", spreadResult: null, totalResult: null,
  ...overrides,
});

export const cfpFixture: CfpProjection = {
  season: 2026, updatedAt: "2026-12-20T12:00:00Z",
  games: [
    game(1001, { homePoints: 28, awayPoints: 17, spreadResult: "win", totalResult: "loss", retrospective: true }),
    game(1002, { homeTeam: "Texas", awayTeam: "Georgia", homePoints: 14, awayPoints: 24, predictedSpread: null, predictedTotal: null, forecastAt: null }),
    game(1003, { round: 2, startDate: "2027-01-01T17:00:00Z", homeTeam: "Ohio State", awayTeam: "Oregon", neutralSite: true, homeTeamSpreadLine: null, totalLine: null, spreadCapturedAt: null, totalCapturedAt: null }),
  ],
};
