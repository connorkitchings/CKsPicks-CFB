"""Disposable-PostgreSQL tests for the Step 1.4 Neon coverage adapters.

Applies the real migrations through ``DisposablePgCluster`` (socket-only, air-gapped), seeds
synthetic release and legacy rows whose outcome columns hold a unique sentinel, and proves
that identity-keyed presence equals the aggregate counts and that no sentinel value is ever
returned. Skipped only when PostgreSQL server binaries are missing; CI runs this module in
the dedicated database job with a zero-skip assertion.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import psycopg
import pytest

from cks_picks_cfb.season.archive import (
    DisposablePgCluster,
    PgBinaryNotFoundError,
    find_postgres_binaries,
)
from cks_picks_cfb.season.archive import coverage as cov
from cks_picks_cfb.season.archive import coverage_lake as cl
from cks_picks_cfb.season.archive import coverage_sources as src
from cks_picks_cfb.season.archive.inventory import open_readonly_postgres_connection
from scripts.ops import inventory_game_coverage as cli
from tests.test_season_archive_coverage import (
    publish_bundle,
    r2_reader,
    receipt_world,
)
from tests.test_season_archive_coverage_lake import FakeS3
from tests.test_season_archive_r2 import FakeR2Bucket

try:
    PG_BIN = find_postgres_binaries()
except PgBinaryNotFoundError:
    pytest.skip(
        "PostgreSQL server binaries (initdb, pg_ctl, postgres) not found",
        allow_module_level=True,
    )

SENTINEL = 987654
OWNER = "cks_owner"
HASH = "a" * 64
RELEASE = "preview-season-2026-" + "b" * 24
KICKOFF = {
    1: "2026-09-05T16:00:00+00",
    2: "2026-09-12T16:00:00+00",
    3: "2026-09-12T19:00:00+00",
    4: "2026-09-19T16:00:00+00",
}
# The synthetic bundle schedule: game -> (home, away). Game 2 is stored flipped in Neon.
TEAMS = {1: ("A", "B"), 2: ("C", "D"), 3: ("A", "C"), 4: ("B", "D")}


@pytest.fixture(scope="module")
def cluster():
    with DisposablePgCluster(pg_bin_dir=PG_BIN) as running:
        yield running


ROLE = {"preview": "cks_preview_pipeline", "production": "cks_prod_pipeline"}
LAKE_BUCKET = "lake-bucket"
WORLD = receipt_world(
    season=2026, week=5, run_id="run-freeze", environment="preview",
    frozen_at="2026-09-04T09:00:00+00:00", kickoff="2026-09-05T16:00:00+00:00",
    decision_ref="decision-1", model_id="v5-synthetic", game_ids=(1,),
)  # fmt: skip
RECEIPT_KEY = WORLD.uri
RECEIPT_BYTES = WORLD.objects[RECEIPT_KEY]
RECEIPT_SHA = WORLD.row.sha256


def url(cluster: DisposablePgCluster, dbname: str, user: str = OWNER) -> str:
    return cluster._make_conninfo(dbname, user=user)


def neon(cluster: DisposablePgCluster, dbname: str, environment: str):
    """Server-enforced read-only connection as the branch's restricted pipeline login."""
    return open_readonly_postgres_connection(url(cluster, dbname, ROLE[environment]))


