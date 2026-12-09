"""Behavior tests for the EPA possession lab stage (``scripts/research/cfbfastr_epa_possession.py``).

The three committed fixture games stand in for the 2021 population. The pilot receipt is built
synthetically in a temporary lab root; no real lab data is read.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.epa.model import REPO_ROOT
from cks_picks_cfb.features.byplay.enrichment import allplays_to_byplay
from cks_picks_cfb.ratings_lab.artifacts import ResearchArtifact, canonical_json
from scripts.research import cfbfastr_epa_pilot as pilot
from scripts.research import cfbfastr_epa_possession as stage
from scripts.research import repeatable_signals as screen

KEYS = ["season", "game_id", "source_play_id"]
_TEXT = ("game_id", "source_play_id", "play_id", "drive_id", "play_type", "play_text")


@pytest.fixture(scope="module")
def v2() -> pd.DataFrame:
    raw = pd.read_csv(
        REPO_ROOT / "tests/fixtures/epa/epa_sequences_input.csv",
        dtype=dict.fromkeys(_TEXT, str),
        keep_default_na=False,
        na_values=[""],
    ).astype({"game_id": "int64"})
    frame = allplays_to_byplay(raw, nullable_ppa=True, play_identity="byplay_v2")
    return frame.assign(week=1)


def make_companion(v2: pd.DataFrame, *, hole: bool = True) -> pd.DataFrame:
    """Deterministic EPA: scrimmage plays eligible; two eligible plays valueless."""
    eligible = (v2["st"] == 0).to_numpy()
    epa = np.where(eligible, np.sin(np.arange(len(v2))), np.nan)
    if hole:
        holes = np.flatnonzero(eligible)[[10, 200]]
        epa[holes] = np.nan
    return pd.DataFrame(
        {
            "season": v2["season"].astype("int64").to_numpy(),
            "game_id": v2["game_id"].astype("int64").to_numpy(),
            "source_play_id": v2["source_play_id"].astype(str).to_numpy(),
            "ppa": v2["ppa"].to_numpy(),
            "ep_before": np.where(eligible, 1.0, np.nan),
            "ep_after": 0.0,
            "epa": epa,
            "epa_eligible": eligible,
            "epa_missing_reason": np.where(eligible & np.isnan(epa), "no_state", None),
            "epa_model_version": "m",
        }
    )


def make_silver(v2: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "season": v2["season"].astype("int64"),
            "game_id": v2["game_id"].astype("int64"),
            "play_id": v2["source_play_id"].astype(str),
            "yards_to_goal": v2["yards_to_goal"].astype("int64"),
        }
    )


@pytest.fixture
def lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    state = {"sha": "a" * 40, "dirty": False, "root": tmp_path}

    def fake_git(*args):
        if args[0] == "status":
            return b" M scripts/x.py\n" if state["dirty"] else b""
        if args[0] == "rev-parse":
            return state["sha"].encode()
        raise AssertionError(args)

    for name in list(os.environ):
        if name.startswith("CFB_R2_LAB_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("CFB_LAB_LOCAL_ROOT", str(tmp_path))
    monkeypatch.setattr(stage.benchmarks, "_git", fake_git)
    return state


def _storage():
    return stage.benchmarks._local_storage()


def write_receipt(
    v2: pd.DataFrame,
    companion: pd.DataFrame,
    *,
    v2_sha: str = "1" * 64,
    figures: dict | None = None,
    **meta,
) -> dict:
    """A pilot-format receipt in the lab root; figures default to the pilot's own recount."""
    storage = _storage()
    name = stage.PREDECESSOR_IDENTITY
    base = f"{stage.RUNS}/{name}"
    report = write_receipt_report(v2, companion)
    if figures:
        possessions = report["completeness"]["possessions"]
        possessions["incomplete"] = figures.get("incomplete", possessions["incomplete"])
    children = [
        storage.write(
            key=f"{base}/{pilot.COMPANION_FILE}", data=pilot._frame_bytes(companion)
        ),
        storage.write(key=f"{base}/{pilot.REPORT_JSON}", data=canonical_json(report)),
    ]
    metadata = {
        "identity": name,
        "stage": "regular-season",
        "season": 2021,
        "passed": True,
        "games": sorted(int(g) for g in v2["game_id"].unique()),
        "rows": len(companion),
        "pins": {
            "byplay_v2": {"path": "v2.parquet", "sha256": v2_sha, "rows": len(v2)},
            "silver_plays": {"path": "plays.parquet", "sha256": "2" * 64},
        },
        **meta,
    }
    ref = storage.publish_stage(
        stage=pilot.STAGE_NAME, identity=name, children=children, metadata=metadata
    )
    return {"ref": ref, "report": report}


