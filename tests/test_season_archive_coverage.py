"""Offline tests for the Step 1.4 coverage source adapters and CLI (no network, no database).

Uses ``FakeR2Bucket``/``FakeR2Client``, synthetic parquet/CSV files and unique sentinel
numbers in outcome columns: no returned object, exception, document or report may ever
contain a sentinel.
"""

from __future__ import annotations

import hashlib
import io
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest

from cks_picks_cfb.season.archive import (
    CANONICAL_ARCHIVE_PREFIX,
    LocalArchiveStore,
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
    create_prepared_archive,
)
from cks_picks_cfb.season.archive import coverage as cov
from cks_picks_cfb.season.archive import coverage_sources as src
from cks_picks_cfb.season.archive.serving_exports import MANIFEST_SCHEMA
from scripts.ops import inventory_game_coverage as cli
from tests.coverage_fixtures import schedule_row
from tests.season_archive_fixtures import write_synthetic_prepared_run
from tests.test_season_archive_r2 import (
    FakeR2Bucket,
    FakeR2Client,
    _make_pair_configs,
)

REPO = Path(__file__).resolve().parents[1]
SENTINEL = 987654321
SENTINEL_TEXT = str(SENTINEL)
Cat, Status = cov.Category, cov.EvidenceStatus


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parquet(frame: pd.DataFrame) -> bytes:
    buffer = io.BytesIO()
    frame.to_parquet(buffer, index=False)
    return buffer.getvalue()


def finals_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "season": [2026, 2026, 2026, 2026],
            "game_id": [1, 2, 3, 4],
            "home_points": pd.array([SENTINEL, None, 7, SENTINEL + 1], dtype="Int64"),
            "away_points": pd.array(
                [SENTINEL + 2, 3, None, SENTINEL + 3], dtype="Int64"
            ),
        }
    )


def universe_of(*rows: dict[str, Any]) -> cov.GameUniverse:
    return cov.build_game_universe([cov.ScheduleVersion("v1", list(rows))])


UNIVERSE = universe_of(
    schedule_row((2026, 1), 3, "Alpha", "Bravo"),
    schedule_row((2026, 2), 3, "Charlie", "Delta"),
    schedule_row((2026, 3), 4, "Echo", "Foxtrot", "fbs_fcs"),
    schedule_row((2026, 4), 4, "Hotel", "India"),
)


def assert_no_sentinel(*objects: Any) -> None:
    for obj in objects:
        assert SENTINEL_TEXT not in repr(obj)
        assert str(SENTINEL + 1) not in repr(obj)


# ------------------------------------------------------------------ restricted parquet reader


def test_presence_reduces_outcome_columns_to_flags_and_never_leaks_values() -> None:
    payload = parquet(finals_frame())
    flags = src.outcome_presence(
        payload, expected_sha256=sha(payload), dataset="finals"
    )
    # Game 2 lacks home points and game 3 lacks away points: both columns are required.
    assert flags == {1: True, 2: False, 3: False, 4: True}
    assert_no_sentinel(flags)


def test_presence_any_graded_row_counts_for_the_game() -> None:
    frame = pd.DataFrame(
        {
            "game_id": [1, 1, 2],
            "target": ["spread", "total", "spread"],
            "result": pd.array(["x", None, None], dtype="string"),
        }
    )
    payload = parquet(frame)
    flags = src.outcome_presence(
        payload, expected_sha256=sha(payload), dataset="grades"
    )
    assert flags == {1: True, 2: False}


def test_footer_null_count_disagreement_is_a_reason_code(monkeypatch) -> None:
    payload = parquet(finals_frame())
    monkeypatch.setattr(src, "_footer_null_count", lambda pf, column: 99)
    with pytest.raises(src.CoverageSourceError, match="^footer_null_count_mismatch$"):
        src.outcome_presence(payload, expected_sha256=sha(payload), dataset="finals")


def test_hash_mismatch_is_refused_before_parsing() -> None:
    payload = parquet(finals_frame())
    with pytest.raises(src.CoverageSourceError, match="^digest_mismatch$"):
        src.outcome_presence(payload, expected_sha256="0" * 64, dataset="finals")
    with pytest.raises(src.CoverageSourceError, match="^expected_digest_invalid$"):
        src.read_identity_frame(
            payload, expected_sha256="nope", dataset="finals", columns=("game_id",)
        )


