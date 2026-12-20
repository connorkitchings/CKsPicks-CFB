"""Holdout inventory: lineage, timing, outcome-blindness, determinism, pin stops."""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest

from cks_picks_cfb.season.manifest import canonical, sha
from tests.season_fixtures import MemoryReader

ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "scripts/research/export_2026_holdout.py"
spec = importlib.util.spec_from_file_location("export_2026_holdout", SCRIPT)
export = importlib.util.module_from_spec(spec)
spec.loader.exec_module(export)

REAL = ROOT / "conf/season/2026"
EARLY, LATE = "2026-09-01T00:00:00+00:00", "2026-12-31T00:00:00+00:00"


class StampedReader(MemoryReader):
    """In-memory lake with object stamps; records every object fetched."""

    def __init__(self) -> None:
        super().__init__()
        self.stamps: dict[str, str] = {}
        self.fetched: list[str] = []

    def add(self, name: str, value, stamp: str = EARLY) -> dict:
        self.stamps[name] = stamp
        return super().add(name, value)

    def pin_only(self, name: str, stamp: str = EARLY) -> dict:
        """A pin whose bytes are absent: any fetch fails."""
        self.stamps[name] = stamp
        return {"uri": name, "sha256": "f" * 64}

    def read_bytes(self, path: str) -> bytes:
        self.fetched.append(path)
        return super().read_bytes(path)

    def object_metadata(self, path: str) -> dict:
        return {"last_modified": self.stamps[path]}


def games_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "game_id": [1, 2],
            "season": 2026,
            "season_type": "regular",
            "week": [0, 15],
            "home_classification": "fbs",
            "away_classification": "fbs",
            "kickoff_utc": ["2026-09-05T12:00:00Z", "2026-12-05T12:00:00Z"],
            # outcome and rating columns that must never be read
            "home_points": [31, 17],
            "away_points": [10, 20],
            "home_postgame_elo": [1500.0, 1400.0],
        }
    )


def quotes_frame(stamp_by_game: dict[int, str]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "game_id": list(stamp_by_game),
            "quote_id": [f"q{g}" for g in stamp_by_game],
            "captured_at": list(stamp_by_game.values()),
            "__captured_at": list(stamp_by_game.values()),
        }
    )


def manifest(
    reader, week_last: int, name: str, late: set[str] = frozenset(), quotes=None
):
    stamp = lambda key: LATE if key in late else EARLY  # noqa: E731
    inputs = {
        "schedule": reader.add(f"{name}/schedule", games_frame(), stamp("schedule")),
        "finals": reader.pin_only(f"{name}/finals", stamp("finals")),
        "byplay": reader.add(f"{name}/byplay", {"k": 1}, stamp("byplay")),
        "drives": reader.add(f"{name}/drives", {"k": 2}, stamp("drives")),
        "reconciliation": reader.add(f"{name}/rec", {"k": 3}, stamp("reconciliation")),
        "market_quotes": reader.add(
            f"{name}/quotes",
            quotes_frame({1: "2026-08-30T00:00:00Z", 2: "2026-12-30T00:00:00Z"})
            if quotes is None
            else quotes,
            LATE,  # a late market object must never block
        ),
    }
    cutoffs = {str(w): f"2026-10-{w + 1:02d}T00:00:00Z" for w in range(week_last + 1)}
    return {
        "schema_version": "season_revision_v1",
        "season": 2026,
        "revision_id": name,
        "captured_at": "2026-09-30T00:00:00Z",
        "pre_week_cutoffs": cutoffs,
        "inputs": inputs,
    }


@pytest.fixture
def lake():
    reader = StampedReader()
    model = {
        "model_id": "m",
        "inputs": {"priors": reader.add("model/priors", {"p": 1}, EARLY)},
    }
    revisions = {
        "w8_v1": manifest(reader, 8, "w8_v1"),
        "w16_v1": manifest(reader, 16, "w16_v1"),
    }
    return reader, revisions, model


def build(reader, revisions, model, git_times=None, near=()):
    return export.build_inventory(
        {n: canonical(r) for n, r in revisions.items()},
        canonical(model),
        reader,
        git_times or {},
        list(near),
    )


# ------------------------------------------------------------------ lineage