def write_receipt_report(v2: pd.DataFrame, companion: pd.DataFrame) -> dict:
    frame = v2[[*KEYS, "drive_id", "offense"]].merge(
        companion[[*KEYS, "epa", "epa_eligible"]], on=KEYS
    )
    return screen._json(
        {
            "completeness": pilot.completeness(frame),
            "exclusion_policies": pilot.exclusion_policies(frame),
        }
    )


def run(v2, silver, **kwargs):
    return stage.run_stage(loader=lambda pins: (v2, silver), **kwargs)


@pytest.fixture
def setup(lab, v2):
    companion = make_companion(v2)
    contract = stage.receipt_figures(write_receipt_report(v2, companion))
    write_receipt(v2, companion)
    return {"companion": companion, "silver": make_silver(v2), "contract": contract}


def _files(lab: dict) -> list[Path]:
    return [p for p in lab["root"].rglob("*") if p.is_file()]


# --- happy path and report ---------------------------------------------------------------


def test_stage_reproduces_pilot_figures_and_writes_children(lab, v2, setup) -> None:
    result = run(v2, setup["silver"], contract=setup["contract"])

    assert result["passed"] is True
    assert result["identity"].startswith("epa-possession-2021-")
    run_dir = lab["root"] / "output" / Path(result["stage_key"]).parent
    assert sorted(p.name for p in run_dir.iterdir()) == sorted(
        [
            "epa-possession.json",
            "possessions.parquet",
            "plays.parquet",
            "team_games.parquet",
            "report.json",
            "report.md",
        ]
    )
    plays = pd.read_parquet(run_dir / "plays.parquet")
    companion = setup["companion"]
    assert len(plays) == len(companion)
    assert plays[KEYS].equals(plays[KEYS].sort_values(KEYS).reset_index(drop=True))
    assert plays["retained"].sum() == result["retained_plays"]
    assert (plays["contribution"][~plays["retained"]] == 0).all()
    assert set(plays["epa_field_position_bin"]) <= set(stage.BINS)


def test_report_records_counts_mirror_bins_and_diagnostics(lab, v2, setup) -> None:
    result = run(v2, setup["silver"], contract=setup["contract"])
    run_dir = lab["root"] / "output" / Path(result["stage_key"]).parent
    report = json.loads((run_dir / "report.json").read_text())
    markdown = (run_dir / "report.md").read_text()

    assert report["final_score_cap_exercised"] is False
    assert report["status_counts"]["possessions"]["incomplete"] >= 1
    assert report["status_counts"]["possessions"]["zero_eligible"] >= 1
    assert report["status_counts"]["plays"]["retained"] == report["retained_plays"]
    assert report["teams"] >= 2 and report["distinct_offense_team_games_retained"] == 6
    sums = report["mirror"]["sums"]
    assert sums["offense"] == sums["defense"]
    bins = report["field_position"]["coverage_by_bin"]
    assert set(bins) == set(stage.BINS)
    assert (
        sum(b["plays"] for b in bins.values())
        == report["status_counts"]["plays"]["eligible"]
    )
    assert report["field_position"]["red_zone_concordance"]["disagreements"] == 0
    assert report["field_position"]["mean_ep_before_by_bin"]["diagnostic_only"] is True
    assert "diagnostic only" in markdown
    assert "final-score cap exercised: False" in markdown


def test_rerun_returns_identical_stage(lab, v2, setup) -> None:
    first = run(v2, setup["silver"], contract=setup["contract"])
    before = {p: p.read_bytes() for p in _files(lab)}
    second = run(v2, setup["silver"], contract=setup["contract"])

    assert first == second
    assert {p: p.read_bytes() for p in _files(lab)} == before


# --- identity ---------------------------------------------------------------------------


def _predecessor(v2, companion, **kwargs):
    write_receipt(v2, companion, **kwargs)
    return stage.load_predecessor(_storage())


def test_identity_changes_with_code_sha_and_each_pin(lab, v2) -> None:
    companion = make_companion(v2)
    base = _predecessor(v2, companion)
    pins = stage.stage_pins(base)
    identity = stage.stage_identity(pins, "a" * 40)

    assert identity == stage.stage_identity(pins, "a" * 40)
    assert identity != stage.stage_identity(pins, "b" * 40)
    for pin in ("byplay_v2", "silver_plays", "pilot_receipt"):
        changed = {**pins, pin: {**pins[pin], "sha256": "f" * 64}}
        assert identity != stage.stage_identity(changed, "a" * 40)