def test_corrupt_parquet_error_carries_no_context_or_content() -> None:
    junk = b"PAR1" + SENTINEL_TEXT.encode() * 4 + b"PAR1"
    with pytest.raises(src.CoverageSourceError) as info:
        src.outcome_presence(junk, expected_sha256=sha(junk), dataset="finals")
    assert str(info.value) == "parquet_unreadable"
    assert info.value.__context__ is None and info.value.__cause__ is None
    assert_no_sentinel(info.value, str(info.value))


@pytest.mark.parametrize(
    ("dataset", "column"),
    [
        ("finals", "home_points"),
        ("games", "away_points"),
        ("grades", "result"),
        ("grades", "profit_units"),
        ("games", "spread_result"),
    ],
)
def test_outcome_column_can_never_be_requested_as_a_value(dataset, column) -> None:
    payload = parquet(finals_frame())
    with pytest.raises(cov.ForbiddenReadError):
        src.read_identity_frame(
            payload, expected_sha256=sha(payload), dataset=dataset, columns=(column,)
        )
    with pytest.raises(cov.ForbiddenReadError):
        src.read_identity_frame(
            payload, expected_sha256=sha(payload), dataset=dataset, optional=(column,)
        )


def test_unlisted_columns_unknown_datasets_and_presence_datasets_are_refused() -> None:
    payload = parquet(finals_frame())
    digest = sha(payload)
    with pytest.raises(cov.ForbiddenReadError):
        src.read_identity_frame(
            payload, expected_sha256=digest, dataset="finals", columns=("week",)
        )
    with pytest.raises(cov.ForbiddenReadError):
        src.read_identity_frame(
            payload, expected_sha256=digest, dataset="mystery", columns=("game_id",)
        )
    with pytest.raises(cov.ForbiddenReadError):
        src.outcome_presence(payload, expected_sha256=digest, dataset="schedule")


def test_identity_read_returns_only_requested_identity_columns() -> None:
    payload = parquet(finals_frame())
    frame = src.read_identity_frame(
        payload,
        expected_sha256=sha(payload),
        dataset="finals",
        columns=("season", "game_id"),
    )
    assert list(frame.columns) == ["season", "game_id"]
    assert_no_sentinel(frame.to_dict("records"))


def test_sql_builders_refuse_outcome_columns_and_unlisted_tables() -> None:
    for table, column in (
        ("game_results", "home_points"),
        ("prediction_grades", "result"),
        ("prediction_grades", "profit_units"),
        ("games", "home_points"),
        ("season_release_game_results", "away_points"),
        ("secret_table", "game_id"),
    ):
        with pytest.raises(cov.ForbiddenReadError):
            src._col(table, column)
    with pytest.raises(cov.ForbiddenReadError):
        src._presence("games", ("home_points",))
    with pytest.raises(cov.ForbiddenReadError):
        src._presence("game_results", ("scored_at",))
    assert src._presence("game_results", ("home_points", "away_points"))


def test_prediction_digest_normalizes_orientation_and_ignores_administrative_fields() -> (
    None
):
    kwargs = dict(spread_mean=7.0, total_mean=48.0, spread_sd=17.8, total_sd=17.4)
    flipped = src.prediction_digest(**{**kwargs, "spread_mean": -7.0}, flipped=True)
    assert flipped == src.prediction_digest(**kwargs)
    assert flipped != src.prediction_digest(**{**kwargs, "spread_mean": -7.0})
    assert src.prediction_digest(**{**kwargs, "total_sd": None}) is None
    assert src.prediction_digest(**kwargs) == src.prediction_digest(
        **{**kwargs, "spread_mean": 7.0000000001}
    )


def test_is_flipped_follows_the_identity_orientation() -> None:
    assert src.is_flipped(UNIVERSE, 2026, 1, "Bravo", "Alpha")
    assert not src.is_flipped(UNIVERSE, 2026, 1, "Alpha", "Bravo")
    assert not src.is_flipped(UNIVERSE, 2026, 99, "Bravo", "Alpha")


# ------------------------------------------------------------------------- archive bundles