def seed(cluster: DisposablePgCluster, dbname: str) -> None:
    with cluster.connect(dbname, user=OWNER, autocommit=True) as db:
        for game_id, (home, away) in TEAMS.items():
            if game_id == 2:
                home, away = away, home  # Neon records game 2 flipped
            db.execute(
                "INSERT INTO games (game_id, season, week, start_date, home_team, away_team)"
                " VALUES (%s, 2026, %s, %s, %s, %s)",
                (game_id, 0 if game_id == 1 else 1, KICKOFF[game_id], home, away),
            )
        for run_id, evidence in (("run-live", "live"), ("run-replay", "replay")):
            db.execute(
                "INSERT INTO prediction_runs (run_id, season, week, state, expected_games,"
                " predicted_games, lined_games, data_as_of, model_id, artifact_uri,"
                " artifact_sha256, evidence_class)"
                " VALUES (%s, 2026, 1, 'published', 3, 3, 0, %s, 'model-x', 'logical://x',"
                " %s, %s)",
                (run_id, "2026-09-10T00:00:00+00", HASH, evidence),
            )
            for game_id in (1, 2, 3):
                db.execute(
                    "INSERT INTO predictions (run_id, game_id, predicted_spread,"
                    " predicted_total, predicted_spread_std_dev, predicted_total_std_dev,"
                    " regime) VALUES (%s, %s, %s, 48.0, 17.8, 17.4, 'preseason')",
                    (run_id, game_id, 3.0 + game_id),
                )
        # Outcome columns carry the sentinel; game 2 has no points, game 3 only one side.
        db.execute(
            "INSERT INTO game_results (game_id, home_points, away_points) VALUES"
            f" (1, {SENTINEL}, {SENTINEL + 1}), (2, NULL, NULL), (3, 7, NULL)"
        )
        for game_id, target in ((1, "spread"), (1, "total"), (2, "spread")):
            db.execute(
                "INSERT INTO prediction_grades (run_id, game_id, target, side, result,"
                " profit_units, grading_version) VALUES"
                f" ('run-live', %s, %s, 'home', 'win', {SENTINEL}.0, 'g1')",
                (game_id, target),
            )
        for snapshot, game_id, captured, spread, total in (
            ("snap-1", 1, "2026-09-04T10:00:00+00", -3.0, None),
            ("snap-2", 2, "2026-09-13T10:00:00+00", None, 50.5),
        ):
            db.execute(
                "INSERT INTO market_snapshots (snapshot_id, game_id, captured_at, spread,"
                " total, policy_version) VALUES (%s, %s, %s, %s, %s, 'policy-a')",
                (snapshot, game_id, captured, spread, total),
            )
        db.execute(
            "INSERT INTO season_releases (release_id, environment, season,"
            " model_manifest_sha256, revision_manifest_sha256, workflow_version,"
            " grading_policy_sha256, code_sha, config_sha, run_manifest_uri,"
            " run_manifest_sha256, verification_uri, verification_sha256, active_week,"
            " status, projection_checks) VALUES (%s, 'preview', 2026, %s, %s, 'wf', %s,"
            " 'c', 'd', 'u1', %s, 'u2', %s, 1, 'staged', '{}'::jsonb)",
            (RELEASE, HASH, "c" * 64, "d" * 64, "e" * 64, "f" * 64),
        )
        for game_id in (1, 2, 3):
            home, away = TEAMS[game_id][::-1] if game_id == 2 else TEAMS[game_id]
            db.execute(
                "INSERT INTO season_release_games (release_id, game_id, season, week,"
                " start_date, home_team, away_team) VALUES (%s, %s, 2026, 1, %s, %s, %s)",
                (RELEASE, game_id, KICKOFF[game_id], home, away),
            )
            db.execute(
                "INSERT INTO season_release_predictions (release_id, run_id, game_id,"
                " predicted_spread, predicted_total, predicted_spread_std_dev,"
                " predicted_total_std_dev, regime)"
                " VALUES (%s, 'run-live', %s, %s, 48.0, 17.8, 17.4, 'preseason')",
                (RELEASE, game_id, 3.0 + game_id),
            )
        db.execute(
            "INSERT INTO season_release_game_results (release_id, game_id, home_points,"
            f" away_points) VALUES (%s, 1, {SENTINEL}, {SENTINEL + 1}), (%s, 2, NULL, NULL)",
            (RELEASE, RELEASE),
        )
        db.execute(
            "INSERT INTO season_release_prediction_grades (release_id, run_id, game_id,"
            " target, side, result, profit_units, grading_version) VALUES"
            f" (%s, 'run-live', 1, 'spread', 'home', 'loss', {SENTINEL}.0, 'g1')",
            (RELEASE,),
        )
        db.execute(
            "INSERT INTO season_release_market_snapshots (release_id, snapshot_id, game_id,"
            " captured_at, spread, total, policy_version) VALUES"
            " (%s, 'rsnap-1', 1, '2026-09-04T10:00:00+00', -3.0, 49.5, 'policy-a')",
            (RELEASE,),
        )
        # A frozen live V5 run with retained freeze evidence for the prospective record.
        db.execute(
            "INSERT INTO prediction_runs (run_id, season, week, state, expected_games,"
            " predicted_games, lined_games, data_as_of, model_id, rating_manifest_sha256,"
            " artifact_uri, artifact_sha256, evidence_class, frozen_at) VALUES"
            " ('run-freeze', 2026, 5, 'frozen', 1, 1, 0, '2026-09-04T00:00:00+00',"
            " 'v5-synthetic', %s, 'logical://y', %s, 'live', '2026-09-04T09:00:00+00')",
            (HASH, HASH),
        )
        db.execute(
            "INSERT INTO predictions (run_id, game_id, predicted_spread, predicted_total,"
            " predicted_spread_std_dev, predicted_total_std_dev, regime) VALUES"
            " ('run-freeze', 1, 2.0, 47.0, 17.8, 17.4, 'preseason')"
        )
        db.execute(
            "INSERT INTO ops.activation_history (environment, season, week, run_id, action)"
            " VALUES ('preview', 2026, 5, 'run-freeze', 'freeze')"
        )
        db.execute(
            "INSERT INTO prospective_week_records (season, week, run_id, freeze_receipt_uri,"
            " freeze_receipt_sha256, frozen_at, first_kickoff_utc, decision_ref) VALUES"
            " (2026, 5, 'run-freeze', %s, %s, '2026-09-04T09:00:00+00',"
            " %s, 'decision-1')",
            (RECEIPT_KEY, RECEIPT_SHA, KICKOFF[1]),
        )


