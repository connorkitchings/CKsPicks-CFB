"""Offline tests for the Step 1.4 coverage source adapters and CLI (no network, no database).

Uses ``FakeR2Bucket``/``FakeR2Client``, synthetic parquet/CSV files and unique sentinel
numbers in outcome columns: no returned object, exception, document or report may ever
contain a sentinel.
"""

# ruff: noqa: N803
from __future__ import annotations

import contextlib
import dataclasses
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
from cks_picks_cfb.season.archive import coverage_lake as cl
from cks_picks_cfb.season.archive import coverage_sources as src
from cks_picks_cfb.season.archive.serving_exports import MANIFEST_SCHEMA
from scripts.ops import inventory_game_coverage as cli
from tests.coverage_fixtures import schedule_row
from tests.season_archive_fixtures import write_synthetic_prepared_run
from tests.test_season_archive_coverage_lake import FakeS3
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


LAKE_BUCKET = "lake-bucket"


class AllPinsOk:
    """Stand-in reader that vouches for every pin of the loaded bundles (HEAD and hash)."""

    def __init__(self, bundles: src.BundleSet) -> None:
        self.digests = {
            src.lake_uri_for(LAKE_BUCKET, pin.uri): pin.sha256
            for b in bundles.bundles
            for pin in (*(b.revision_pins or ()), *(b.model_pins or ()))
        }

    def head(self, uri: str):
        return SimpleNamespace(uri=uri) if uri in self.digests else None

    def stream_sha256(self, uri: str) -> tuple[str, int]:
        return self.digests[uri], 1


def archive_with_pins(adapter_lake, bundles, universe):
    return src.archive_adapter(
        bundles, universe, lake=adapter_lake, lake_bucket=LAKE_BUCKET
    )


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

    entries, inspections, _ = archive_with_pins(AllPinsOk(bundles), bundles, universe)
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
    # Cutoff is the revision's registered pre-week cutoff for the forecast week (0);
    # creation is the run's as_of, which is after it.
    assert forecast.cutoff_at == "2026-09-05T10:00:00Z"
    assert forecast.created_at == "2026-09-13T12:00:00Z"
    assert forecast.prediction_values is not None and forecast.precision_ref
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


MARKET_UNIVERSE = universe_of(schedule_row((2025, 11), 1, "Alpha", "Bravo"))
# schedule_row kickoff for week 1 is 2025-09-11T23:00:00+00:00.


def market_refs(
    quotes: pd.DataFrame, lines: pd.DataFrame | None = None
) -> tuple[FakeLake, dict]:
    files = {"q": parquet(quotes)}
    refs = {("market_quotes", 2025): ref("q", files["q"])}
    if lines is not None:
        files["l"] = parquet(lines)
        refs[("betting_lines", 2025)] = ref("l", files["l"])
    return FakeLake(files), refs


def capture(provider, captured_at, state="registered") -> src.Capture:
    return src.Capture(
        provider, "lines", pd.Timestamp(captured_at).to_pydatetime(), state
    )


CAPTURES = {
    "odds-early": capture("the_odds_api", "2025-09-10T10:00:00Z"),
    "odds-late": capture("the_odds_api", "2025-09-12T10:00:00Z"),
    "cfbd-late": capture("cfbd", "2025-09-12T10:00:00Z"),
    "cfbd-early": capture("cfbd", "2025-09-10T10:00:00Z"),
    "odds-staged": capture("the_odds_api", "2025-09-10T10:00:00Z", "staged"),
    "legacy": capture("legacy_cfbd_export", "2025-09-10T10:00:00Z"),
}