def publish_bundle(tmp_path: Path, bucket: FakeR2Bucket, label: str = "cov-run") -> str:
    fix = write_synthetic_prepared_run(
        tmp_path / f"prep_{label}", label=label, projection_set="resume_v2"
    )
    _, writer_cfg = _make_pair_configs(
        mode="canonical", prefix=CANONICAL_ARCHIVE_PREFIX
    )
    with R2ArchiveStoreWriter(writer_cfg, client=FakeR2Client(bucket)) as writer:
        return create_prepared_archive(
            fix.run_dir, writer, pinned_root=fix.pinned_root
        ).bundle_id


def r2_reader(bucket: FakeR2Bucket) -> R2ArchiveStoreReader:
    reader_cfg, _ = _make_pair_configs(
        mode="canonical", prefix=CANONICAL_ARCHIVE_PREFIX
    )
    return R2ArchiveStoreReader(reader_cfg, client=FakeR2Client(bucket, read_only=True))


def test_archive_adapter_reads_a_verified_bundle_outcome_blind(tmp_path: Path) -> None:
    bucket = FakeR2Bucket()
    bundle_id = publish_bundle(tmp_path, bucket)
    reader = r2_reader(bucket)
    assert src.list_bundle_ids(reader) == (bundle_id,)

    bundles = src.load_bundles(reader, src.list_bundle_ids(reader))
    assert bundles.failed == 0
    versions = src.bundle_schedule_versions(bundles)
    assert versions[0].version == f"schedule@{bundle_id}"
    universe = cov.build_game_universe(versions)
    assert sorted(universe.games) == [(2026, g) for g in (1, 2, 3, 4)]

    entries, inspections, _ = src.archive_adapter(bundles, universe)
    assert all(
        i.complete and i.storage is cov.StorageDurability.LOCKED_ARCHIVE
        for i in inspections
    )
    assert {i.category for i in inspections} == {
        Cat.FORECAST,
        Cat.RESULT_AND_GRADING,
        Cat.REPRODUCIBILITY,
    }
    by_kind = {k: [e for e in entries if e.kind is k] for k in cov.EvidenceKind}
    # Finals hold games 1-3 and grades hold game 1; only presence flags are emitted.
    assert sorted(e.game_id for e in by_kind[cov.EvidenceKind.RESULT]) == [1, 2, 3]
    assert all(e.result_present is True for e in by_kind[cov.EvidenceKind.RESULT])
    assert [e.game_id for e in by_kind[cov.EvidenceKind.GRADE]] == [1]
    (forecast,) = by_kind[cov.EvidenceKind.FORECAST]
    assert (
        forecast.game_id == 1
        and forecast.prediction_digest
        and forecast.digest_verified
    )
    assert forecast.status is Status.VERIFIED_EQUIVALENT_COPY
    roles = {e.artifact_role for e in by_kind[cov.EvidenceKind.SOURCE]}
    assert roles == {cov.ROLE_REVISION_PIN, cov.ROLE_MODEL_DIGEST}
    document = cov.build_inventory(
        versions,
        entries,
        inspections,
        src.build_applicable_sources(
            {2026}, [src.SourceResult(entries, inspections, {})]
        ),
    )
    cov.assert_outcome_blind_json(cov.canonical_json(document))
    game = next(g for g in document["games"] if g["identity"]["game_id"] == 1)
    assert game["publication_evidence"] is True
    assert game["pit_reconstruction_capability"] is True


def test_unverifiable_bundle_makes_the_archive_inspection_incomplete(
    tmp_path: Path,
) -> None:
    bucket = FakeR2Bucket()
    publish_bundle(tmp_path, bucket, "good")
    bad = publish_bundle(tmp_path, bucket, "bad")
    blob = next(k for k in bucket.objects if "/blobs/" in k)
    bucket.objects[blob] = b"corrupt"
    bundles = src.load_bundles(
        r2_reader(bucket), [bad, *src.list_bundle_ids(r2_reader(bucket))]
    )
    assert bundles.failed >= 1
    universe = cov.build_game_universe(src.bundle_schedule_versions(bundles))
    _, inspections, _ = src.archive_adapter(bundles, universe)
    assert all(
        not i.complete and i.reason == "bundle_unverifiable" for i in inspections
    )


def test_archive_with_no_bundles_is_incomplete_not_absent() -> None:
    _, inspections, _ = src.archive_adapter(src.BundleSet((), 0), universe_of())
    assert all(not i.complete for i in inspections)


# -------------------------------------------------------------------------- CSV export