@pytest.fixture
def seeded(cluster):
    names = [cluster.create_database("coverage") for _ in range(2)]
    seed(cluster, names[0])
    seed(cluster, names[1])
    try:
        yield {"preview": names[0], "production": names[1]}
    finally:
        for name in names:
            cluster.drop_database(name)


def synthetic_universe() -> cov.GameUniverse:
    rows = [
        {
            "season": 2026, "game_id": g, "week": 0 if g == 1 else 1, "home_team": h,
            "away_team": a, "population": "fbs_fbs", "neutral_site": False,
            "kickoff_utc": KICKOFF[g],
        }
        for g, (h, a) in TEAMS.items()
    ]  # fmt: skip
    return cov.build_game_universe([cov.ScheduleVersion("v1", rows)])


def no_sentinel(*objects) -> None:
    for obj in objects:
        assert str(SENTINEL) not in repr(obj)


def by_kind(entries, kind):
    return [e for e in entries if e.kind is kind]


def test_legacy_presence_equals_aggregate_counts_and_never_returns_values(
    cluster, seeded
) -> None:
    universe = synthetic_universe()
    with neon(cluster, seeded["production"], "production") as conn:
        entries, inspections, _ = src.neon_legacy_adapter(conn, "production", universe)
    assert all(i.complete for i in inspections)
    results = by_kind(entries, cov.EvidenceKind.RESULT)
    grades = by_kind(entries, cov.EvidenceKind.GRADE)
    # Both points required: only game 1 has a result; every graded row counts.
    assert [e.game_id for e in results] == [1] and results[0].result_present
    assert sorted(e.game_id for e in grades) == [1, 1, 2]
    with cluster.connect(seeded["preview"], user=OWNER) as owner:
        agg = owner.execute(
            "SELECT count(*) FILTER (WHERE home_points IS NOT NULL AND away_points IS NOT NULL)"
            " FROM game_results"
        ).fetchone()[0]
        graded = owner.execute(
            "SELECT count(*) FILTER (WHERE result IS NOT NULL) FROM prediction_grades"
        ).fetchone()[0]
    assert (agg, graded) == (len(results), len(grades))
    no_sentinel(entries, [e.to_dict() for e in entries])
    assert not any(
        k in e.to_dict() for e in entries for k in cov.OUTCOME_BEARING_COLUMNS
    )


