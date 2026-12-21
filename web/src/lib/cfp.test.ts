import test from "node:test";
import assert from "node:assert/strict";
import { cfpFixture } from "../test/fixtures/cfp.ts";
import {
  cfpGameView,
  cfpRecord,
  cfpRecordByProvenance,
  cfpRound,
  cfpView,
  marketFavorite,
  outrightDisagreement,
  predictedWinner,
  previousCfpResult,
  projectedScores,
  sanitizeCfpProjection,
  showCfp,
  teamBracketPath,
  verifyWeek15Ratings,
} from "./cfp.ts";

test("CFP defaults to the next upcoming round and allows explicit rounds", () => {
  const now = new Date("2026-12-20T12:00:00Z");
  assert.equal(cfpRound(cfpFixture.games, undefined, now), 2);
  assert.equal(cfpRound(cfpFixture.games, "1", now), 1);
  assert.equal(cfpRound(cfpFixture.games, "4", now), 4);
  assert.equal(cfpRound(cfpFixture.games, "invalid", now), 2);
  assert.equal(cfpView("bracket"), "bracket");
  assert.equal(cfpView("games"), "games");
  assert.equal(cfpView(undefined), "games");
});

test("CFP becomes the default only with a published slate and leaves explicit weeks accessible", () => {
  assert.equal(showCfp(cfpFixture, {}, 2026), true);
  assert.equal(showCfp(cfpFixture, { week: "15" }, 2026), false);
  assert.equal(showCfp(cfpFixture, { cfp: "1" }, 2026), true);
  assert.equal(showCfp(cfpFixture, { view: "bracket" }, 2026), true);
  assert.equal(showCfp({ ...cfpFixture, games: [] }, {}, 2026), false);
  assert.equal(showCfp(cfpFixture, {}, 2025), false);
});

test("CFP records separate prospective and retrospective picks and preserve market-only stripping", () => {
  assert.deepEqual(cfpRecord(cfpFixture.games, "spread"), { win: 1, loss: 0, push: 0 });
  assert.deepEqual(cfpRecordByProvenance(cfpFixture.games, "spread", "retrospective"), { win: 1, loss: 0, push: 0 });
  assert.deepEqual(cfpRecordByProvenance(cfpFixture.games, "spread", "prospective"), { win: 0, loss: 0, push: 0 });
  assert.deepEqual(cfpRecordByProvenance(cfpFixture.games, "total", "retrospective"), { win: 0, loss: 1, push: 0 });
  const mixedGames = cfpFixture.games.map((game) => game.gameId === 1004
    ? { ...game, homePoints: 24, awayPoints: 14, spreadResult: "loss" as const, totalResult: "push" as const }
    : game);
  assert.deepEqual(cfpRecord(mixedGames, "spread"), { win: 1, loss: 1, push: 0 });
  assert.deepEqual(cfpRecord(mixedGames, "total"), { win: 0, loss: 1, push: 1 });
  const unlined = cfpGameView(cfpFixture.games[2], cfpFixture, "predictions");
  assert.equal(unlined.publicationMode, "predictions");
  if (unlined.publicationMode === "predictions") {
    assert.equal(unlined.predictedSpread, 8);
    assert.equal(unlined.spreadLean, null);
  }
  const market = cfpGameView(cfpFixture.games[0], cfpFixture, "market");
  assert.equal("predictedSpread" in market, false);
  assert.equal(market.spreadResult, null);
});

test("projectedScores and winner disagreement preserve full floating-point precision", () => {
  const scores = projectedScores(1.8379339497858016, 56.47400625254429);
  assert.ok(scores);
  assert.ok(Math.abs(scores.home - 29.155970101165046) < 1e-12);
  assert.ok(Math.abs(scores.away - 27.318036151379244) < 1e-12);
  assert.equal(projectedScores(null, 50), null);
  // Small positive margin still picks home even though rounded display might be 0.0
  assert.equal(predictedWinner({ predictedSpread: 0.04 }), "home");
  assert.equal(marketFavorite({ homeTeamSpreadLine: 1.5 }), "away");
  assert.equal(outrightDisagreement({ predictedSpread: 0.04, homeTeamSpreadLine: 1.5 }), true);
  assert.equal(outrightDisagreement({ predictedSpread: 13.2, homeTeamSpreadLine: -10.0 }), false);
  assert.equal(outrightDisagreement({ predictedSpread: 0, homeTeamSpreadLine: -3.5 }), false);
});

test("zero-edge leans resolve to away and under to match Python pick_direction", () => {
  const zeroEdgeGame = {
    ...cfpFixture.games[0],
    predictedSpread: 3.5,
    homeTeamSpreadLine: -3.5,
    predictedTotal: 48.0,
    totalLine: 48.0,
  };
  const view = cfpGameView(zeroEdgeGame, cfpFixture, "predictions");
  assert.equal(view.publicationMode, "predictions");
  if (view.publicationMode === "predictions") {
    assert.equal(view.spreadLean, "away");
    assert.equal(view.edgeSpread, 0);
    assert.equal(view.totalLean, "under");
    assert.equal(view.edgeTotal, 0);
  }
});