CSV_ROWS = {
    "season_release_games": (
        "release_id,game_id,season,start_date,home_team,away_team\n"
        "rel-p,1,2026,2026-09-12 23:00:00+00,Alpha,Bravo\n"
        "rel-p,2,2026,2026-09-12 23:00:00+00,Delta,Charlie\n"
    ),
    "season_release_predictions": (
        "release_id,run_id,game_id,market_snapshot_id,predicted_spread,predicted_total,"
        "predicted_spread_std_dev,predicted_total_std_dev\n"
        "rel-p,run-1,1,snap-1,7.5,48.0,17.8,17.4\n"
        "rel-p,run-1,2,,3.0,50.0,17.8,17.4\n"
    ),
    "season_release_game_results": (
        f"release_id,game_id,home_points,away_points,scored_at\n"
        f"rel-p,1,{SENTINEL},{SENTINEL + 1},t\nrel-p,2,,,t\n"
    ),
    "season_release_prediction_grades": (
        "release_id,run_id,game_id,target,result,profit_units\n"
        f"rel-p,run-1,1,spread,win,{SENTINEL}\n"
    ),
    "season_release_market_snapshots": (
        "release_id,snapshot_id,game_id,captured_at,spread,total,policy_version\n"
        "rel-p,snap-1,1,2026-09-12 20:00:00+00,-3.5,,policy-a\n"
        "rel-p,snap-2,2,2026-09-13 20:00:00+00,,51.5,policy-a\n"
    ),
}


def write_export(root: Path, *, tamper: str | None = None) -> bytes:
    files = []
    for env in src.ENVIRONMENTS:
        (root / env).mkdir(parents=True)
        for table, text in CSV_ROWS.items():
            data = text.replace("rel-p", f"rel-{env}").encode()
            files.append({"relative_path": f"{env}/{table}.csv", "sha256": sha(data)})
            if tamper == f"{env}/{table}.csv":
                data += b"extra\n"
            (root / env / f"{table}.csv").write_bytes(data)
    return json.dumps({"schema": MANIFEST_SCHEMA, "files": files}).encode()


def test_csv_export_adapter_cross_checks_manifest_and_reads_presence_only(
    tmp_path: Path,
) -> None:
    manifest = write_export(tmp_path)
    universe = universe_of(
        schedule_row((2026, 1), 3, "Alpha", "Bravo"),
        schedule_row((2026, 2), 3, "Charlie", "Delta"),
    )
    entries, inspections, digests = src.csv_export_adapter(tmp_path, manifest, universe)
    assert all(i.complete for i in inspections) and len(digests) == 10
    assert all(e.storage is cov.StorageDurability.LOCKED_ARCHIVE for e in entries)
    prod = [e for e in entries if e.source_id == "csv_export_production"]
    results = [e for e in prod if e.kind is cov.EvidenceKind.RESULT]
    assert [(e.game_id, e.result_present) for e in results] == [(1, True)]
    assert [e.game_id for e in prod if e.kind is cov.EvidenceKind.GRADE] == [1]
    assert {e.status for e in prod if e.kind is cov.EvidenceKind.FORECAST} == {
        Status.ORIGINAL_PUBLISHED
    }
    forecasts = {e.game_id: e for e in prod if e.kind is cov.EvidenceKind.FORECAST}
    # Game 2 is stored flipped relative to the identity (Delta home): digest is oriented.
    assert (
        forecasts[2].orientation == "flipped"
        and forecasts[1].orientation == "as_identity"
    )
    tags = {
        (e.game_id, e.market_target): e.line_tag.value
        for e in prod
        if e.kind is cov.EvidenceKind.MARKET
    }
    assert tags == {
        (1, "spread"): "retained_prekickoff",
        (2, "total"): "cfbd_retrospective",
    }
    preview = [e for e in entries if e.source_id == "csv_export_preview"]
    assert {e.status for e in preview if e.kind is cov.EvidenceKind.FORECAST} == {
        Status.RECONSTRUCTED
    }
    assert_no_sentinel(entries, [e.to_dict() for e in entries])


def test_csv_digest_mismatch_blocks_only_the_affected_environment(
    tmp_path: Path,
) -> None:
    manifest = write_export(tmp_path, tamper="preview/season_release_games.csv")
    entries, inspections, _ = src.csv_export_adapter(tmp_path, manifest, UNIVERSE)
    by_source = {i.source_id: i for i in inspections}
    assert not by_source["csv_export_preview"].complete
    assert by_source["csv_export_preview"].reason == "csv_digest_mismatch"
    assert by_source["csv_export_production"].complete
    assert not any(e.source_id == "csv_export_preview" for e in entries)