def test_lake_markets_tag_each_row_by_registered_capture_and_policy() -> None:
    quotes = pd.DataFrame(
        {
            "game_id": [11] * 9,
            # The row provider is the bookmaker; the capture supplies the source.
            "provider": [f"book-{i}" for i in range(9)],
            "captured_at": [
                "2025-09-10T10:00:00Z",  # registered odds capture, fetched before kickoff
                "2025-09-10T10:00:00Z",  # odds capture fetched after kickoff
                "2025-09-12T10:00:00Z",  # cfbd capture after kickoff
                "2025-09-10T10:00:00Z",  # cfbd capture before kickoff
                "2025-09-10T10:00:00Z",  # capture not registered
                "2025-09-10T10:00:00Z",  # capture id absent from the catalog
                None,  # no row capture time
                "2025-09-10T10:00:00Z",  # legacy export capture
                "2025-09-10T10:00:00Z",  # no capture id at all
            ],
            "source_capture_id": [
                "odds-early", "odds-late", "cfbd-late", "cfbd-early",
                "odds-staged", "missing", "odds-early", "legacy", None,
            ],
            "spread": [-3.0, -3.5, -4.0, -4.5, -5.0, -5.5, -6.0, -6.5, -7.0],
            "total": [None] * 9,
        }
    )  # fmt: skip
    lines = pd.DataFrame(
        {
            "game_id": [11],
            "provider": ["the_odds_api"],
            "captured_at": ["2025-09-01T10:00:00Z"],
            "spread": [-4.0],
            "over_under": [49.0],
        }
    )
    lake, refs = market_refs(quotes, lines)

    def tags(policy=None, captures=CAPTURES):
        kwargs = {} if policy is None else {"policy": policy}
        entries, inspections, _ = src.lake_markets_adapter(
            lake, refs, MARKET_UNIVERSE, captures=captures, **kwargs
        )
        assert inspections[0].complete
        return {(e.locator[5:11], e.provider): e.line_tag.value for e in entries}

    default = tags()
    assert set(default.values()) == {"provenance_unverified", "cfbd_retrospective"}
    # The default policy never claims retained pre-kickoff snapshots.
    assert "retained_prekickoff" not in default.values()
    retained = tags(cov.REGISTERED_CAPTURE_POLICY)
    quote_tags = {k[1]: v for k, v in retained.items() if k[0] == "market"}
    assert quote_tags == {
        "book-0": "retained_prekickoff",
        "book-1": "provenance_unverified",
        "book-2": "cfbd_retrospective",
        "book-3": "retained_prekickoff",
        "book-4": "provenance_unverified",
        "book-5": "provenance_unverified",
        "book-6": "provenance_unverified",
        "book-7": "provenance_unverified",
        "book-8": "provenance_unverified",
    }
    # betting_lines rows are retrospective whatever the row provider says.
    assert {v for k, v in retained.items() if k[0] == "bettin"} == {
        "cfbd_retrospective"
    }
    # Without any capture index nothing can be retained.
    assert (
        "retained_prekickoff" not in tags(cov.REGISTERED_CAPTURE_POLICY, None).values()
    )


def test_lake_markets_joins_captures_by_double_underscore_capture_id() -> None:
    quotes = pd.DataFrame(
        {
            "game_id": [11],
            "provider": ["book-a"],
            "captured_at": ["2025-09-10T10:00:00Z"],
            "__capture_id": ["odds-early"],
            "spread": [-3.0],
            "total": [None],
        }
    )
    lake, refs = market_refs(quotes)
    (entry,) = src.lake_markets_adapter(
        lake,
        refs,
        MARKET_UNIVERSE,
        captures=CAPTURES,
        policy=cov.REGISTERED_CAPTURE_POLICY,
    )[0]
    assert entry.line_tag is cov.LineTag.RETAINED_PREKICKOFF
    assert src.market_capture_ids(lake, refs) == {"odds-early"}


def test_lake_markets_row_without_capture_time_is_provenance_unverified() -> None:
    quotes = pd.DataFrame(
        {
            "game_id": [11],
            "provider": ["the_odds_api"],
            "captured_at": [None],
            "source_capture_id": ["odds-early"],
            "spread": [-3.0],
            "total": [None],
        }
    )
    lake, refs = market_refs(quotes)
    (entry,) = src.lake_markets_adapter(
        lake,
        refs,
        MARKET_UNIVERSE,
        captures=CAPTURES,
        policy=cov.REGISTERED_CAPTURE_POLICY,
    )[0]
    assert entry.line_tag is cov.LineTag.PROVENANCE_UNVERIFIED
    assert entry.captured_at is None


def test_lake_markets_total_prefers_total_over_over_under_per_row() -> None:
    both = pd.DataFrame(
        {
            "game_id": [11, 11],
            "provider": ["cfbd", "cfbd"],
            "spread": [None, None],
            "total": [50.0, None],
            "over_under": [99.0, 48.0],
        }
    )
    lake, refs = market_refs(both)
    entries, inspections, _ = src.lake_markets_adapter(lake, refs, MARKET_UNIVERSE)
    # Existing rule kept: a present ``total`` column wins over ``over_under`` on every row,
    # so conflicting non-null values never leak from ``over_under``.
    assert inspections[0].complete
    assert [(e.market_target, e.provider) for e in entries] == [("total", "cfbd")]

    only_over_under = pd.DataFrame(
        {"game_id": [11], "provider": ["cfbd"], "spread": [None], "over_under": [49.0]}
    )
    lake, refs = market_refs(only_over_under)
    entries, _, _ = src.lake_markets_adapter(lake, refs, MARKET_UNIVERSE)
    assert [e.market_target for e in entries] == ["total"]


def test_market_dataset_without_a_total_column_is_not_verified_with_reason() -> None:
    spreads_only = pd.DataFrame(
        {"game_id": [11], "provider": ["cfbd"], "spread": [-3.0]}
    )
    with pytest.raises(src.CoverageSourceError, match="^market_total_column_missing$"):
        src.market_total_column(spreads_only)
    lake, refs = market_refs(spreads_only)
    entries, inspections, _ = src.lake_markets_adapter(lake, refs, MARKET_UNIVERSE)
    assert not inspections[0].complete
    assert inspections[0].reason == "market_total_column_missing"
    assert {e.status for e in entries} == {Status.NOT_VERIFIED}
    assert {e.reason for e in entries} == {"market_total_column_missing"}