def test_identity_follows_pilot_receipt_content(lab, v2, tmp_path) -> None:
    companion = make_companion(v2)
    first = _predecessor(v2, companion).sha256
    # A different receipt body (new byplay_v2 pin) has a different SHA-256, hence identity.
    other = tmp_path / "other"
    other.mkdir()
    os.environ["CFB_LAB_LOCAL_ROOT"] = str(other)
    try:
        second = _predecessor(v2, companion, v2_sha="9" * 64).sha256
    finally:
        os.environ["CFB_LAB_LOCAL_ROOT"] = str(lab["root"])
    assert first != second


# --- predecessor validation --------------------------------------------------------------


def test_missing_receipt_is_refused(lab) -> None:
    with pytest.raises(stage.PossessionStageError, match="not found"):
        stage.load_predecessor(_storage())


@pytest.mark.parametrize(
    ("meta", "message"),
    [
        ({"passed": False}, "did not pass"),
        ({"stage": "week5"}, "not a regular-season receipt"),
        (
            {"identity": "epa-pilot-2021-regular-season-other"},
            "does not describe itself",
        ),
        ({"season": 2022}, "not for season"),
        ({"games": []}, "no unique game list"),
        ({"games": [1, 1]}, "no unique game list"),
        ({"rows": 7}, "row count differs"),
    ],
)
def test_receipt_that_does_not_qualify_is_refused(lab, v2, meta, message) -> None:
    write_receipt(v2, make_companion(v2), **meta)
    with pytest.raises(stage.PossessionStageError, match=message):
        stage.load_predecessor(_storage())


def test_receipt_with_tampered_child_is_refused(lab, v2) -> None:
    write_receipt(v2, make_companion(v2))
    child = (
        lab["root"]
        / "output"
        / stage.RUNS
        / stage.PREDECESSOR_IDENTITY
        / pilot.COMPANION_FILE
    )
    child.write_bytes(child.read_bytes() + b"x")
    with pytest.raises(ValueError, match="checksum mismatch"):
        stage.load_predecessor(_storage())


# --- play-key stop gate ------------------------------------------------------------------


def _play_map(companion: pd.DataFrame) -> pd.DataFrame:
    return companion[KEYS].assign(
        possession_id="p", drive_id="d", offense="A", defense="B"
    )


def test_key_sets_equal_pass(v2) -> None:
    companion = make_companion(v2)
    counts = stage.require_play_key_sets(companion, v2, _play_map(companion))
    assert counts["unique_equal"] and counts["ledger_rows"] == len(companion)


def test_extra_ledger_key_is_refused(v2) -> None:
    companion = make_companion(v2)
    play_map = _play_map(companion)
    extra = play_map.iloc[[0]].assign(source_play_id="not-a-play")
    with pytest.raises(stage.PossessionStageError, match="absent from companion"):
        stage.require_play_key_sets(
            companion, v2, pd.concat([play_map, extra], ignore_index=True)
        )


def test_missing_mapping_is_refused(v2) -> None:
    companion = make_companion(v2)
    with pytest.raises(stage.PossessionStageError, match="absent from ledger"):
        stage.require_play_key_sets(companion, v2, _play_map(companion).iloc[1:])


def test_duplicate_mapping_is_refused(v2) -> None:
    companion = make_companion(v2)
    play_map = _play_map(companion)
    with pytest.raises(stage.PossessionStageError, match="duplicate play keys"):
        stage.require_play_key_sets(
            companion, v2, pd.concat([play_map, play_map.iloc[[0]]], ignore_index=True)
        )


def test_ledger_that_loses_a_play_stops_the_stage_without_writing(
    lab, v2, setup, monkeypatch
) -> None:
    real = stage.build_possession_ledger

    def lossy(**kwargs):
        possessions, scoring = real(**kwargs)
        ids = json.loads(possessions.loc[0, "source_play_ids"])
        possessions.loc[0, "source_play_ids"] = json.dumps(ids[:-1])
        return possessions, scoring

    monkeypatch.setattr(stage, "build_possession_ledger", lossy)
    before = _files(lab)
    with pytest.raises(stage.PossessionStageError, match="absent from ledger"):
        run(v2, setup["silver"], contract=setup["contract"])
    assert _files(lab) == before