def test_csv_manifest_and_missing_file_failures_are_reason_codes(
    tmp_path: Path,
) -> None:
    (_, inspections, _) = src.csv_export_adapter(tmp_path, b"not json", UNIVERSE)
    assert inspections[0].reason == "manifest_invalid" and not inspections[0].complete
    manifest = json.dumps({"schema": MANIFEST_SCHEMA, "files": []}).encode()
    _, inspections, _ = src.csv_export_adapter(tmp_path, manifest, UNIVERSE)
    assert {i.reason for i in inspections} == {"csv_file_unreadable"}


def test_prune_json_digests_cover_present_valid_files_only(tmp_path: Path) -> None:
    (tmp_path / "a.json").write_text('{"season_releases": []}')
    (tmp_path / "bad.json").write_text("{")
    digests = src.prune_json_digests(tmp_path, ["a.json", "bad.json", "missing.json"])
    assert list(digests) == ["prune_json:a.json"]


# ----------------------------------------------------------------------------------- lake


class FakeLake:
    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files

    def read_bytes(self, path: str) -> bytes:
        return self.files[path]


def ref(uri: str, payload: bytes) -> SimpleNamespace:
    return SimpleNamespace(uri=uri, content_sha=sha(payload))


def cfbd_games_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "id": [11, 12, 13],
            "season": [2025, 2025, 2025],
            "week": [1, 1, 2],
            "startDate": [
                "2025-09-01T23:00:00Z",
                "2025-09-01T23:00:00Z",
                "2025-09-08T23:00:00Z",
            ],
            "homeTeam": ["Alpha", "Charlie", "Echo"],
            "awayTeam": ["Bravo", "Delta Tech", "Foxtrot"],
            "homeClassification": ["fbs", "fbs", "fbs"],
            "awayClassification": ["fbs", "fcs", "fbs"],
            "seasonType": ["regular", "regular", "regular"],
            "homePoints": pd.array([SENTINEL, None, 4], dtype="Int64"),
            "awayPoints": pd.array([SENTINEL + 1, None, 5], dtype="Int64"),
        }
    )


def test_lake_games_build_the_universe_and_report_result_presence_only() -> None:
    payload = parquet(cfbd_games_frame())
    lake = FakeLake({"games-2025": payload})
    refs = {2025: ref("games-2025", payload)}
    (version,) = src.lake_schedule_versions(lake, refs)
    universe = cov.build_game_universe([version])
    assert {k: g.population for k, g in universe.games.items()} == {
        (2025, 11): "fbs_fbs",
        (2025, 12): "fbs_fcs",
        (2025, 13): "fbs_fbs",
    }
    entries, inspections, _ = src.lake_games_adapter(lake, refs, universe)
    assert [e.game_id for e in entries] == [11, 13]
    assert all(
        e.storage is cov.StorageDurability.LAKE and e.result_present for e in entries
    )
    assert inspections[0].complete and inspections[0].seasons == {2025}
    assert_no_sentinel(version.rows, entries, [e.to_dict() for e in entries])


def test_lake_games_hash_mismatch_is_not_verified_not_missing() -> None:
    payload = parquet(cfbd_games_frame())
    lake = FakeLake({"games-2025": payload})
    bad = SimpleNamespace(uri="games-2025", content_sha="1" * 64)
    entries, inspections, _ = src.lake_games_adapter(lake, {2025: bad}, UNIVERSE)
    assert entries == [] and not inspections[0].complete
    assert inspections[0].reason == "digest_mismatch"


