"""``scripts/ops/history_dry_run.py``: credential refusals and stage wiring (fakes only)."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest

from cks_picks_cfb.season.archive.coverage_lake import DenySet
from cks_picks_cfb.season.history import HistoryForbiddenReadError, HistoryReadPolicy
from cks_picks_cfb.season.history.adapters import (
    AdapterResult,
    EventStreamFile,
)
from cks_picks_cfb.season.history.adapters.bundles import (
    BundleRef,
    IdentityBundle,
    IdentityBundleSet,
)
from cks_picks_cfb.season.history.adapters.population import write_population
from cks_picks_cfb.season.history.events import (
    build_activation_snapshot,
    build_catalog_snapshot,
    build_forecast_recorded,
)

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "ops" / "history_dry_run.py"
POLICY = HistoryReadPolicy(held=DenySet(["lake/predictions/week09/served.parquet"]))


@pytest.fixture(scope="module")
def runner() -> Any:
    spec = importlib.util.spec_from_file_location("history_dry_run", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(__import__("os").environ):
        if name.startswith(("CFB_R2_", "CKS_")) or name.endswith("DATABASE_URL"):
            monkeypatch.delenv(name)


@pytest.mark.parametrize(
    ("stage", "variable"),
    [
        ("refs", "CFB_R2_BUCKET"),
        ("refs", "CFB_R2_LAKE_READ_ACCESS_KEY"),
        ("neon", "CFB_R2_ARCHIVE_READ_ACCESS_KEY_ID"),
        ("lake", "DATABASE_URL"),
        ("lake", "PREVIEW_DATABASE_URL"),
        ("lake", "CFB_R2_ARCHIVE_READ_SECRET_ACCESS_KEY"),
        ("r2", "DATABASE_URL"),
        ("r2", "PREVIEW_DATABASE_URL"),
        ("merge", "DATABASE_URL"),
        ("merge", "CFB_R2_BUCKET"),
    ],
)
def test_stage_refuses_to_start_with_foreign_credentials(
    runner: Any,
    stage: str,
    variable: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv(variable, "sentinel-secret-value")

    code = runner.main(["--stage", stage, "--out-dir", str(tmp_path)])

    err = capsys.readouterr().err
    assert code == 2
    assert variable in err and "sentinel-secret-value" not in err
    assert list(tmp_path.iterdir()) == []


def test_each_stage_accepts_only_its_own_credential_family(runner: Any) -> None:
    lake = {"CFB_R2_LAKE_READ_ACCESS_KEY": "x", "CFB_R2_BUCKET": "b"}
    archive = {"CFB_R2_ARCHIVE_READ_ACCESS_KEY_ID": "x"}
    database = {"DATABASE_URL": "x"}
    assert runner.foreign_credentials("lake", lake) == []
    assert runner.foreign_credentials("r2", archive) == []
    assert runner.foreign_credentials("r2", lake) == []
    assert runner.foreign_credentials("refs", database) == []
    assert runner.foreign_credentials("neon", database) == []
    assert runner.foreign_credentials("lake", {**lake, **archive}) == sorted(archive)


def test_stage_requires_its_credential_scope(
    runner: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CKS_CREDENTIAL_SCOPE", "archive-read")
    assert runner.main(["--stage", "lake", "--out-dir", str(tmp_path)]) == 2
    assert runner.STAGE_SCOPE["lake"] == "lake-read"


class RefsCursor:
    def __init__(self, rows: list[tuple[str, ...]]) -> None:
        self.rows, self.queries = rows, []

    def execute(self, query: str) -> None:
        self.queries.append(query)
        self._cols = re.findall(r" AS (\w+)", query)
        self._table = query.split(" FROM ", 1)[1].split(" WHERE ")[0].strip()

    def fetchall(self) -> list[tuple[Any, ...]]:
        if self._table == "catalog.dataset_versions":
            return self.rows
        return []


def test_refs_stage_reads_only_the_six_catalog_columns_of_one_dataset(
    runner: Any, tmp_path: Path
) -> None:
    values = {
        "dataset": "fbs_involved_games",
        "version_id": "v1",
        "uri": "lake/x.parquet",
        "content_sha": "ab" * 32,
        "state": "validated",
        "as_of": "2026-01-01",
    }
    row = tuple(values[c] for c in sorted(values))  # the projection is sorted
    cursor = RefsCursor([row])

    events, receipts = runner.refs_from_cursor(
        cursor, runner.refs_policy(POLICY.held), "2026-12-23", tmp_path
    )

    refs_query = next(q for q in cursor.queries if "catalog.dataset_versions" in q)
    assert re.findall(r" AS (\w+)", refs_query) == sorted(runner.REF_COLUMNS)
    assert refs_query.endswith("WHERE dataset = 'fbs_involved_games'")
    assert {e.payload["table"] for e in events} == {
        "season_releases", "season_release_policies", "ops.activation_history"
    }  # fmt: skip
    refs = json.loads((tmp_path / "dataset-refs.json").read_text())["refs"]
    assert [r["version_id"] for r in refs] == ["v1"]
    assert receipts["dataset_refs"]["count"] == 1


def test_default_policy_does_not_allow_catalog_dataset_versions(runner: Any) -> None:
    with pytest.raises(HistoryForbiddenReadError):
        runner.read_dataset_refs(RefsCursor([]), POLICY)


def test_merge_stage_merges_streams_into_one_ordered_file(
    runner: Any, tmp_path: Path
) -> None:
    f1 = build_forecast_recorded(
        season="2025", game_id="1", target="spread", model_id="m", model_version=None,
        run_ref="r1", values={"mean": "1.0"},
    )  # fmt: skip
    f2 = build_forecast_recorded(
        season="2025", game_id="2", target="spread", model_id="m", model_version=None,
        run_ref="r1", values={"mean": "2.0"},
    )  # fmt: skip
    EventStreamFile(tmp_path / "a.jsonl").write([f2, f1])
    EventStreamFile(tmp_path / "b.jsonl").write([f1])

    code = runner.main(
        ["--stage", "merge", "--out-dir", str(tmp_path / "out"),
         "--streams", str(tmp_path / "a.jsonl"), str(tmp_path / "b.jsonl")]
    )  # fmt: skip

    assert code == 0
    merged = EventStreamFile(tmp_path / "out" / "merged-events.jsonl").read()
    assert len(merged) == 2


def test_r2_stage_schedules_forecast_games_and_marks_preserved_pointer_runs(
    runner: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    legacy_forecast = build_forecast_recorded(
        season="2025", game_id="10", target="spread", model_id="m", model_version=None,
        run_ref="legacy-run", values={"mean": "1.0"},
    )  # fmt: skip
    catalog = [
        build_catalog_snapshot(
            table="season_releases", snapshot_label="2026-12-23", rows=[]
        ),
        build_activation_snapshot(
            table="ops.activation_history",
            snapshot_label="2026-12-23",
            rows=[
                {"activation_id": "1", "run_id": "legacy-run", "environment": "production"},
                {"activation_id": "2", "run_id": "gone-run", "environment": "production"},
            ],
        ),
    ]  # fmt: skip
    EventStreamFile(tmp_path / "refs-events.jsonl").write(catalog)
    write_population(
        tmp_path / "population.jsonl",
        [
            {"season": "2025", "game_id": "10", "week": "1", "kickoff_utc": None,
             "home_team": "A", "away_team": "B", "population": "fbs_fbs",
             "season_type": "regular", "registered": "true"},
            {"season": "2019", "game_id": "5", "week": "1", "kickoff_utc": None,
             "home_team": "A", "away_team": "B", "population": "fbs_fbs",
             "season_type": "regular", "registered": "true"},
        ],
    )  # fmt: skip
    ref = BundleRef("b1", "season-2026-run", 2026, "ab" * 32, "cd" * 32, {})
    schedule = pd.DataFrame(
        {"season": [2026], "week": [1], "game_id": [100], "home_team": ["A"],
         "away_team": ["B"], "kickoff_utc": ["2026-09-05T16:00:00Z"],
         "season_type": ["regular"], "home_classification": ["fbs"],
         "away_classification": ["fbs"]}
    )  # fmt: skip
    bundles = IdentityBundleSet((IdentityBundle(ref, schedule, pd.DataFrame()),), 0)

    import cks_picks_cfb.season.archive.coverage_sources as coverage_sources
    import cks_picks_cfb.season.archive.r2_store as r2_store
    import cks_picks_cfb.season.history.adapters.bundles as bundles_mod
    import cks_picks_cfb.season.history.adapters.legacy as legacy_mod
    import cks_picks_cfb.season.history.adapters.releases as releases_mod

    class FakeReader:
        def __enter__(self) -> FakeReader:
            return self

        def __exit__(self, *exc: object) -> None:
            return None

    monkeypatch.setattr(
        r2_store, "R2ArchiveConfig", SimpleNamespace(reader_from_env=lambda mode: None)
    )
    monkeypatch.setattr(r2_store, "R2ArchiveStoreReader", lambda config: FakeReader())
    monkeypatch.setattr(coverage_sources, "list_bundle_ids", lambda reader: ())
    monkeypatch.setattr(bundles_mod, "load_identity_bundles", lambda *a: bundles)
    monkeypatch.setattr(
        legacy_mod, "legacy_events", lambda d, p: AdapterResult((legacy_forecast,), {})
    )
    monkeypatch.setattr(
        releases_mod, "release_events", lambda *a, **k: AdapterResult((), {})
    )
    args = SimpleNamespace(
        legacy_dir=tmp_path, catalog_stream=tmp_path / "refs-events.jsonl",
        serving_export_dir=None, cfp_file=None, forecast_stream=None,
        population_file=tmp_path / "population.jsonl",
    )  # fmt: skip

    events, receipts = runner._r2(args, POLICY)

    games = {
        (e.payload["season"], e.payload["game_id"]): e.payload["fields"]
        for e in events
        if e.event_type == "schedule_game"
    }
    assert games[("2025", "10")]["population_status"] == "registered"
    assert ("2019", "5") not in games
    assert (
        games[("2026", "100")]["population_status"]
        == "classification_derived_unverified"
    )
    rows = next(
        e.payload["rows"]
        for e in events
        if e.event_type == "catalog_snapshot"
        and e.payload["table"] == "evidence_disposition"
    )
    got = {r["identity"]: (r["disposition"], r["reason"]) for r in rows}
    assert got["legacy-run"] == (
        "metadata_only",
        "pointer_run_preserved_in_legacy_archive",
    )
    assert got["gone-run"] == ("not_verified", "pointer_without_catalog_bundle_or_run")
    assert receipts["preserved_run_ids"] == ["legacy-run"]
    assert receipts["bundled_run_ids"] == ["season-2026-run"]
