import assert from "node:assert/strict";
import { test } from "node:test";
import {
  rankRawSnapshots,
  snapshotAdjustedRows,
  snapshotPossessionRows,
  snapshotStatRows,
  withGameEpa,
  type EpaSnapshotRow,
  type TeamGameStatsWithoutEpa,
} from "./epa-source.ts";

const snapshot = (team: string, overrides: Partial<EpaSnapshotRow> = {}): EpaSnapshotRow => ({
  asOfWeek: 4, team, role: "offense", metric: "epa_per_play", denominator: 200, raw: 0.1,
  venueCorrection: 0.01, opponentAdjustment: 0.02, adjusted: 0.07, adjustedRank: 3, cohortSize: 134,
  games: 3, incompletePossessions: 2, ...overrides,
});
/** A raw-only metric, or any metric before week 3: every adjustment column is null. */
const unadjusted = { venueCorrection: null, opponentAdjustment: null, adjusted: null, adjustedRank: null, cohortSize: null };

const ranks = (rows: EpaSnapshotRow[]) => Object.fromEntries(rankRawSnapshots(rows).map((r) => [r.team, [r.rank, r.rankCohort, r.tied]]));

test("raw offense ranks higher-is-better and ties share the minimum rank", () => {
  const rows = [snapshot("A", { raw: 0.1 }), snapshot("B", { raw: 0.3 }), snapshot("C", { raw: 0.1 }), snapshot("D", { raw: -0.2 })];
  assert.deepEqual(ranks(rows), { A: [2, 4, true], B: [1, 4, false], C: [2, 4, true], D: [4, 4, false] });
});

test("raw defense ranks the lowest value allowed first", () => {
  const rows = [snapshot("A", { role: "defense", raw: 0.2 }), snapshot("B", { role: "defense", raw: -0.1 })];
  assert.deepEqual(ranks(rows), { A: [2, 2, false], B: [1, 2, false] });
});

test("a null raw value (zero denominator) is unranked and left out of the cohort", () => {
  const rows = [snapshot("A", { raw: null, denominator: 0 }), snapshot("B")];
  assert.deepEqual(ranks(rows), { A: [null, null, false], B: [1, 1, false] });
});

test("cohorts do not mix roles, metrics or windows", () => {
  const rows = [snapshot("A"), snapshot("B", { role: "defense" }), snapshot("C", { metric: "epa_pass" }), snapshot("D", { asOfWeek: 3 })];
  assert.deepEqual(rankRawSnapshots(rows).map((r) => r.rankCohort), [1, 1, 1, 1]);
});

test("season stat rows carry the raw value and denominator under the snapshot metric id", () => {
  const [row] = snapshotStatRows([snapshot("A", { metric: "early_down_epa", ...unadjusted })], 2026);
  assert.deepEqual(row, {
    season: 2026, asOfWeek: 4, team: "A", role: "offense", metric: "early_down_epa",
    value: 0.1, n: 200, games: 3, rank: 1, cohortSize: 1,
  });
});

test("adjusted rows come from adjusted EPA/play only", () => {
  const rows = [
    snapshot("A"),
    snapshot("B", { metric: "epa_per_possession" }),
    snapshot("C", { metric: "epa_pass", ...unadjusted }),
    snapshot("D", { asOfWeek: 2, ...unadjusted }),
  ];
  assert.deepEqual(snapshotAdjustedRows(rows), [{
    asOfWeek: 4, team: "A", role: "offense", rawEpaPerPlay: 0.1, venueCorrection: 0.01, opponentAdjustment: 0.02,
    adjustedEpaPerPlay: 0.07, epaN: 200, games: 3, adjustedRank: 3, cohortSize: 134,
  }]);
});

test("possession rows keep an unadjusted window as null adjusted values with their coverage", () => {
  const [row] = snapshotPossessionRows([
    snapshot("A", { asOfWeek: 2, metric: "epa_per_possession", denominator: 22, ...unadjusted }),
    snapshot("A"),
  ]);
  assert.deepEqual(row, {
    asOfWeek: 2, team: "A", role: "offense", measurementId: "epa_per_possession", rawValue: 0.1,
    adjustedValue: null, opponentAdjustment: null, adjustedRank: null, cohortSize: null,
    primaryExposure: 22, games: 3, incompletePossessions: 2,
  });
});

const gameRow: TeamGameStatsWithoutEpa = {
  week: 1, gameId: 10, team: "A", opponent: "B", site: "home", pointsFor: 21, pointsAgainst: 14,
  offPlays: 70, offSuccessN: 70, offSuccessSum: 30, defPlays: 65, defSuccessN: 65, defSuccessSum: 25,
};
const gameEpa = { gameId: 10, team: "A", offRetainedPlays: 60, offEpaSum: 6, defRetainedPlays: 55, defEpaSum: -2 };

test("game rows take EPA sums over retained plays from team_game_epa", () => {
  assert.deepEqual(withGameEpa([gameRow], [gameEpa]), [{ ...gameRow, offEpaN: 60, offEpaSum: 6, defEpaN: 55, defEpaSum: -2 }]);
});

test("a team_game_epa key set differing from team_game_stats is an error", () => {
  for (const epa of [[], [{ ...gameEpa, team: "B" }], [gameEpa, { ...gameEpa, team: "B" }], [gameEpa, gameEpa]]) {
    assert.throws(() => withGameEpa([gameRow], epa), /keys differ/);
  }
});