def test_companion_play_absent_from_v2_is_refused(lab, v2) -> None:
    companion = make_companion(v2)
    extra = companion.iloc[[0]].assign(source_play_id="ghost")
    write_receipt(v2, pd.concat([companion, extra], ignore_index=True))
    with pytest.raises(stage.PossessionStageError, match="absent from byplay_v2"):
        run(v2, make_silver(v2), contract=None)


# --- hard-check failures -----------------------------------------------------------------


def test_figure_differing_from_receipt_fails_and_writes_nothing(lab, v2) -> None:
    write_receipt(v2, make_companion(v2), figures={"incomplete": 99})
    before = _files(lab)
    with pytest.raises(stage.PossessionStageError, match="reproduces_pilot"):
        run(v2, make_silver(v2), contract=None)
    assert _files(lab) == before


def test_contract_figures_are_enforced(lab, v2, setup) -> None:
    # The synthetic data cannot equal the 2021 contract figures.
    with pytest.raises(stage.PossessionStageError, match="reproduces_pilot"):
        run(v2, setup["silver"])


def test_red_zone_disagreement_fails(lab, v2, setup) -> None:
    silver = setup["silver"].copy()
    flagged = v2.loc[v2["red_zone"] == 1, "source_play_id"].iloc[0]
    silver.loc[silver["play_id"] == flagged, "yards_to_goal"] = 60
    with pytest.raises(stage.PossessionStageError, match="red_zone_concordance"):
        run(v2, silver, contract=setup["contract"])


def test_invalid_and_unknown_bins_are_reported_not_compared(v2) -> None:
    companion = make_companion(v2)
    silver = make_silver(v2).iloc[5:]  # five plays unknown to Silver
    silver.loc[silver.index[0], "yards_to_goal"] = 0  # invalid
    plays = stage.silver_field_position(companion, silver)
    result = stage.red_zone_concordance(plays, v2)

    assert result["not_compared"]["unknown"]["rows"] == 5
    assert result["not_compared"]["invalid"]["rows"] == 1
    assert result["valid_rows"] == len(v2) - 6
    assert result["passed"] is True


def test_broken_mirror_fails(lab, v2, setup, monkeypatch) -> None:
    real = stage.team_game_components

    def broken(plays, possessions):
        out = real(plays, possessions)
        out.loc[out["role"] == "defense", "retained_plays"] += 1
        return out

    monkeypatch.setattr(stage, "team_game_components", broken)
    with pytest.raises(stage.PossessionStageError, match="mirror"):
        run(v2, setup["silver"], contract=setup["contract"])


# --- guards ------------------------------------------------------------------------------


def test_season_other_than_2021_is_refused(lab, v2, setup) -> None:
    before = _files(lab)
    with pytest.raises(stage.PossessionStageError, match="2021 only"):
        run(v2, setup["silver"], season=2022)
    assert _files(lab) == before


def test_dirty_tree_is_refused(lab, v2, setup) -> None:
    lab["dirty"] = True
    before = _files(lab)
    with pytest.raises(RuntimeError, match="not clean"):
        run(v2, setup["silver"], contract=setup["contract"])
    assert _files(lab) == before


def test_r2_lab_variable_refuses_before_any_read(
    lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CFB_R2_LAB_BUCKET", "bucket")

    def forbidden(pins):
        raise AssertionError("inputs were read")

    with pytest.raises(RuntimeError, match="Local lab storage required"):
        stage.run_stage(loader=forbidden)


def test_changed_code_sha_gives_a_new_identity(lab, v2, setup) -> None:
    first = run(v2, setup["silver"], contract=setup["contract"])
    lab["sha"] = "b" * 40
    second = run(v2, setup["silver"], contract=setup["contract"])
    assert first["identity"] != second["identity"]
    assert first["retained_plays"] == second["retained_plays"]


def test_children_are_checksum_verified_on_reopen(lab, v2, setup) -> None:
    result = run(v2, setup["silver"], contract=setup["contract"])
    ref, payload = _storage().stage_at(result["stage_key"])
    assert payload["metadata"]["final_score_cap_exercised"] is False
    assert {c["key"].rsplit("/", 1)[1] for c in payload["children"]} >= {
        "possessions.parquet",
        "plays.parquet",
        "team_games.parquet",
    }
    assert isinstance(ResearchArtifact(**payload["children"][0]), ResearchArtifact)