# --------------------------------------------------------------- catalog and lake refs

CATALOG_SHA = sha(b"games-2025")
GAMES_KEY = "lake/silver/dataset=games/version=v1/data.parquet"


class FailingHead(FakeS3):
    def head_object(self, Bucket, Key):
        raise Exception("boom")  # noqa: TRY002 - no response: a non-404 failure


class FailingList(FakeS3):
    def list_objects_v2(self, **kw):
        raise Exception("boom")  # noqa: TRY002


def catalog_ref(**overrides) -> src.CatalogRef:
    fields = {
        "dataset": "games",
        "version_id": "v1",
        "content_sha": CATALOG_SHA,
        "uri": GAMES_KEY,
        "as_of": "2026-01-01T00:00:00+00:00",
        "seasons": (2025,),
    } | overrides
    return src.CatalogRef(**fields)


def resolve(monkeypatch, catalog: src.CatalogRefs, fake: FakeS3, dataset="games"):
    monkeypatch.setattr(src, "catalog_dataset_refs", lambda conn, branch: catalog)
    reader = cl.LakeReader(fake, {"preview": LAKE_BUCKET}, cl.DenySet())
    return src.resolve_lake_refs(
        None, "preview", reader, LAKE_BUCKET, [2025], datasets=(dataset,)
    )


def test_catalog_ref_resolves_to_a_head_verified_object_in_the_branch_bucket(
    monkeypatch,
) -> None:
    fake = FakeS3({(LAKE_BUCKET, GAMES_KEY): b"x"})
    got = resolve(monkeypatch, src.CatalogRefs((catalog_ref(),), True), fake)
    assert got.refs == {
        ("games", 2025): src.LakeRef(f"s3://{LAKE_BUCKET}/{GAMES_KEY}", CATALOG_SHA)
    }
    assert not got.unresolved and not got.absent


@pytest.mark.parametrize(
    ("ref", "objects", "client", "reason"),
    [
        (catalog_ref(uri="logical://games"), {}, FakeS3, "lake_uri_scheme_ambiguous"),
        (catalog_ref(uri="a/../b"), {}, FakeS3, "lake_uri_relative_escape"),
        (
            catalog_ref(uri="s3://other-bucket/k"),
            {},
            FakeS3,
            "lake_bucket_not_allowed",
        ),
        (
            catalog_ref(content_sha="zz"),
            {GAMES_KEY: b"x"},
            FakeS3,
            "catalog_content_sha_invalid",
        ),
        (catalog_ref(), {}, FakeS3, "lake_object_absent"),
        (catalog_ref(), {GAMES_KEY: b"x"}, FailingHead, "lake_head_failed"),
    ],
)
def test_unresolvable_catalog_ref_or_head_failure_is_never_missing(
    monkeypatch, ref, objects, client, reason
) -> None:
    fake = client({(LAKE_BUCKET, k): v for k, v in objects.items()})
    got = resolve(monkeypatch, src.CatalogRefs((ref,), True), fake)
    assert got.unresolved == {("games", 2025): reason}
    assert not got.refs and not got.absent


def test_two_newest_refs_with_the_same_as_of_are_ambiguous(monkeypatch) -> None:
    fake = FakeS3({(LAKE_BUCKET, GAMES_KEY): b"x"})
    refs = (catalog_ref(), catalog_ref(version_id="v2"))
    got = resolve(monkeypatch, src.CatalogRefs(refs, True), fake)
    assert got.unresolved == {("games", 2025): "catalog_ref_ambiguous"}


def test_missing_needs_a_complete_empty_catalog_and_a_complete_empty_listing(
    monkeypatch,
) -> None:
    empty = src.CatalogRefs((), True)
    got = resolve(monkeypatch, empty, FakeS3({}))
    assert got.absent == {("games", 2025)} and not got.unresolved
    # Catalog empty but the bucket holds the dataset: unresolvable, not absent.
    listed = FakeS3({(LAKE_BUCKET, GAMES_KEY): b"x"})
    got = resolve(monkeypatch, empty, listed)
    assert got.unresolved == {("games", 2025): "catalog_ref_unresolvable"}
    # Catalog empty but the listing failed.
    got = resolve(monkeypatch, empty, FailingList({}))
    assert got.unresolved == {("games", 2025): "lake_list_incomplete"}
    # Listing empty but the catalog query did not complete.
    broken = src.CatalogRefs((), False, "catalog_query_failed")
    got = resolve(monkeypatch, broken, FakeS3({}))
    assert got.unresolved == {("games", 2025): "catalog_query_failed"}
    assert not got.absent


