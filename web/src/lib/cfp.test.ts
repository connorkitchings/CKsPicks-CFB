import test from "node:test";
import assert from "node:assert/strict";
import { cfpFixture } from "../test/fixtures/cfp.ts";
import { cfpGameView, cfpRecord, cfpRound, showCfp } from "./cfp.ts";

test("CFP defaults to the next upcoming round and allows explicit rounds", () => {
  const now = new Date("2026-12-20T12:00:00Z");
  assert.equal(cfpRound(cfpFixture.games, undefined, now), 2);
  assert.equal(cfpRound(cfpFixture.games, "1", now), 1);
  assert.equal(cfpRound(cfpFixture.games, "4", now), 4);
  assert.equal(cfpRound(cfpFixture.games, "invalid", now), 2);
});

test("CFP becomes the default only with a published slate and leaves explicit weeks accessible", () => {
  assert.equal(showCfp(cfpFixture, {}, 2026), true);
  assert.equal(showCfp(cfpFixture, { week: "15" }, 2026), false);
  assert.equal(showCfp(cfpFixture, { cfp: "1" }, 2026), true);
  assert.equal(showCfp({ ...cfpFixture, games: [] }, {}, 2026), false);
  assert.equal(showCfp(cfpFixture, {}, 2025), false);
});

test("CFP record counts only graded picks and retains missing forecasts and lines", () => {
  assert.deepEqual(cfpRecord(cfpFixture.games, "spread"), { win: 1, loss: 0, push: 0 });
  assert.deepEqual(cfpRecord(cfpFixture.games, "total"), { win: 0, loss: 1, push: 0 });
  const prediction = cfpGameView(cfpFixture.games[2], cfpFixture, "predictions");
  assert.equal(prediction.publicationMode, "predictions");
  if (prediction.publicationMode === "predictions") {
    assert.equal(prediction.predictedSpread, 8);
    assert.equal(prediction.spreadLean, null);
  }
  const market = cfpGameView(cfpFixture.games[0], cfpFixture, "market");
  assert.equal("predictedSpread" in market, false);
  assert.equal(market.spreadResult, null);
});