def test_legacy_forecasts_map_status_orientation_and_digest(cluster, seeded) -> None:
    universe = synthetic_universe()
    with neon(cluster, seeded["production"], "production") as conn:
        production, _, _ = src.neon_legacy_adapter(conn, "production", universe)
    with neon(cluster, seeded["preview"], "preview") as conn:
        preview, _, _ = src.neon_legacy_adapter(conn, "preview", universe)
    forecasts = {
        (e.run_id, e.game_id): e for e in by_kind(production, cov.EvidenceKind.FORECAST)
    }
    assert forecasts[("run-live", 1)].status is cov.EvidenceStatus.ORIGINAL_PUBLISHED
    assert forecasts[("run-replay", 1)].status is cov.EvidenceStatus.RECONSTRUCTED
    assert {e.status for e in by_kind(preview, cov.EvidenceKind.FORECAST)} == {
        cov.EvidenceStatus.RECONSTRUCTED
    }
    # Game 2 is stored flipped: oriented back to the identity, its digest is the digest
    # of the negated margin, and the same run keeps one digest per game.
    flipped = forecasts[("run-live", 2)]
    assert flipped.orientation == "flipped"
    assert flipped.prediction_digest == src.prediction_digest(
        spread_mean=-5.0, total_mean=48.0, spread_sd=17.8, total_sd=17.4
    )
    assert forecasts[("run-live", 1)].orientation == "as_identity"


def test_legacy_markets_split_prekickoff_from_retrospective(cluster, seeded) -> None:
    with neon(cluster, seeded["preview"], "preview") as conn:
        entries, _, _ = src.neon_legacy_adapter(conn, "preview", synthetic_universe())
    markets = {
        (e.game_id, e.market_target): e.line_tag.value
        for e in by_kind(entries, cov.EvidenceKind.MARKET)
    }
    assert markets == {
        (1, "spread"): "retained_prekickoff",
        (2, "total"): "cfbd_retrospective",
    }


def test_release_adapter_filters_by_environment_and_reconciles(cluster, seeded) -> None:
    universe = synthetic_universe()
    with neon(cluster, seeded["preview"], "preview") as conn:
        entries, inspections, _ = src.neon_release_adapter(conn, "preview", universe)
    with neon(cluster, seeded["preview"], "production") as conn:
        other, other_inspections, _ = src.neon_release_adapter(
            conn, "production", universe
        )
    assert all(i.complete for i in inspections + other_inspections)
    assert other == []  # complete listing, nothing found: absence for this source only
    forecasts = by_kind(entries, cov.EvidenceKind.FORECAST)
    assert sorted(e.game_id for e in forecasts) == [1, 2, 3]
    assert {e.release_id for e in forecasts} == {RELEASE}
    assert [e.game_id for e in by_kind(entries, cov.EvidenceKind.RESULT)] == [1]
    assert [e.game_id for e in by_kind(entries, cov.EvidenceKind.GRADE)] == [1]
    assert {e.market_target for e in by_kind(entries, cov.EvidenceKind.MARKET)} == {
        "spread",
        "total",
    }
    assert next(e for e in forecasts if e.game_id == 2).orientation == "flipped"
    no_sentinel(entries, [e.to_dict() for e in entries])


def test_prospective_receipts_attach_to_the_runs_games_unverified(
    cluster, seeded
) -> None:
    with neon(cluster, seeded["preview"], "preview") as conn:
        entries, inspections, _ = src.neon_prospective_adapter(
            conn, "preview", synthetic_universe()
        )
    assert inspections[0].complete
    (receipt,) = entries
    assert receipt.game_id == 1 and receipt.artifact_role == cov.ROLE_FREEZE_RECEIPT
    # Without a lake reader the receipt is never fetched: nothing is verified or claimed.
    assert receipt.sha256 == RECEIPT_SHA and receipt.digest_verified is False
    assert receipt.class_c_blockers == ()


def receipt_entries(cluster, seeded, objects, deny=()):
    fake = FakeS3({(LAKE_BUCKET, k): v for k, v in objects.items()})
    reader = cl.LakeReader(fake, {"preview": LAKE_BUCKET}, cl.DenySet(deny))
    with neon(cluster, seeded["preview"], "preview") as conn:
        entries, _, _ = src.neon_prospective_adapter(
            conn, "preview", synthetic_universe(), lake=reader, lake_bucket=LAKE_BUCKET
        )
    return entries, fake


def test_receipt_artifact_and_manifest_verify_class_c_with_one_fetch_each(
    cluster, seeded
) -> None:
    (receipt,), fake = receipt_entries(cluster, seeded, WORLD.objects)
    assert receipt.digest_verified and receipt.class_c_blockers == ()
    assert receipt.status is cov.EvidenceStatus.ORIGINAL_PUBLISHED
    assert [c[2] for c in fake.gets()] == [
        RECEIPT_KEY,
        WORLD.artifact_key,
        WORLD.manifest_key,
    ]