def test_epa_revisions_are_excluded_and_listed_with_a_reason():
    names = [
        p.stem.removeprefix("revision_manifest_")
        for p in REAL.glob("revision_manifest_w*_v*.json")
    ]
    included, excluded = export.select_lineage(names)

    assert set(excluded) == {"w16_epa_v1", "w16_epa_v2"}
    assert all(excluded.values())
    assert not set(excluded) & set(included)
    assert included[0] == "w7_v1" and included[-1] == "w16_v1" and len(included) == 17


def test_unrecognized_or_post_close_manifest_name_is_rejected():
    with pytest.raises(ValueError, match="neither in the lineage"):
        export.select_lineage(["w16_v1", "w16_epa_v3"])
    with pytest.raises(ValueError, match="past the final close"):
        export.select_lineage(["w16_v1", "w17_v1"])
    with pytest.raises(ValueError, match="final close"):
        export.select_lineage(["w15_v1"])


def test_real_week7_manifest_is_inventoried_not_rejected_and_flagged():
    raw = (REAL / "revision_manifest_w7_v1.json").read_bytes()
    section = export.manifest_section("w7_v1", raw)

    assert section["guards"]["captured_after_newest_cutoff"] is True
    assert section["manifest_sha256"] == sha(raw)


def test_week_sources_use_last_revision_and_mark_weeks_zero_to_six_retrospective():
    names = [
        p.stem.removeprefix("revision_manifest_")
        for p in REAL.glob("revision_manifest_w*_v*.json")
    ]
    included, _ = export.select_lineage(names)
    revisions = {
        n: json.loads((REAL / f"revision_manifest_{n}.json").read_bytes())
        for n in included
    }
    sources = export.week_sources(revisions)

    assert all(
        sources[w] == {"manifest": "w7_v1", "retrospective": True} for w in range(7)
    )
    assert sources[7] == {"manifest": "w7_v1", "retrospective": False}
    assert sources[8]["manifest"] == "w8_v3" and sources[11]["manifest"] == "w11_v2"
    assert sources[13]["manifest"] == "w13_v2" and sources[15]["manifest"] == "w15_v1"


# ------------------------------------------------------------------- timing


def test_timing_row_distinguishes_verified_late_and_unverifiable():
    cutoff = "2026-10-01T00:00:00Z"

    def row(stamp):
        return export.timing_row(1, "m", "i", "football_input", stamp, "b", cutoff)

    assert row("2026-09-30T00:00:00+00:00")["state"] == "verified"
    assert row("2026-10-02T00:00:00+00:00")["reason"] == "stamped after the cutoff"
    unknown = row(None)
    assert (
        unknown["state"] == "unverified"
        and unknown["reason"] == "no availability record"
    )


def test_late_football_input_blocks_and_is_named_by_week(lake):
    reader, revisions, model = lake
    revisions["w8_v1"] = manifest(reader, 8, "w8_v1", late={"byplay"})
    _, inventory = build(reader, revisions, model)

    assert inventory["verdict"]["confirmation"] == "confirmation blocked"
    assert inventory["verdict"]["inventory"] == "inventory complete"
    assert inventory["verdict"]["affected"]["8"] == ["byplay"]
    assert inventory["verdict"]["remediation_options"]


def test_missing_availability_record_is_listed_not_passed(lake):
    reader, revisions, model = lake
    revisions["w8_v1"]["score_reconciliation_exceptions"] = {
        "uri": "conf/x.json",
        "sha256": "e" * 64,
    }
    _, inventory = build(reader, revisions, model, git_times={"e" * 64: None})

    assert "score_reconciliation_exceptions" in inventory["verdict"]["affected"]["8"]


def test_all_inputs_in_time_is_eligible_and_late_market_never_blocks(lake):
    reader, revisions, model = lake
    export_manifest, inventory = build(reader, revisions, model)
    # every week's cutoff is in October, the football objects are stamped September
    # except the retrospective manifest capture; market objects are stamped December.
    weeks = {r["week"]: r for r in inventory["coverage_table"]}

    assert weeks[0]["quotes"]["fbs_vs_fbs"] == {"lined": 1, "total": 1}
    assert weeks[15]["quotes"]["fbs_vs_fbs"] == {
        "lined": 0,
        "total": 1,
    }  # late quote kept missing
    assert weeks[15]["quotes"]["late_rows_excluded"] == 1
    assert inventory["verdict"]["confirmation"] == "confirmation-eligible"
    assert export_manifest["excluded_manifests"] == {}