test("verifyWeek15Ratings strictly accepts only Week 15 snapshots and fails closed otherwise", () => {
  const verified = verifyWeek15Ratings([
    { team: "Georgia", week: 15, cutoffUtc: "2026-12-06T23:20:56Z", overallRating: 1.78, offenseRating: 2.0, defenseRating: 1.57 },
    { team: "BYU", week: 15, cutoffUtc: "2026-12-06T23:20:56Z", overallRating: 1.03, offenseRating: 0.94, defenseRating: 1.15 },
  ]);
  assert.ok(verified);
  assert.equal(verified.Georgia.overallRank, 1);
  assert.equal(verified.Georgia.defenseRank, 1);
  assert.equal(verified.BYU.overallRank, 2);
  // Reject non-Week-15 or mixed snapshots
  assert.equal(verifyWeek15Ratings([]), null);
  assert.equal(verifyWeek15Ratings([
    { team: "Georgia", week: 14, cutoffUtc: "2026-12-01T00:00:00Z", overallRating: 1.78, offenseRating: 2.0, defenseRating: 1.57 },
  ]), null);
  assert.equal(verifyWeek15Ratings([
    { team: "Georgia", week: 15, cutoffUtc: "2026-12-06T23:20:56Z", overallRating: 1.78, offenseRating: 2.0, defenseRating: 1.57 },
    { team: "BYU", week: 14, cutoffUtc: "2026-12-01T00:00:00Z", overallRating: 1.03, offenseRating: 0.94, defenseRating: 1.15 },
  ]), null);
});

test("teamBracketPath stops at elimination and distinguishes completed vs potential paths", () => {
  // Oregon won R1 (28-17 over Alabama) -> R1 completed, R1->QF completed edge, QF/SF/NCG potential future
  const oregonPath = teamBracketPath(cfpFixture.bracket, cfpFixture.games, "Oregon");
  assert.equal(oregonPath.eliminated, false);
  assert.deepEqual(oregonPath.completedSlotIds, ["r1-1"]);
  assert.deepEqual(oregonPath.completedEdgeKeys, ["r1-1->qf-1"]);
  assert.deepEqual(oregonPath.futureSlotIds, ["qf-1", "sf-1", "ncg"]);
  assert.deepEqual(oregonPath.futureEdgeKeys, ["qf-1->sf-1", "sf-1->ncg"]);
  assert.deepEqual(oregonPath.slotIds, ["r1-1", "qf-1", "sf-1", "ncg"]);

  // Alabama lost R1 -> stops at R1, zero downstream edges or slots
  const alabamaPath = teamBracketPath(cfpFixture.bracket, cfpFixture.games, "Alabama");
  assert.equal(alabamaPath.eliminated, true);
  assert.equal(alabamaPath.eliminatedRound, 1);
  assert.deepEqual(alabamaPath.completedSlotIds, ["r1-1"]);
  assert.deepEqual(alabamaPath.futureSlotIds, []);
  assert.deepEqual(alabamaPath.completedEdgeKeys, []);
  assert.deepEqual(alabamaPath.futureEdgeKeys, []);

  // Ohio State (bye) -> all slots/edges are potential future
  const byePath = teamBracketPath(cfpFixture.bracket, cfpFixture.games, "Ohio State");
  assert.equal(byePath.eliminated, false);
  assert.deepEqual(byePath.completedSlotIds, []);
  assert.deepEqual(byePath.futureSlotIds, ["qf-1", "sf-1", "ncg"]);
  assert.deepEqual(byePath.futureEdgeKeys, ["qf-1->sf-1", "sf-1->ncg"]);

  const prev = previousCfpResult(cfpFixture.games, "Oregon", 2);
  assert.equal(prev?.gameId, 1001);
});

test("sanitizeCfpProjection strips all forecast-derived fields in market mode", () => {
  const sanitized = sanitizeCfpProjection(cfpFixture, "market");
  for (const g of sanitized.games) {
    assert.equal(g.predictedSpread, null);
    assert.equal(g.predictedTotal, null);
    assert.equal(g.forecastAt, null);
    assert.equal(g.spreadResult, null);
    assert.equal(g.totalResult, null);
    assert.equal("retrospective" in g, false);
  }
  // Market lines and scores remain intact
  assert.equal(sanitized.games[0].homeTeamSpreadLine, -4);
  assert.equal(sanitized.games[0].homePoints, 28);
  // Predictions mode preserves forecasts
  assert.equal(sanitizeCfpProjection(cfpFixture, "predictions"), cfpFixture);
});