def test_receipt_digest_mismatch_blocks_class_c_without_verifying(
    cluster, seeded
) -> None:
    (receipt,), _ = receipt_entries(
        cluster, seeded, WORLD.objects | {RECEIPT_KEY: RECEIPT_BYTES + b" "}
    )
    assert not receipt.digest_verified
    assert receipt.class_c_blockers == ("digest_mismatch",)


def test_game_missing_from_the_artifact_is_a_game_mismatch(cluster, seeded) -> None:
    with cluster.connect(seeded["preview"], user=OWNER, autocommit=True) as owner:
        owner.execute(
            "INSERT INTO predictions (run_id, game_id, predicted_spread, predicted_total,"
            " predicted_spread_std_dev, predicted_total_std_dev, regime) VALUES"
            " ('run-freeze', 2, 2.0, 47.0, 17.8, 17.4, 'preseason')"
        )
    entries, _ = receipt_entries(cluster, seeded, WORLD.objects)
    assert {e.game_id: e.class_c_blockers for e in entries} == {
        1: (),
        2: ("game_mismatch",),
    }


def test_registered_model_identity_is_compared_with_the_forecast_manifest(
    cluster, seeded
) -> None:
    manifest = json.dumps({"run_id": "run-freeze", "model_id": "v5-synthetic"}).encode()
    # A manifest whose bytes differ from the receipt-pinned digest is a definite blocker.
    (receipt,), _ = receipt_entries(
        cluster, seeded, WORLD.objects | {WORLD.manifest_key: manifest}
    )
    assert receipt.class_c_blockers == ("forecast_manifest_digest_mismatch",)


def test_held_artifact_leaves_the_receipt_not_verified_and_is_never_read(
    cluster, seeded
) -> None:
    (receipt,), fake = receipt_entries(
        cluster, seeded, WORLD.objects, deny=[WORLD.artifact_key]
    )
    assert receipt.status is cov.EvidenceStatus.NOT_VERIFIED
    assert receipt.reason == "prediction_artifact_lake_object_held"
    assert not receipt.digest_verified and receipt.class_c_blockers == ()
    assert WORLD.artifact_key not in [c[2] for c in fake.gets()]


def test_held_or_unreachable_receipt_is_not_verified_and_never_read(
    cluster, seeded
) -> None:
    (receipt,), fake = receipt_entries(
        cluster, seeded, WORLD.objects, deny=[RECEIPT_KEY]
    )
    assert receipt.status is cov.EvidenceStatus.NOT_VERIFIED
    assert receipt.reason == "lake_object_held" and not receipt.digest_verified
    assert receipt.class_c_blockers == () and fake.gets() == []
    (receipt,), _ = receipt_entries(cluster, seeded, {})  # object not in the bucket
    assert receipt.status is cov.EvidenceStatus.NOT_VERIFIED
    assert receipt.reason == "lake_object_absent"


def test_source_captures_come_from_an_allowlisted_query_after_identity(
    cluster, seeded
) -> None:
    db = seeded["preview"]
    with cluster.connect(db, user=OWNER, autocommit=True) as owner:
        for cid, provider, state in (
            ("c-reg", "the_odds_api", "registered"),
            ("c-staged", "cfbd", "staged"),
            ("c-other", "cfbd", "registered"),
        ):
            owner.execute(
                "INSERT INTO catalog.source_captures (capture_id, provider, entity,"
                " captured_at, request, content_sha, uri, row_count, state, object_sha)"
                " VALUES (%s, %s, 'lines', '2026-09-04T10:00:00+00', '{}'::jsonb, %s,"
                " 'u', 1, %s, %s)",
                (cid, provider, "a" * 64, state, "a" * 64),
            )
    with neon(cluster, db, "preview") as conn:
        index = src.catalog_source_captures(
            conn, "preview", ["c-reg", "c-staged", "nope"]
        )
        empty = src.catalog_source_captures(conn, "preview", [])
        with pytest.raises(src.CoverageSourceError, match="^neon_identity_wrong_role$"):
            src.catalog_source_captures(conn, "production", ["c-reg"])
    assert index.complete and index.reason is None
    assert {k: (v.provider, v.entity, v.state) for k, v in index.captures.items()} == {
        "c-reg": ("the_odds_api", "lines", "registered"),
        "c-staged": ("cfbd", "lines", "staged"),
    }
    assert index.captures["c-reg"].captured_at == datetime(
        2026, 9, 4, 10, tzinfo=timezone.utc
    )
    assert empty == src.CaptureIndex({}, True)


