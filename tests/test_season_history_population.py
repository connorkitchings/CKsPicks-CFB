"""Lake population projection and the schedule events it feeds (synthetic data only)."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import pandas as pd
import pytest

from cks_picks_cfb.season.archive.coverage_sources import lake_uri_for
from cks_picks_cfb.season.history.adapters.bundles import (
    BundleRef,
    IdentityBundle,
    IdentityBundleSet,
)
from cks_picks_cfb.season.history.adapters.population import (
    lake_population,
    load_population,
    read_dataset_refs,
    write_population,
)
from cks_picks_cfb.season.history.adapters.schedule import schedule_events
from cks_picks_cfb.season.history.errors import HistoryValidationError

BUCKET = "lake-bucket-fake"
MODEL_SHA = "ab" * 32


def _frame(rows: list[tuple[int, int, str, str]], **extra: object) -> pd.DataFrame:
    """``(season, game_id, population, season_type)`` rows with identity columns."""
    return pd.DataFrame(
        {
            "season": [r[0] for r in rows],
            "game_id": [r[1] for r in rows],
            "week": [1] * len(rows),
            "kickoff_utc": ["2025-08-30T16:00:00Z"] * len(rows),
            "home_team": ["A"] * len(rows),
            "away_team": ["B"] * len(rows),
            "population": [r[2] for r in rows],
            "season_type": [r[3] for r in rows],
            **{k: [v] * len(rows) for k, v in extra.items()},
        }
    )


def _parquet(frame: pd.DataFrame) -> bytes:
    buffer = io.BytesIO()
    frame.to_parquet(buffer, index=False)
    return buffer.getvalue()


class FakeLake:
    def __init__(self, objects: dict[str, bytes]) -> None:
        self.objects = {lake_uri_for(BUCKET, k): v for k, v in objects.items()}
        self.reads: list[str] = []

    def read_bytes(self, uri: str) -> bytes:
        self.reads.append(uri)
        return self.objects[uri]


def _ref(
    version: str, key: str, data: bytes, *, as_of: str, state: str = "validated"
) -> dict[str, str]:
    return {
        "dataset": "fbs_involved_games",
        "version_id": version,
        "uri": key,
        "content_sha": hashlib.sha256(data).hexdigest(),
        "state": state,
        "as_of": as_of,
    }


def test_population_projects_identity_columns_only_and_verifies_digest() -> None:
    data = _parquet(
        _frame([(2025, 1, "fbs_fbs", "regular")], home_points=99, away_points=3)
    )
    lake = FakeLake({"lake/a.parquet": data})

    rows, receipts = lake_population(
        lake, [_ref("v1", "lake/a.parquet", data, as_of="2026-01-01")], bucket=BUCKET
    )

    assert [r["population"] for r in rows] == ["fbs_fbs"]
    assert not any("points" in k for r in rows for k in r)
    assert rows[0]["registered"] == "true"
    assert receipts["games_by_season_population"] == {"2025/fbs_fbs": 1}


def test_population_digest_mismatch_contributes_no_games_and_is_reported() -> None:
    data = _parquet(_frame([(2025, 1, "fbs_fbs", "regular")]))
    ref = _ref("v1", "lake/a.parquet", data, as_of="2026-01-01")
    ref["content_sha"] = "0" * 64

    rows, receipts = lake_population(
        FakeLake({"lake/a.parquet": data}), [ref], bucket=BUCKET
    )

    assert rows == []
    assert receipts["refs_unread_by_cause"] == {"digest_mismatch": 1}
    assert receipts["refs_unread"] == {"v1": "digest_mismatch"}


def test_population_skips_unvalidated_refs_and_newest_version_wins_with_conflict() -> (
    None
):
    old = _parquet(_frame([(2025, 1, "fbs_fcs", "regular")]))
    new = _parquet(_frame([(2025, 1, "fbs_fbs", "regular")]))
    draft = _parquet(_frame([(2025, 2, "fbs_fbs", "regular")]))
    lake = FakeLake(
        {"lake/o.parquet": old, "lake/n.parquet": new, "lake/d.parquet": draft}
    )
    refs = [
        _ref("v2", "lake/n.parquet", new, as_of="2026-02-01"),
        _ref("v1", "lake/o.parquet", old, as_of="2026-01-01"),
        _ref("v3", "lake/d.parquet", draft, as_of="2026-03-01", state="draft"),
    ]

    rows, receipts = lake_population(lake, refs, bucket=BUCKET)

    assert [(r["game_id"], r["population"]) for r in rows] == [("1", "fbs_fbs")]
    assert receipts["population_conflicts"] == 1
    assert receipts["refs_unread_by_cause"] == {"ref_state_not_validated": 1}
    assert len(lake.reads) == 2


def test_population_file_round_trips_and_rejects_duplicates(tmp_path: Path) -> None:
    data = _parquet(
        _frame([(2025, 2, "fbs_fbs", "regular"), (2025, 1, "fbs_fcs", "postseason")])
    )
    rows, _ = lake_population(
        FakeLake({"lake/a.parquet": data}),
        [_ref("v1", "lake/a.parquet", data, as_of="2026-01-01")],
        bucket=BUCKET,
    )
    path = tmp_path / "population.jsonl"
    write_population(path, reversed(rows))

    loaded = load_population(path)

    assert sorted(loaded) == [(2025, 1), (2025, 2)]
    assert loaded[(2025, 1)]["season_type"] == "postseason"
    path.write_text(path.read_text() * 2)
    with pytest.raises(HistoryValidationError):
        load_population(path)


def test_dataset_refs_file_with_foreign_dataset_is_refused(tmp_path: Path) -> None:
    ref = _ref("v1", "k", b"x", as_of="t")
    path = tmp_path / "dataset-refs.json"
    path.write_text(json.dumps({"refs": [{**ref, "dataset": "game_outcomes"}]}))
    with pytest.raises(HistoryValidationError):
        read_dataset_refs(path)


# ------------------------------------------------------------------ schedule population


def _bundle_set(classified: bool = True) -> IdentityBundleSet:
    ref = BundleRef("b1", "season-2026-run", 2026, MODEL_SHA, "cd" * 32, {})
    schedule = pd.DataFrame(
        {
            "season": [2026, 2026],
            "week": [1, 1],
            "game_id": [100, 101],
            "home_team": ["A", "C"],
            "away_team": ["B", "D"],
            "kickoff_utc": ["2026-09-05T16:00:00Z"] * 2,
            "season_type": ["regular", "regular"],
            "home_classification": ["fbs", "fbs"],
            "away_classification": ["fbs", "fbs"],
        }
    )
    predictions = pd.DataFrame(
        {
            "season": [2026],
            "game_id": [100],
            "target": ["margin"],
            "mean": [1.0],
            "variance": [2.0],
        }
    )
    return IdentityBundleSet((IdentityBundle(ref, schedule, predictions),), 0)


def _population(rows: list[tuple[int, int, str, str]]) -> dict:
    return {
        (s, g): {
            "season": str(s), "game_id": str(g), "week": "1", "kickoff_utc": "2025-08-30T16:00:00Z",
            "home_team": "A", "away_team": "B", "population": pop, "season_type": st,
        }
        for s, g, pop, st in rows
    }  # fmt: skip


def test_2026_population_is_fbs_fbs_but_classification_derived_unverified() -> None:
    result = schedule_events(_bundle_set())

    fields = {e.payload["game_id"]: e.payload["fields"] for e in result.events}
    assert {f["population"] for f in fields.values()} == {"fbs_fbs"}
    assert {f["population_status"] for f in fields.values()} == {
        "classification_derived_unverified"
    }
    assert {f["season_type"] for f in fields.values()} == {"regular"}
    assert result.receipts["games_by_population_status"] == {
        "classification_derived_unverified": 2
    }


def test_cfp_games_keep_their_pins_status_and_existing_identity_wins_on_overlap() -> (
    None
):
    cfp = json.dumps(
        {"season": 2026, "games": [
            {"gameId": 100, "homeTeam": "X", "awayTeam": "Y"},
            {"gameId": 900, "homeTeam": "E", "awayTeam": "F"},
        ]}
    ).encode()  # fmt: skip

    result = schedule_events(_bundle_set(), (cfp, hashlib.sha256(cfp).hexdigest()))

    fields = {e.payload["game_id"]: e.payload["fields"] for e in result.events}
    assert fields["100"]["home_team"] == "A"  # the bundle identity, not the CFP file
    assert fields["100"]["population_status"] == "classification_derived_unverified"
    assert fields["900"]["population"] == "cfp_2026"
    assert fields["900"]["season_type"] == "postseason"
    assert fields["900"]["population_status"] == "cfp_2026_pins_not_verified"
    assert result.receipts["cfp_games_overlapping_existing"] == 1
    assert result.receipts["cfp_games_added"] == 1


def test_forecast_games_get_registered_identity_and_old_seasons_are_not_emitted() -> (
    None
):
    registered = _population(
        [(2025, 10, "fbs_fbs", "regular"), (2025, 11, "fbs_fcs", "regular"),
         (2019, 5, "fbs_fbs", "postseason")]
    )  # fmt: skip

    result = schedule_events(
        _bundle_set(),
        population=registered,
        forecast_games={(2025, 10), (2025, 11), (2025, 12)},
    )

    fields = {
        (e.payload["season"], e.payload["game_id"]): e.payload["fields"]
        for e in result.events
    }
    assert fields[("2025", "10")]["population_status"] == "registered"
    assert fields[("2025", "11")]["population"] == "fbs_fcs"
    assert ("2019", "5") not in fields  # 2015-2024 identities are not emitted
    assert ("2025", "12") not in fields  # a forecast game with no registered identity
    assert result.receipts["forecast_games_without_schedule_by_season"] == {"2025": 1}
    assert result.receipts["registered_games_not_emitted"] == 1


def test_registered_population_wins_over_bundle_classification() -> None:
    registered = _population([(2026, 100, "fbs_fcs", "regular")])

    result = schedule_events(_bundle_set(), population=registered)

    fields = {e.payload["game_id"]: e.payload["fields"] for e in result.events}
    assert fields["100"]["population"] == "fbs_fcs"
    assert fields["100"]["population_status"] == "registered"
    assert fields["101"]["population_status"] == "classification_derived_unverified"