def test_lake_markets_tag_retained_versus_retrospective_lines() -> None:
    quotes = pd.DataFrame(
        {
            "game_id": [11, 11, 12],
            "provider": ["book-a", "book-a", "book-b"],
            "captured_at": ["2025-08-30T10:00:00Z", "2025-08-31T10:00:00Z", None],
            "spread": [-3.0, -3.5, None],
            "total": [None, 50.0, None],
        }
    )
    lines = pd.DataFrame(
        {"game_id": [11], "provider": ["cfbd"], "spread": [-4.0], "over_under": [49.0]}
    )
    files = {"q": parquet(quotes), "l": parquet(lines)}
    refs = {
        ("market_quotes", 2025): ref("q", files["q"]),
        ("betting_lines", 2025): ref("l", files["l"]),
    }
    universe = universe_of(schedule_row((2025, 11), 1, "Alpha", "Bravo"))
    entries, inspections, _ = src.lake_markets_adapter(FakeLake(files), refs, universe)
    got = {
        (e.provider, e.market_target): (e.line_tag.value, e.captured_at)
        for e in entries
    }
    assert got == {
        ("book-a", "spread"): ("retained_prekickoff", "2025-08-31T10:00:00Z"),
        ("book-a", "total"): ("retained_prekickoff", "2025-08-31T10:00:00Z"),
        ("cfbd", "spread"): ("cfbd_retrospective", None),
        ("cfbd", "total"): ("cfbd_retrospective", None),
    }
    assert inspections[0].complete


# ------------------------------------------------------------------ inaccessible sources


def test_e2_held_keys_use_head_only_and_stay_not_verified() -> None:
    bucket = FakeR2Bucket(bucket="lake-bucket")
    bucket.objects["held/week9"] = b"payload"
    operations: list[str] = []
    client = FakeR2Client(bucket, hook=lambda op, kw: operations.append(op))
    held = {"held/week9": [(2026, 1)], "held/week10": [(2026, 2)]}
    entries, inspections, _ = src.e2_held_keys_adapter(client, "lake-bucket", held)
    assert set(operations) == {"HeadObject"}
    assert bucket.open_bodies == []
    assert {(e.game_id, e.reason) for e in entries} == {
        (1, "e2_held_exists_not_downloaded"),
        (2, "e2_held_absent_on_head"),
    }
    assert all(e.status is Status.NOT_VERIFIED and e.sha256 is None for e in entries)
    assert not inspections[0].complete


def test_inaccessible_sources_leave_games_not_verified_never_missing() -> None:
    versions = [
        cov.ScheduleVersion("v1", [schedule_row((2026, 1), 3, "Alpha", "Bravo")])
    ]
    results = [src.unmounted_data_root({2026}), src.actions_artifacts({2026})]
    results.append(
        src.SourceResult(
            [],
            src._inspections(
                "lake_games",
                (Cat.RESULT_AND_GRADING,),
                {2026},
                cov.StorageDurability.LAKE,
                complete=True,
            ),
            {},
        )
    )
    applicable = src.build_applicable_sources({2026}, results)
    assert {"local_data_root", "actions_artifacts"} <= applicable[(Cat.FORECAST, 2026)]
    document = cov.build_inventory(
        versions,
        [e for r in results for e in r.entries],
        [i for r in results for i in r.inspections],
        applicable,
    )
    summary = document["games"][0]["category_summary"]
    assert set(summary.values()) <= {
        "NOT_VERIFIED",
        "RAW_INPUTS_ONLY",
        "NOT_APPLICABLE",
    }
    assert "MISSING" not in summary.values()
    explanations = json.dumps(document["games"][0]["category_explanations"])
    assert "local_data_root" in explanations and "/Users" not in explanations
    actions = [
        i for i in document["inspections"] if i["source_id"] == "actions_artifacts"
    ]
    assert {i["storage"] for i in actions} == {"expiring_actions_artifact"}


def test_registry_includes_unattempted_required_sources() -> None:
    applicable = src.build_applicable_sources({2026, 2025})
    assert "release_archive" in applicable[(Cat.FORECAST, 2026)]
    assert applicable[(Cat.RESULT_AND_GRADING, 2025)] == {"lake_games"}
    assert (Cat.FORECAST, 2025) not in applicable


# --------------------------------------------------------------------------------- CLI