def test_source_capture_query_failure_is_incomplete_not_empty(cluster) -> None:
    name = cluster.create_database("coverage")
    try:
        seed_roles_only = cluster.connect(name, user=OWNER, autocommit=True)
        with seed_roles_only as owner:
            owner.execute("ALTER TABLE catalog.source_captures RENAME TO sc_gone")
        with neon(cluster, name, "preview") as conn:
            index = src.catalog_source_captures(conn, "preview", ["c-1"])
    finally:
        cluster.drop_database(name)
    assert not index.complete and index.reason == "source_captures_query_failed"
    assert index.captures == {}


def test_release_pins_and_cutoff_come_from_the_bundle_with_the_same_manifest_digest(
    cluster, seeded, tmp_path: Path
) -> None:
    bucket = FakeR2Bucket()
    publish_bundle(tmp_path, bucket)
    reader = r2_reader(bucket)
    loaded = src.load_bundles(reader, src.list_bundle_ids(reader)).bundles[0]
    matching = dataclasses.replace(
        loaded,
        manifest=dataclasses.replace(
            loaded.manifest,
            revision_manifest_sha256="c" * 64,
            model_manifest_sha256=HASH,
        ),
        revision_pins=(src.PinRef("a", "lake/a", hashlib.sha256(b"a").hexdigest()),),
        model_pins=(),
        pre_week_cutoffs={"1": "2026-09-12T10:00:00Z"},
    )
    unrelated = dataclasses.replace(
        matching,
        manifest=dataclasses.replace(
            matching.manifest, revision_manifest_sha256="d" * 64
        ),
    )
    fake = FakeS3({(LAKE_BUCKET, "lake/a"): b"a"})
    lake = cl.LakeReader(fake, {"preview": LAKE_BUCKET}, cl.DenySet())

    def run(bundle):
        with neon(cluster, seeded["preview"], "preview") as conn:
            return src.neon_release_adapter(
                conn,
                "preview",
                synthetic_universe(),
                bundles=src.BundleSet((bundle,), 0),
                lake=lake,
                lake_bucket=LAKE_BUCKET,
            ).entries

    entries = run(matching)
    forecasts = by_kind(entries, cov.EvidenceKind.FORECAST)
    assert {e.cutoff_at for e in forecasts} == {"2026-09-12T10:00:00Z"}
    assert all(e.created_at for e in forecasts)
    pins = by_kind(entries, cov.EvidenceKind.SOURCE)
    assert {(e.artifact_role, e.release_id) for e in pins} == {
        (cov.ROLE_REVISION_PIN, RELEASE),
        (cov.ROLE_MODEL_DIGEST, RELEASE),
    }
    assert all(e.digest_verified and e.class_b_blockers == () for e in pins)
    # A release whose manifest digests match no bundle claims neither cutoff nor pins.
    entries = run(
        dataclasses.replace(
            unrelated,
            manifest=dataclasses.replace(
                unrelated.manifest, model_manifest_sha256="e" * 64
            ),
        )
    )
    assert {e.cutoff_at for e in by_kind(entries, cov.EvidenceKind.FORECAST)} == {None}
    assert by_kind(entries, cov.EvidenceKind.SOURCE) == []


def test_read_only_connection_refuses_writes(cluster, seeded) -> None:
    with neon(cluster, seeded["preview"], "preview") as conn:
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            conn.execute("DELETE FROM game_results")
        conn.rollback()
    with cluster.connect(seeded["preview"], user=OWNER) as owner:
        assert owner.execute("SELECT count(*) FROM game_results").fetchone()[0] == 3


def test_identity_accepts_only_the_branch_pipeline_role_read_only(
    cluster, seeded
) -> None:
    for environment in ("preview", "production"):
        with neon(cluster, seeded[environment], environment) as conn:
            src.assert_neon_identity(conn, environment)