# --------------------------------------------------------- outcome blindness


def test_outcomes_are_never_fetched_and_scores_never_appear(lake):
    reader, revisions, model = lake
    export_manifest, inventory = build(reader, revisions, model)
    text = json.dumps(inventory) + json.dumps(export_manifest)

    assert not any(uri.endswith("/finals") for uri in reader.fetched)
    for forbidden in ("home_points", "away_points", "elo"):
        assert forbidden not in text
    assert not set(export.SCHEDULE_COLUMNS) & {"home_points", "away_points"}
    assert inventory["coverage_table"][0]["outcomes"]["read"] == "hash only, never read"


# ------------------------------------------------------------------ pin stops


def test_pin_with_changed_hash_stops_the_inventory(lake):
    reader, revisions, model = lake
    revisions["w8_v1"]["inputs"]["byplay"]["sha256"] = "0" * 64

    with pytest.raises(export.PinError, match="input checksum changed") as stop:
        build(reader, revisions, model)
    assert stop.value.evidence["input"] == "byplay"


def test_unresolvable_pin_stops_the_inventory_and_names_it(lake):
    reader, revisions, model = lake
    revisions["w16_v1"]["inputs"]["drives"] = {"uri": "gone/drives", "sha256": "1" * 64}

    with pytest.raises(export.PinError) as stop:
        build(reader, revisions, model)
    assert stop.value.evidence["manifest"] == "w16_v1"
    assert stop.value.evidence["uri"] == "gone/drives"


def test_exceptions_pin_absent_from_history_stops(lake):
    reader, revisions, model = lake
    revisions["w8_v1"]["score_reconciliation_exceptions"] = {
        "uri": "conf/x.json",
        "sha256": "d" * 64,
    }

    with pytest.raises(export.PinError, match="repository history"):
        build(reader, revisions, model, git_times={})


# -------------------------------------------------------------- determinism


def test_two_runs_write_identical_hashes(lake, tmp_path):
    reader, revisions, model = lake
    first = export.write_outputs(tmp_path / "a", *build(reader, revisions, model))
    second = export.write_outputs(
        tmp_path / "b", *build(reader, copy.deepcopy(revisions), model)
    )

    assert first == second
    assert export.compare_runs(tmp_path / "a", tmp_path / "b")["identical"] is True
    assert (tmp_path / "a/SHA256SUMS").read_text() == (
        tmp_path / "b/SHA256SUMS"
    ).read_text()


# ------------------------------------------------------------------ exposure


def test_exposure_audit_shares_only_the_v5_forecast():
    audit = export.exposure_audit()

    assert all(
        shared == ["v5_forecast"] for shared in audit["shared_with_exposed"].values()
    )
    assert set(audit["exposed_candidates"]) == {
        "baseline",
        "B1s",
        "B3",
        "P1",
        "P2",
        "P3",
        "P4",
    }
    assert "public" in export.comparator_disclosure()["statement"]


# ------------------------------------------------------------ near-kickoff


def test_near_kickoff_captures_are_listed_only_as_analysis_only(lake):
    reader, revisions, model = lake
    capture = {"capture_id": "c1", "uri": "bronze/nk", "sha256": "b" * 64}
    _, inventory = build(reader, revisions, model, near=[capture])

    assert inventory["analysis_only"]["near_kickoff_captures"] == [capture]


def test_near_kickoff_capture_that_is_a_pinned_input_is_rejected(lake):
    reader, revisions, model = lake
    pinned = revisions["w8_v1"]["inputs"]["byplay"]["uri"]

    with pytest.raises(ValueError, match="pinned input"):
        build(reader, revisions, model, near=[{"capture_id": "c1", "uri": pinned}])


def test_quote_at_or_after_kickoff_does_not_count_even_before_the_cutoff():
    games = games_frame().iloc[[0]]  # kickoff 2026-09-05T12:00Z
    quotes = quotes_frame({1: "2026-09-05T13:00:00Z"})

    coverage = export.quote_coverage(games, quotes, "2026-09-06T00:00:00Z")

    assert coverage["fbs_vs_fbs"] == {"lined": 0, "total": 1}
    assert coverage["late_rows_excluded"] == 1