def test_lake_games_adapter_reports_unresolved_not_verified_and_absent_complete() -> (
    None
):
    universe = universe_of(
        schedule_row((2024, 1), 1, "Alpha", "Bravo"),
        schedule_row((2025, 11), 1, "Alpha", "Bravo"),
    )
    entries, inspections, _ = src.lake_games_adapter(
        FakeLake({}),
        {},
        universe,
        unresolved={2024: "lake_object_absent"},
        absent={2025},
    )
    complete = {i.reason or "ok": i.seasons for i in inspections if i.complete}
    assert complete == {"ok": {2025}}
    (incomplete,) = [i for i in inspections if not i.complete]
    assert incomplete.seasons == {2024} and incomplete.reason == "lake_object_absent"
    assert [(e.season, e.status, e.reason) for e in entries] == [
        (2024, Status.NOT_VERIFIED, "lake_object_absent")
    ]


def test_unreadable_games_season_is_reported_as_universe_incomplete() -> None:
    payload = parquet(cfbd_games_frame())
    lake = FakeLake({"good": payload, "bad": payload})
    refs = {
        2025: ref("good", payload),
        2024: SimpleNamespace(uri="bad", content_sha="1" * 64),
    }
    load = src.lake_schedule_universe(
        lake, refs, unresolved={2023: "lake_object_absent"}
    )
    assert len(load.versions) == 1
    assert load.incomplete_reasons == {
        2023: "lake_object_absent",
        2024: "digest_mismatch",
    }
    with pytest.raises(src.CoverageSourceError, match="digest_mismatch"):
        src.lake_schedule_versions(lake, refs)


def involved_frame(populations: list[str]) -> pd.DataFrame:
    n = len(populations)
    return pd.DataFrame(
        {
            "season": [2025] * n,
            "game_id": list(range(21, 21 + n)),
            "week": [1] * n,
            "kickoff_utc": ["2025-09-01T23:00:00+00:00"] * n,
            "home_team": ["Alpha"] * n,
            "away_team": ["Bravo"] * n,
            "population": populations,
        }
    )


def test_fbs_involved_universe_keeps_stored_populations_including_fcs() -> None:
    payload = parquet(involved_frame(["fbs_fbs", "fbs_fcs", "unresolved"]))
    load = src.lake_fbs_involved_universe(
        FakeLake({"u": payload}), {2025: ref("u", payload)}
    )
    assert load.incomplete_reasons == {}
    (version,) = load.versions
    assert version.version == f"fbs_involved_games@{sha(payload)[:12]}"
    assert src.population_map(load.versions) == {
        (2025, 21): "fbs_fbs",
        (2025, 22): "fbs_fcs",
        (2025, 23): "unresolved",
    }


def test_fbs_involved_universe_unresolved_ref_is_incomplete_without_games_fallback() -> (
    None
):
    games = parquet(cfbd_games_frame())
    lake = FakeLake({"g": games})
    load = src.lake_fbs_involved_universe(
        lake, {}, unresolved={2025: "catalog_ref_unresolvable"}
    )
    assert load.versions == []
    assert load.incomplete_reasons == {2025: "catalog_ref_unresolvable"}


def test_fbs_involved_universe_hash_mismatch_is_incomplete() -> None:
    payload = parquet(involved_frame(["fbs_fbs"]))
    load = src.lake_fbs_involved_universe(
        FakeLake({"u": payload}), {2025: SimpleNamespace(uri="u", content_sha="1" * 64)}
    )
    assert load.versions == []
    assert load.incomplete_reasons == {2025: "digest_mismatch"}


def test_fbs_involved_universe_missing_object_is_incomplete() -> None:
    load = src.lake_fbs_involved_universe(
        FakeLake({}), {2025: SimpleNamespace(uri="u", content_sha="1" * 64)}
    )
    assert load.versions == [] and set(load.incomplete_reasons) == {2025}


def test_fbs_involved_universe_disallowed_population_is_incomplete() -> None:
    payload = parquet(involved_frame(["fbs_fbs", "fcs_fcs"]))
    load = src.lake_fbs_involved_universe(
        FakeLake({"u": payload}), {2025: ref("u", payload)}
    )
    assert load.versions == []
    assert load.incomplete_reasons == {2025: "population_not_allowed"}


def test_fbs_involved_universe_missing_required_column_is_incomplete() -> None:
    payload = parquet(involved_frame(["fbs_fbs"]).drop(columns=["population"]))
    load = src.lake_fbs_involved_universe(
        FakeLake({"u": payload}), {2025: ref("u", payload)}
    )
    assert load.incomplete_reasons == {2025: "column_missing"}


def test_bundle_population_defaults_to_unresolved_and_is_listed(
    tmp_path: Path,
) -> None:
    bucket = FakeR2Bucket()
    publish_bundle(tmp_path, bucket)
    reader = r2_reader(bucket)
    bundles = src.load_bundles(reader, src.list_bundle_ids(reader))
    plain = src.bundle_schedule_versions(bundles)
    assert {r["population"] for r in plain[0].rows} <= {"unresolved"}
    assert src.unconfirmed_population_games(bundles, {}) == tuple(
        (2026, g) for g in (1, 2, 3, 4)
    )