def write_offline_world(tmp_path: Path) -> Path:
    """Config over a schedule parquet, lake games, a CSV export and prune JSON."""
    schedule = pd.DataFrame(
        {
            "season": [2026, 2026],
            "week": [3, 3],
            "game_id": [1, 2],
            "home_team": ["Alpha", "Charlie"],
            "away_team": ["Bravo", "Delta"],
            "kickoff_utc": ["2026-09-12T23:00:00Z", "2026-09-12T23:00:00Z"],
        }
    )
    schedule_bytes = parquet(schedule)
    (tmp_path / "schedule.parquet").write_bytes(schedule_bytes)
    games_bytes = parquet(cfbd_games_frame())
    (tmp_path / "games2025.parquet").write_bytes(games_bytes)
    manifest = write_export(tmp_path / "export")
    (tmp_path / "export" / "manifest.json").write_bytes(manifest)
    (tmp_path / "prune.json").write_text('{"season_releases": []}')
    config = {
        "schedule_versions": [
            {
                "version": "sched-1",
                "path": "schedule.parquet",
                "sha256": sha(schedule_bytes),
            }
        ],
        "lake_games": [
            {"season": 2025, "path": "games2025.parquet", "sha256": sha(games_bytes)}
        ],
        "serving_export": {"dir": "export", "manifest": "export/manifest.json"},
        "prune_json": ["prune.json"],
    }
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config))
    return path