def test_identity_refuses_the_wrong_current_user(cluster, seeded) -> None:
    db = seeded["preview"]
    with open_readonly_postgres_connection(url(cluster, db, OWNER)) as owner:
        with pytest.raises(src.CoverageSourceError, match="^neon_identity_wrong_role$"):
            src.assert_neon_identity(owner, "preview")
    # Production branch role on a Preview label (and the reverse) is also refused.
    with neon(cluster, db, "production") as conn:
        with pytest.raises(src.CoverageSourceError, match="^neon_identity_wrong_role$"):
            src.assert_neon_identity(conn, "preview")
        with pytest.raises(src.CoverageSourceError, match="^neon_identity_wrong_role$"):
            src.assert_neon_identity(conn, "nonexistent")
    # A role switched in the session is not the login role either.
    with neon(cluster, db, "production") as conn:
        conn.execute("SET ROLE cks_pipeline")
        with pytest.raises(src.CoverageSourceError, match="^neon_identity_wrong_role$"):
            src.assert_neon_identity(conn, "production")


def test_identity_refuses_sessions_that_are_not_read_only(cluster, seeded) -> None:
    db = seeded["preview"]
    with cluster.connect(db, user=ROLE["preview"]) as writable:
        with pytest.raises(src.CoverageSourceError, match="^neon_not_read_only$"):
            src.assert_neon_identity(writable, "preview")
    with cluster.connect(db, user=ROLE["preview"], read_only=True) as conn:
        conn.read_only = None  # server says read-only, the client never asked for it
        with pytest.raises(
            src.CoverageSourceError, match="^neon_connection_not_read_only$"
        ):
            src.assert_neon_identity(conn, "preview")


def test_identity_failure_is_the_first_statement_and_the_inspection_reason(
    cluster, seeded
) -> None:
    universe = synthetic_universe()
    statements: list[str] = []
    with cluster.connect(seeded["preview"], user=OWNER) as writable:
        original = writable.cursor

        class Spy:
            def __init__(self, cur) -> None:
                self.cur = cur

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return self.cur.__exit__(*exc)

            def execute(self, query, *args, **kws):
                statements.append(str(query))
                return self.cur.execute(query, *args, **kws)

            def __getattr__(self, name):
                return getattr(self.cur, name)

        writable.cursor = lambda *a, **kw: Spy(original(*a, **kw))
        for adapter in (
            src.neon_legacy_adapter,
            src.neon_release_adapter,
            src.neon_prospective_adapter,
        ):
            entries, inspections, _ = adapter(writable, "preview", universe)
            assert entries == []
            assert {i.reason for i in inspections} == {"neon_identity_wrong_role"}
    # Nothing but the identity probe (and its read-only check) ever ran.
    assert all("session_user" in q or "current_setting" in q for q in statements), (
        statements
    )


def test_catalog_refs_come_from_an_allowlisted_validated_silver_query(
    cluster, seeded
) -> None:
    db = seeded["preview"]
    with cluster.connect(db, user=OWNER, autocommit=True) as owner:
        for version, dataset, state, seasons in (
            ("v-games", "games", "validated", [2024, 2025]),
            ("v-fbs", "fbs_involved_games", "validated", [2025]),
            ("v-staged", "games", "staged", [2025]),
            ("v-other", "teams", "validated", [2025]),
        ):
            owner.execute(
                "INSERT INTO catalog.dataset_versions (version_id, dataset, tier,"
                " schema_version, content_sha, uri, manifest_uri, row_count, partitions,"
                " as_of, state) VALUES (%s, %s, 'silver', 's1', %s, %s, 'm', 1,"
                " %s::jsonb, '2026-01-01T00:00:00+00', %s)",
                (
                    version,
                    dataset,
                    "a" * 64,
                    f"lake/silver/dataset={dataset}/version={version}/data.parquet",
                    json.dumps({"seasons": seasons}),
                    state,
                ),
            )
    with neon(cluster, db, "preview") as conn:
        refs, complete, reason = src.catalog_dataset_refs(conn, "preview")
        with pytest.raises(src.CoverageSourceError, match="^neon_identity_wrong_role$"):
            src.catalog_dataset_refs(conn, "production")
    assert complete and reason is None
    assert sorted((r.dataset, r.version_id, r.seasons) for r in refs) == [
        ("fbs_involved_games", "v-fbs", (2025,)),
        ("games", "v-games", (2024, 2025)),
    ]
    fake = FakeS3(
        {(LAKE_BUCKET, next(r.uri for r in refs if r.dataset == "games")): b"x"}
    )
    reader = cl.LakeReader(fake, {"preview": LAKE_BUCKET}, cl.DenySet())
    with neon(cluster, db, "preview") as conn:
        resolved = src.resolve_lake_refs(
            conn, "preview", reader, LAKE_BUCKET, [2025, 2023], datasets=("games",)
        )
    assert set(resolved.refs) == {("games", 2025)}
    # 2023 is in no catalog ref but the bucket holds the dataset: not absent.
    assert resolved.unresolved == {("games", 2023): "catalog_ref_unresolvable"}
    assert not resolved.absent