def test_bundle_population_comes_from_confirmed_map(tmp_path: Path) -> None:
    bucket = FakeR2Bucket()
    publish_bundle(tmp_path, bucket)
    reader = r2_reader(bucket)
    bundles = src.load_bundles(reader, src.list_bundle_ids(reader))
    populations = {(2026, 1): "fbs_fcs", (2026, 2): "fbs_fbs"}
    rows = {
        r["game_id"]: r["population"]
        for r in src.bundle_schedule_versions(bundles, populations)[0].rows
    }
    assert rows == {1: "fbs_fcs", 2: "fbs_fbs", 3: "unresolved", 4: "unresolved"}
    assert src.unconfirmed_population_games(bundles, populations) == (
        (2026, 3),
        (2026, 4),
    )


# ------------------------------------------------------------------ class B pin hashing

OK_KEY, HELD_PIN_KEY, ABSENT_KEY, BAD_KEY = (
    "lake/pins/ok",
    "lake/pins/held",
    "lake/pins/absent",
    "lake/pins/bad",
)


def pin_reader(client_cls=FakeS3) -> tuple[Any, cl.LakeReader]:
    fake = client_cls(
        {
            (LAKE_BUCKET, OK_KEY): b"ok",
            (LAKE_BUCKET, HELD_PIN_KEY): b"held",
            (LAKE_BUCKET, BAD_KEY): b"changed",
        }
    )
    return fake, cl.LakeReader(
        fake, {"production": LAKE_BUCKET}, cl.DenySet([HELD_PIN_KEY])
    )


def pin(key: str, content: bytes) -> src.PinRef:
    return src.PinRef(key, key, sha(content))


def loaded_bundle(tmp_path: Path):
    bucket = FakeR2Bucket()
    publish_bundle(tmp_path, bucket)
    reader = r2_reader(bucket)
    bundles = src.load_bundles(reader, src.list_bundle_ids(reader))
    universe = cov.build_game_universe(src.bundle_schedule_versions(bundles))
    return bundles, universe


def role_entries(entries, role):
    return [e for e in entries if e.artifact_role == role]


def test_pin_hashing_flags_held_absent_and_mismatched_objects(tmp_path: Path) -> None:
    bundles, universe = loaded_bundle(tmp_path)
    fake, reader = pin_reader()
    swapped = dataclasses.replace(
        bundles.bundles[0],
        revision_pins=(
            pin(OK_KEY, b"ok"),
            pin(HELD_PIN_KEY, b"held"),
            pin(ABSENT_KEY, b"absent"),
            pin(BAD_KEY, b"original"),
        ),
        model_pins=(pin(OK_KEY, b"ok"),),
    )
    entries, _, _ = src.archive_adapter(
        src.BundleSet((swapped,), 0), universe, lake=reader, lake_bucket=LAKE_BUCKET
    )
    revision = role_entries(entries, cov.ROLE_REVISION_PIN)
    model = role_entries(entries, cov.ROLE_MODEL_DIGEST)
    assert {e.class_b_blockers for e in revision} == {
        ("absent", "digest_mismatch", "held")
    }
    assert {e.class_b_blockers for e in model} == {()}
    assert all(e.status is Status.VERIFIED_EQUIVALENT_COPY for e in revision + model)
    # The held object was HEADed for existence and never read (no get_object).
    assert (LAKE_BUCKET, HELD_PIN_KEY) not in [(b, k) for _, b, k in fake.gets()]
    assert ("head", LAKE_BUCKET, HELD_PIN_KEY) in fake.calls
    # The blockers surface in the inventory as class B reasons.
    document = cov.build_inventory(
        src.bundle_schedule_versions(bundles),
        entries,
        [],
        src.build_applicable_sources({2026}, []),
    )
    game = next(g for g in document["games"] if g["identity"]["game_id"] == 1)
    assert game["pit_reconstruction_capability"] is False
    assert {
        "class_b_pin_blocked:held",
        "class_b_pin_blocked:absent",
        "class_b_pin_blocked:digest_mismatch",
    } <= set(game["class_b_reasons"])


def test_pin_check_failures_other_than_blockers_are_not_verified(
    tmp_path: Path,
) -> None:
    class BrokenGet(FakeS3):
        def get_object(self, Bucket, Key):
            raise Exception("boom")  # noqa: TRY002

    bundles, universe = loaded_bundle(tmp_path)
    _, reader = pin_reader(BrokenGet)
    swapped = dataclasses.replace(
        bundles.bundles[0], revision_pins=(pin(OK_KEY, b"ok"),), model_pins=()
    )
    entries, _, _ = src.archive_adapter(
        src.BundleSet((swapped,), 0), universe, lake=reader, lake_bucket=LAKE_BUCKET
    )
    revision = role_entries(entries, cov.ROLE_REVISION_PIN)
    assert {(e.status, e.reason, e.class_b_blockers) for e in revision} == {
        (Status.NOT_VERIFIED, "lake_get_failed", ())
    }
    # Without any reader the pins are not checked, never assumed good.
    entries, _, _ = src.archive_adapter(src.BundleSet((swapped,), 0), universe)
    assert {e.reason for e in role_entries(entries, cov.ROLE_MODEL_DIGEST)} == {
        "lake_reader_unavailable"
    }