def test_cli_offline_end_to_end_writes_blind_inventory_and_report(
    tmp_path, capsys
) -> None:
    config = write_offline_world(tmp_path)
    out = tmp_path / "out"
    assert cli.main(["--offline-config", str(config), "--out-dir", str(out)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["universe_totals"] == {"all": 5, "fbs_fbs": 4, "fbs_fcs": 1}
    text = (out / cli.INVENTORY_NAME).read_text()
    report = (out / cli.REPORT_NAME).read_text()
    cov.assert_outcome_blind_json(text, forbidden_secrets=[str(tmp_path)])
    cov.assert_outcome_blind_text(report)
    document = json.loads(text)
    assert document["schema"] == cov.SCHEMA
    assert any(k.startswith("prune_json:") for k in document["source_digests"])
    for blob in (text, report):
        assert SENTINEL_TEXT not in blob and str(tmp_path) not in blob
    assert sorted(p.name for p in out.iterdir()) == [
        cli.INVENTORY_NAME,
        cli.REPORT_NAME,
    ]
    # The same inputs reproduce identical bytes.
    assert (
        cli.main(["--offline-config", str(config), "--out-dir", str(tmp_path / "out2")])
        == 0
    )
    assert (tmp_path / "out2" / cli.INVENTORY_NAME).read_text() == text


def test_cli_without_out_dir_prints_counts_and_writes_nothing(tmp_path, capsys) -> None:
    config = write_offline_world(tmp_path)
    before = sorted(p.name for p in tmp_path.rglob("*"))
    assert cli.main(["--offline-config", str(config)]) == 0
    assert set(json.loads(capsys.readouterr().out)) == {
        "universe_totals",
        "conflicts",
        "incomplete_inspections",
        "orphan_evidence",
    }
    assert sorted(p.name for p in tmp_path.rglob("*")) == before


def test_cli_offline_reads_a_local_archive_store(tmp_path, capsys) -> None:
    fix = write_synthetic_prepared_run(
        tmp_path / "prep", label="cli-local", projection_set="resume_v2"
    )
    store = LocalArchiveStore(tmp_path / "store")
    bundle_id = create_prepared_archive(
        fix.run_dir, store, pinned_root=fix.pinned_root
    ).bundle_id
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps({"archive_store_dir": "store", "bundle_ids": [bundle_id]})
    )
    assert (
        cli.main(["--offline-config", str(config), "--out-dir", str(tmp_path / "o")])
        == 0
    )
    document = json.loads((tmp_path / "o" / cli.INVENTORY_NAME).read_text())
    assert document["universe_totals"]["all"] == 4
    archive = [
        i for i in document["inspections"] if i["source_id"] == "release_archive"
    ]
    # A bundle list supplied by hand is never proof of absence: incomplete, entries kept.
    assert archive and {i["reason"] for i in archive} == {"bundle_listing_incomplete"}
    game = next(g for g in document["games"] if g["identity"]["game_id"] == 1)
    assert game["category_summary"]["forecast"] == "VERIFIED_EQUIVALENT_COPY"


@pytest.mark.parametrize(
    "mutation",
    [
        {"surprise": 1},
        {"lake_games": [{"season": 2025, "path": "x", "sha256": "0" * 64, "extra": 1}]},
        {
            "schedule_versions": [
                {"version": "v", "path": "../escape.parquet", "sha256": "0" * 64}
            ]
        },
    ],
)
def test_cli_rejects_unknown_keys_and_path_escapes(tmp_path, mutation, capsys) -> None:
    config = tmp_path / "config.json"
    config.write_text(json.dumps(mutation))
    assert (
        cli.main(["--offline-config", str(config), "--out-dir", str(tmp_path / "o")])
        == 1
    )
    assert not (tmp_path / "o").exists()
    assert str(tmp_path) not in capsys.readouterr().err


def test_cli_refuses_to_write_when_validation_fails(tmp_path, monkeypatch) -> None:
    config = write_offline_world(tmp_path)

    def leak(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise cov.OutcomeBlindError("outcome_blind_violation:outcome_key")

    monkeypatch.setattr(cli.cov, "build_inventory", leak)
    assert (
        cli.main(["--offline-config", str(config), "--out-dir", str(tmp_path / "o")])
        == 1
    )
    assert not (tmp_path / "o").exists()


def test_cli_live_mode_is_refused_without_the_exact_scope(
    tmp_path, monkeypatch, capsys
) -> None:
    monkeypatch.delenv(cli.SCOPE_ENV_VAR, raising=False)
    assert cli.main([]) == 2
    assert "refused" in capsys.readouterr().err
    assert cli.main(["--confirm-read-only-live"]) == 2
    for scope in ("offline", "archive-read"):
        monkeypatch.setenv(cli.SCOPE_ENV_VAR, scope)
        assert (
            cli.main(["--confirm-read-only-live", "--out-dir", str(tmp_path / "o")])
            == 2
        )
    assert not (tmp_path / "o").exists()


def test_cli_live_mode_runs_against_patched_factories(
    tmp_path, monkeypatch, capsys
) -> None:
    bucket = FakeR2Bucket()
    publish_bundle(tmp_path, bucket)
    held_bucket = FakeR2Bucket(bucket="lake-bucket")
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"e2_held_keys": {"held/week9": [[2026, 1]]}}))
    monkeypatch.setenv(cli.SCOPE_ENV_VAR, cli.LIVE_SCOPE)
    monkeypatch.setattr(cli, "make_archive_reader", lambda: r2_reader(bucket))
    monkeypatch.setattr(
        cli, "make_held_key_client", lambda: (FakeR2Client(held_bucket), "lake-bucket")
    )
    import contextlib

    @contextlib.contextmanager
    def no_database(environment: str):
        yield None

    monkeypatch.setattr(cli, "open_neon_connection", no_database)
    out = tmp_path / "out"
    args = [
        "--confirm-read-only-live",
        "--offline-config",
        str(config),
        "--out-dir",
        str(out),
    ]
    assert cli.main(args) == 0
    document = json.loads((out / cli.INVENTORY_NAME).read_text())
    inspections = {(i["source_id"], i["category"]): i for i in document["inspections"]}
    assert inspections[("release_archive", "forecast")]["complete"]
    neon = inspections[("neon_release_production", "forecast")]
    assert not neon["complete"] and neon["reason"] == "neon_url_missing"
    assert not inspections[("e2_held_keys", "forecast")]["complete"]
    game = next(g for g in document["games"] if g["identity"]["game_id"] == 1)
    held = [f for f in game["forecasts"] if f["source_id"] == "e2_held_keys"]
    assert held and held[0]["status"] == "NOT_VERIFIED"
    assert game["category_summary"]["forecast"] == "VERIFIED_EQUIVALENT_COPY"
    assert game["pit_reconstruction_capability"] is True


def test_cli_runs_under_a_restricted_scope_via_run_scoped(tmp_path: Path) -> None:
    config = write_offline_world(tmp_path)
    dotenv = tmp_path / ".env"
    dotenv.write_text("CFB_R2_ARCHIVE_READ_SECRET_KEY=never-read-by-offline-scope\n")
    out = tmp_path / "out"
    proc = subprocess.run(
        [
            sys.executable, str(REPO / "scripts/ops/run_scoped.py"), "--scope", "offline",
            "--dotenv", str(dotenv), "--", sys.executable,
            str(REPO / "scripts/ops/inventory_game_coverage.py"),
            "--offline-config", str(config), "--out-dir", str(out),
        ],
        capture_output=True,
        text=True,
        cwd=tmp_path,
    )  # fmt: skip
    assert proc.returncode == 0, proc.stderr
    assert (out / cli.INVENTORY_NAME).is_file()
    assert "never-read-by-offline-scope" not in proc.stdout + proc.stderr
