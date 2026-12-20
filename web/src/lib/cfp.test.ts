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

test("teamBracketPath traces from entry slot through championship and previousCfpResult finds R1 win", () => {
  const path = teamBracketPath(cfpFixture.bracket, cfpFixture.games, "Oregon");
  assert.deepEqual(path.slotIds, ["r1-1", "qf-1", "sf-1", "ncg"]);
  assert.deepEqual(path.edgeKeys, ["r1-1->qf-1", "qf-1->sf-1", "sf-1->ncg"]);
  const byePath = teamBracketPath(cfpFixture.bracket, cfpFixture.games, "Ohio State");
  assert.deepEqual(byePath.slotIds, ["qf-1", "sf-1", "ncg"]);
  const prev = previousCfpResult(cfpFixture.games, "Oregon", 2);
  assert.equal(prev?.gameId, 1001);
});