RECEIPT_BUCKET = "lake-bucket"


@dataclasses.dataclass
class ReceiptWorld:
    """A signed freeze receipt, its prediction artifact and forecast manifest, in a bucket."""

    objects: dict[str, bytes]
    row: src.ReceiptRow
    uri: str
    artifact_key: str
    manifest_key: str

    def reader(self, deny=()):
        fake = FakeS3({(RECEIPT_BUCKET, k): v for k, v in self.objects.items()})
        reader = cl.LakeReader(
            fake, {"preview": RECEIPT_BUCKET}, cl.DenySet(list(deny))
        )
        return fake, reader

    def verify(self, deny=()):
        fake, reader = self.reader(deny)
        verdict = src._verify_run_receipt(reader, RECEIPT_BUCKET, self.uri, self.row)
        return verdict, fake


def receipt_world(
    *,
    season=2026,
    week=5,
    run_id="run-1",
    environment="preview",
    frozen_at="2026-09-04T09:00:00+00:00",
    kickoff="2026-09-05T16:00:00+00:00",
    decision_ref="decision-1",
    model_id="v5-test",
    bundle="b" * 64,
    game_ids=(1, 2),
    receipt=None,
    tamper=None,
    artifact=None,
    manifest=None,
    uri=None,
) -> ReceiptWorld:
    from cks_picks_cfb.data.data_first_phase2d import signed_payload

    base = f"artifacts/{environment}/predictions/year={season}/week={week}/run_id={run_id}/"
    if artifact is None:
        artifact = (
            "run_id,game_id,mean\n" + "".join(f"{run_id},{g},1.5\n" for g in game_ids)
        ).encode()
    if manifest is None:
        manifest = {
            "run_id": run_id,
            "model_id": model_id,
            "inference_bundle_sha256": bundle,
        }
    if not isinstance(manifest, bytes):
        manifest = json.dumps(manifest).encode()
    document = {
        "schema_version": src.RECEIPT_SCHEMA,
        "state": "frozen",
        "environment": environment,
        "season": season,
        "week": week,
        "run_id": run_id,
        "model_id": model_id,
        "inference_bundle_sha256": bundle,
        "prediction_artifact_uri": base + "predictions.csv",
        "prediction_artifact_sha256": sha(artifact),
        "forecast_manifest_uri": base + "manifest.json",
        "forecast_manifest_sha256": sha(manifest),
        "frozen_at": frozen_at,
        "first_kickoff_utc": kickoff,
        "decision_ref": decision_ref,
        "code_sha": "c" * 40,
    } | (receipt or {})
    document = signed_payload(document) | (tamper or {})
    raw = json.dumps(document).encode()
    key = uri or (
        f"artifacts/prospective/v5/season={season}/week={week}/{run_id}/freeze-{sha(raw)}.json"
    )
    return ReceiptWorld(
        {key: raw, base + "predictions.csv": artifact, base + "manifest.json": manifest},
        src.ReceiptRow(
            season, week, run_id, sha(raw), pd.Timestamp(frozen_at).to_pydatetime(),
            pd.Timestamp(kickoff).to_pydatetime(), decision_ref, model_id, environment,
        ),
        key,
        base + "predictions.csv",
        base + "manifest.json",
    )  # fmt: skip


def test_matching_receipt_artifact_and_manifest_verify_with_one_fetch_each() -> None:
    world = receipt_world()
    verdict, fake = world.verify()
    assert verdict == src._Verdict((), None, True, frozenset({1, 2}))
    assert [c[2] for c in fake.gets()] == [
        world.uri,
        world.artifact_key,
        world.manifest_key,
    ]


@pytest.mark.parametrize(
    ("kwargs", "blocker"),
    [
        ({"receipt": {"schema_version": "v9"}}, "receipt_schema_unknown"),
        ({"receipt": {"state": "draft"}}, "state_mismatch"),
        ({"receipt": {"season": 2025}}, "season_mismatch"),
        ({"receipt": {"season": True}}, "season_mismatch"),
        ({"receipt": {"week": 6}}, "week_mismatch"),
        ({"receipt": {"run_id": "other"}}, "run_mismatch"),
        ({"receipt": {"environment": "production"}}, "environment_mismatch"),
        ({"receipt": {"decision_ref": "other"}}, "decision_mismatch"),
        ({"receipt": {"frozen_at": "2026-09-04T10:00:00+00:00"}}, "frozen_at_mismatch"),
        ({"receipt": {"frozen_at": "2026-09-04T09:00:00"}}, "frozen_at_mismatch"),
        (
            {"receipt": {"first_kickoff_utc": "2026-09-05T17:00:00+00:00"}},
            "kickoff_mismatch",
        ),
        ({"uri": "artifacts/prospective/v5/elsewhere.json"}, "receipt_key_mismatch"),
        ({"tamper": {"code_sha": "d" * 40}}, "receipt_checksum_mismatch"),
        (
            {"frozen_at": "2026-09-05T16:00:00+00:00"},
            "freeze_not_before_kickoff",
        ),
    ],
)
def test_receipt_field_mismatch_is_a_blocker_and_skips_every_further_fetch(
    kwargs, blocker
) -> None:
    world = receipt_world(**kwargs)
    verdict, fake = world.verify()
    assert blocker in verdict.blockers
    assert verdict.reason is None and verdict.digest_verified
    assert len(fake.gets()) == 1  # the receipt only