def test_writable_connection_is_refused_by_every_adapter(cluster, seeded) -> None:
    universe = synthetic_universe()
    with cluster.connect(seeded["preview"], user=ROLE["preview"]) as writable:
        for adapter in (
            src.neon_legacy_adapter,
            src.neon_release_adapter,
            src.neon_prospective_adapter,
        ):
            entries, inspections, _ = adapter(writable, "preview", universe)
            assert entries == []
            assert all(
                not i.complete and i.reason == "neon_not_read_only" for i in inspections
            )


def test_missing_table_is_not_verified_and_connection_stays_usable(cluster) -> None:
    dbname = cluster.create_database("coverage_missing")
    try:
        with cluster.connect(dbname, user=OWNER, autocommit=True) as owner:
            owner.execute("DROP TABLE prospective_week_records")
        with neon(cluster, dbname, "preview") as conn:
            _, inspections, _ = src.neon_prospective_adapter(
                conn, "preview", synthetic_universe()
            )
            assert not inspections[0].complete
            assert conn.execute("SELECT 1").fetchone() == (1,)
    finally:
        cluster.drop_database(dbname)


def test_cli_live_path_with_disposable_branches_and_fake_r2(
    cluster, seeded, tmp_path: Path, monkeypatch, capsys
) -> None:
    bucket = FakeR2Bucket()
    publish_bundle(tmp_path, bucket)
    monkeypatch.setenv(cli.SCOPE_ENV_VAR, cli.LIVE_SCOPE)
    monkeypatch.setattr(cli, "make_archive_reader", lambda: r2_reader(bucket))

    @contextlib.contextmanager
    def disposable(environment: str):
        with neon(cluster, seeded[environment], environment) as conn:
            yield conn

    monkeypatch.setattr(cli, "open_neon_connection", disposable)
    for name in ("CFB_R2_BUCKET", "CFB_R2_PREVIEW_BUCKET", "CFB_R2_SOURCE_BUCKET"):
        monkeypatch.setenv(name, "lake-bucket")
    monkeypatch.setattr(
        cli,
        "make_held_key_client",
        lambda: cl.LakeReader(FakeS3({}), {"production": "lake-bucket"}, cl.DenySet()),
    )
    out = tmp_path / "out"
    assert cli.main(["--confirm-read-only-live", "--out-dir", str(out)]) == 0
    text = (out / cli.INVENTORY_NAME).read_text()
    cov.assert_outcome_blind_json(text)
    assert (
        str(SENTINEL) not in text
        and str(SENTINEL) not in (out / cli.REPORT_NAME).read_text()
    )
    document = json.loads(text)
    inspections = {(i["source_id"], i["category"]): i for i in document["inspections"]}
    for source in (
        "neon_release_preview", "neon_release_production", "neon_legacy_preview",
        "neon_legacy_production", "neon_prospective_preview", "neon_prospective_production",
    ):  # fmt: skip
        assert any(k[0] == source and v["complete"] for k, v in inspections.items())
    game = next(g for g in document["games"] if g["identity"]["game_id"] == 1)
    sources = {f["source_id"] for f in game["forecasts"]}
    assert {
        "release_archive",
        "neon_legacy_production",
        "neon_release_preview",
    } <= sources
    assert game["publication_evidence"] is True
    assert game["results"] and all(r["result_present"] for r in game["results"])
    assert document["orphan_evidence"]["count"] == 0
    assert "MISSING" not in {
        v for g in document["games"] for v in g["category_summary"].values()
    }  # the unmounted data root keeps absence unverified
    capsys.readouterr()