def test_same_instant_in_another_zone_is_not_a_mismatch() -> None:
    world = receipt_world(frozen_at="2026-09-04T05:00:00-04:00")
    world.row = world.row._replace(frozen_at=pd.Timestamp("2026-09-04T09:00:00Z"))
    assert world.verify()[0].blockers == ()


def test_row_disagreement_is_caught_even_when_the_receipt_is_self_consistent() -> None:
    world = receipt_world()
    for change, blocker in (
        ({"decision_ref": "else"}, "decision_mismatch"),
        ({"week": 6}, "week_mismatch"),
        ({"environment": "production"}, "environment_mismatch"),
        ({"run_id": "x"}, "run_mismatch"),
    ):
        fake, reader = world.reader()
        verdict = src._verify_run_receipt(
            reader, RECEIPT_BUCKET, world.uri, world.row._replace(**change)
        )
        assert blocker in verdict.blockers or "receipt_key_mismatch" in verdict.blockers


def test_legacy_attestation_is_never_a_receipt() -> None:
    legacy = receipt_world(
        receipt={"schema_version": src.LEGACY_RECEIPT_SCHEMA},
        uri="artifacts/prospective/v5/environment=preview/season=2026/week=5/legacy-attestation-v1-abc.json",
    )
    verdict, fake = legacy.verify()
    assert verdict.blockers == ("legacy_attestation_not_receipt",)
    assert len(fake.gets()) == 1
    by_key = receipt_world(uri="x/legacy-attestation-v1-0.json")
    assert by_key.verify()[0].blockers == ("legacy_attestation_not_receipt",)


def test_non_object_receipt_is_schema_unknown() -> None:
    world = receipt_world()
    raw = b"[1]"
    world.objects[world.uri] = raw
    world.row = world.row._replace(sha256=sha(raw))
    assert world.verify()[0].blockers == ("receipt_schema_unknown",)
    world.objects[world.uri] = b"{not json"
    world.row = world.row._replace(sha256=sha(b"{not json"))
    assert world.verify()[0].reason == "receipt_unparseable"


def test_artifact_digest_mismatch_blocks_and_game_not_in_artifact_is_caught() -> None:
    world = receipt_world()
    world.objects[world.artifact_key] += b"3,x\n"  # bytes differ from the signed digest
    verdict, _ = world.verify()
    assert verdict.blockers == ("prediction_artifact_digest_mismatch",)
    assert verdict.game_ids is None
    only_two = receipt_world(game_ids=(2,))
    assert only_two.verify()[0].game_ids == frozenset(
        {2}
    )  # caller applies game_mismatch


def test_artifact_without_game_id_column_or_with_junk_is_unresolved() -> None:
    for artifact, reason in (
        (b"run_id,mean\nr,1\n", "prediction_artifact_game_id_missing"),
        (b"game_id\nabc\n", "prediction_artifact_unreadable"),
        (b"\xff\xfe", "prediction_artifact_unreadable"),
    ):
        verdict, _ = receipt_world(artifact=artifact).verify()
        assert (verdict.blockers, verdict.reason) == ((), reason)


def test_held_or_absent_artifact_or_manifest_is_unresolved_and_never_fetched() -> None:
    world = receipt_world()
    verdict, fake = world.verify(deny=[world.artifact_key])
    assert (verdict.blockers, verdict.reason) == (
        (),
        "prediction_artifact_lake_object_held",
    )
    assert world.artifact_key not in [c[2] for c in fake.gets()]
    verdict, fake = world.verify(deny=[world.manifest_key])
    assert verdict.reason == "forecast_manifest_lake_object_held"
    assert world.manifest_key not in [c[2] for c in fake.gets()]
    del world.objects[world.artifact_key]
    assert world.verify()[0].reason == "prediction_artifact_lake_object_absent"


@pytest.mark.parametrize(
    ("manifest", "blockers", "reason"),
    [
        ({"run_id": "run-1", "model_id": "v5-test"}, (), None),
        ({"identity": {"run_id": "run-1"}, "model_id": "v5-test"}, (), None),
        (
            {"run_id": "other", "model_id": "v5-test"},
            ("forecast_manifest_run_mismatch",),
            None,
        ),
        (
            {"run_id": "run-1", "model_id": "v5-other"},
            ("forecast_manifest_model_mismatch",),
            None,
        ),
        (
            {
                "run_id": "run-1",
                "model_id": "v5-test",
                "inference_bundle_sha256": "e" * 64,
            },
            ("forecast_manifest_bundle_mismatch",),
            None,
        ),
        ({"run_id": "run-1"}, (), "forecast_manifest_model_unresolved"),
        ({"model_id": "v5-test"}, (), "forecast_manifest_run_unresolved"),
        (b"[1]", (), "forecast_manifest_unreadable"),
    ],
)
def test_forecast_manifest_association_blocks_only_on_definite_mismatch(
    manifest, blockers, reason
) -> None:
    verdict, _ = receipt_world(manifest=manifest).verify()
    assert (verdict.blockers, verdict.reason) == (blockers, reason)


def test_manifest_model_must_also_equal_the_registered_run_model() -> None:
    world = receipt_world()
    fake, reader = world.reader()
    row = world.row._replace(model_id="v5-registered-other")
    verdict = src._verify_run_receipt(reader, RECEIPT_BUCKET, world.uri, row)
    assert verdict.blockers == ("forecast_manifest_model_mismatch",)


def test_manifest_digest_mismatch_blocks() -> None:
    world = receipt_world()
    world.objects[world.manifest_key] = b'{"run_id": "run-1"} '
    assert world.verify()[0].blockers == ("forecast_manifest_digest_mismatch",)


def test_receipt_raw_digest_mismatch_is_a_blocker_without_digest_verification() -> None:
    world = receipt_world()
    world.objects[world.uri] += b" "
    verdict, fake = world.verify()
    assert verdict == src._Verdict(("digest_mismatch",))
    assert len(fake.gets()) == 1


# ------------------------------------------------------------------ inaccessible sources


def test_e2_held_keys_use_head_only_and_stay_not_verified() -> None:
    fake = FakeS3({("lake-bucket", "held/week9"): b"payload"})
    reader = cl.LakeReader(
        fake, {"production": "lake-bucket"}, cl.DenySet(["held/week9"])
    )
    held = {"held/week9": [(2026, 1)], "held/week10": [(2026, 2)]}
    entries, inspections, _ = src.e2_held_keys_adapter(reader.head, "lake-bucket", held)
    assert {op for op, _, _ in fake.calls} == {"head"}
    assert {(e.game_id, e.reason) for e in entries} == {
        (1, "e2_held_exists_not_downloaded"),
        (2, "e2_held_absent_on_head"),
    }
    assert all(e.status is Status.NOT_VERIFIED and e.sha256 is None for e in entries)
    assert not inspections[0].complete
    failing = cl.LakeReader(
        FailingHead({}), {"production": "lake-bucket"}, cl.DenySet()
    )
    entries, _, _ = src.e2_held_keys_adapter(failing.head, "lake-bucket", held)
    assert {e.reason for e in entries} == {"e2_held_head_failed"}


def test_e2_held_keys_still_accept_a_raw_client_for_head_only() -> None:
    bucket = FakeR2Bucket(bucket="lake-bucket")
    bucket.objects["held/week9"] = b"payload"
    operations: list[str] = []
    client = FakeR2Client(bucket, hook=lambda op, kw: operations.append(op))
    entries, _, _ = src.e2_held_keys_adapter(
        client, "lake-bucket", {"held/week9": [(2026, 1)]}
    )
    assert set(operations) == {"HeadObject"} and bucket.open_bodies == []
    assert entries[0].reason == "e2_held_exists_not_downloaded"


# ------------------------------------------------------------------ inaccessible sources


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
    assert summary["universe_totals"] == {
        "all": 5,
        "fbs_fbs": 2,
        "fbs_fcs": 1,
        "unresolved": 2,
    }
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
    assert set(json.loads(capsys.readouterr().out)) >= {
        "universe_totals",
        "conflicts",
        "incomplete_inspections",
        "orphan_evidence",
        "population_unconfirmed",
        "unverified_populations",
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
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"e2_held_keys": {"held/week9": [[2026, 1]]}}))
    monkeypatch.setenv(cli.SCOPE_ENV_VAR, cli.LIVE_SCOPE)
    monkeypatch.setattr(cli, "make_archive_reader", lambda: r2_reader(bucket))
    for var in ("CFB_R2_BUCKET", "CFB_R2_PREVIEW_BUCKET", "CFB_R2_SOURCE_BUCKET"):
        monkeypatch.setenv(var, "lake-bucket")
    lake_client = FakeS3({})
    monkeypatch.setattr(
        cli,
        "make_held_key_client",
        lambda: cl.LakeReader(lake_client, {"production": "lake-bucket"}, cl.DenySet()),
    )

    @contextlib.contextmanager
    def no_database(environment: str):
        yield None

    monkeypatch.setattr(cli, "open_neon_connection", no_database)
    # Stand-in pin reader that vouches for every pin of the loaded bundles.
    original = src.archive_adapter
    monkeypatch.setattr(
        src,
        "archive_adapter",
        lambda bundles, universe, **kw: original(
            bundles,
            universe,
            **{**kw, "lake": AllPinsOk(bundles), "lake_bucket": LAKE_BUCKET},
        ),
    )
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
