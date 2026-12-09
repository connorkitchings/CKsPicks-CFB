"""Behavior tests for the EPA team lab stage (``scripts/research/cfbfastr_epa_team.py``).

A small synthetic league stands in for 2021: the Increment 6 receipt is built from the real
Increment 6 aggregation functions in a temporary lab root; no real lab data is read.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.epa.aggregate import (
    play_components,
    possession_components,
    team_game_components,
)
from cks_picks_cfb.epa.team_metrics import season_snapshots, team_game_metrics
from cks_picks_cfb.ratings_lab.artifacts import canonical_json
from scripts.research import cfbfastr_epa_pilot as pilot
from scripts.research import cfbfastr_epa_possession as possession
from scripts.research import cfbfastr_epa_team as stage

# (game_id, week, home, away)
GAMES = [(101, 1, "A", "B"), (102, 2, "A", "C"), (103, 3, "B", "C")]


def build_league() -> dict:
    """Increment 6 style frames and a byplay_v2 for the synthetic games."""
    rows, play_map, v2 = [], [], []
    n = 0
    for game_id, week, home, away in GAMES:
        for offense, defense in ((home, away), (away, home)):
            for drive in (1, 2):
                pid = f"{game_id}-{offense}-{drive}"
                for k in range(3):
                    n += 1
                    play = str(n)
                    # One valueless eligible play makes game 101's A drive 2 incomplete.
                    hole = game_id == 101 and offense == "A" and drive == 2 and k == 0
                    rows.append(
                        {
                            "season": 2021,
                            "game_id": game_id,
                            "source_play_id": play,
                            "epa": np.nan if hole else float(np.sin(n)),
                            "epa_eligible": True,
                        }
                    )
                    play_map.append(
                        {
                            "season": 2021,
                            "game_id": game_id,
                            "source_play_id": play,
                            "possession_id": pid,
                            "drive_id": f"d{drive}",
                            "offense": offense,
                            "defense": defense,
                        }
                    )
                    v2.append(
                        {
                            "season": 2021,
                            "game_id": game_id,
                            "source_play_id": play,
                            "week": week,
                            "down": k + 1,
                            "dropback": int(k % 2 == 0),
                            "rush_attempt": int(k % 2 == 1),
                        }
                    )
    plays = play_components(pd.DataFrame(rows), pd.DataFrame(play_map))
    possessions = possession_components(plays)
    return {
        "plays": plays[
            [
                "season",
                "game_id",
                "source_play_id",
                "possession_id",
                "epa",
                "epa_eligible",
                "possession_status",
                "retained",
                "contribution",
            ]
        ],
        "possessions": possessions,
        "team_games": team_game_components(plays, possessions),
        "v2": pd.DataFrame(v2),
    }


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


def write_receipt(league: dict, **meta):
    """An Increment 6 format receipt in the lab root; returns its stage reference."""
    storage = _storage()
    name = stage.PREDECESSOR_IDENTITY
    base = f"{stage.RUNS}/{name}"
    children = [
        storage.write(key=f"{base}/{file}", data=pilot._frame_bytes(league[key]))
        for file, key in (
            (possession.PLAYS_FILE, "plays"),
            (possession.POSSESSIONS_FILE, "possessions"),
            (possession.TEAM_GAMES_FILE, "team_games"),
        )
    ]
    metadata = {
        "identity": name,
        "stage": possession.STAGE_NAME,
        "season": 2021,
        "passed": True,
        "pins": {"byplay_v2": {"path": "v2.parquet", "sha256": "1" * 64}},
        **meta,
    }
    return storage.publish_stage(
        stage=possession.STAGE_NAME,
        identity=name,
        children=children,
        metadata=metadata,
    )


@pytest.fixture
def league() -> dict:
    return build_league()


@pytest.fixture
def setup(lab, league) -> dict:
    ref = write_receipt(league)
    return {"sha": ref.sha256, "league": league}


def run(setup, **kwargs):
    kwargs.setdefault("contract", None)
    kwargs.setdefault("predecessor_sha256", setup["sha"])
    return stage.run_stage(loader=lambda pins: setup["league"]["v2"], **kwargs)


def _files(lab: dict) -> list[Path]:
    return [p for p in lab["root"].rglob("*") if p.is_file()]


def _metrics(league: dict) -> tuple[pd.DataFrame, pd.DataFrame, list[int]]:
    game = team_game_metrics(league["plays"], league["possessions"], league["v2"])
    as_of = list(range(2, int(game["week"].max()) + 2))
    return game, season_snapshots(game, as_of_weeks=as_of), as_of


def _checks(league, game, snapshots, as_of, contract=None):
    return stage.hard_checks(game, snapshots, league["team_games"], as_of, contract)


# --- happy path --------------------------------------------------------------------------


def test_stage_writes_children_and_passes_every_check(lab, setup) -> None:
    result = run(setup)

    assert result["identity"].startswith("epa-team-2021-")
    assert all(result["checks"].values()) and len(result["checks"]) == 6
    run_dir = lab["root"] / "output" / Path(result["stage_key"]).parent
    assert sorted(p.name for p in run_dir.iterdir()) == sorted(
        [
            "epa-team.json",
            "team_game_metrics.parquet",
            "season_snapshots.parquet",
            "report.json",
            "report.md",
        ]
    )
    game = pd.read_parquet(run_dir / "team_game_metrics.parquet")
    snapshots = pd.read_parquet(run_dir / "season_snapshots.parquet")
    assert len(game) == 6 * 2 * 5  # six team-games, two roles, five metrics
    assert sorted(snapshots["as_of_week"].unique()) == [2, 3, 4]
    report = json.loads((run_dir / "report.json").read_text())
    assert report["descriptive_only"] is True and report["tolerance"] == 1e-9
    assert "1e-09" in (run_dir / "report.md").read_text()
    assert set(report["full_season"]) == {m.metric for m in stage.CFBFASTR_METRICS}


def test_receipt_metadata_records_registry_and_schema(lab, setup) -> None:
    result = run(setup)
    _, payload = _storage().stage_at(result["stage_key"])
    meta = payload["metadata"]

    assert meta["registry_checksum"] == stage.cfbfastr_registry_checksum()
    assert meta["metric_source"] == stage.CFBFASTR_SOURCE
    assert meta["schema"]["sha256"] == stage.schema_for(*stage.SCHEMA).sha256


def test_rerun_returns_identical_stage(lab, setup) -> None:
    first = run(setup)
    before = {p: p.read_bytes() for p in _files(lab)}
    second = run(setup)

    assert first == second
    assert {p: p.read_bytes() for p in _files(lab)} == before


def test_contract_figures_are_enforced(lab, setup) -> None:
    before = _files(lab)
    with pytest.raises(stage.TeamStageError, match="season_totals"):
        run(setup, contract=stage.CONTRACT)
    assert [p for p in _files(lab) if "epa-team" in str(p)] == [
        p for p in before if "epa-team" in str(p)
    ]


def test_season_totals_match_synthetic_league(league) -> None:
    game, _, _ = _metrics(league)
    figures = stage.season_totals(game)
    offense = league["team_games"].query("role == 'offense'")

    assert figures["retained_plays"] == int(offense["retained_plays"].sum())
    assert figures["complete_possessions"] == int(offense["complete_possessions"].sum())
    assert figures["team_games"] == 6 and figures["teams"] == 3


# --- identity ----------------------------------------------------------------------------


def test_identity_changes_with_each_hash_input(lab, league, setup, monkeypatch) -> None:
    pins = stage.stage_pins(
        stage.load_predecessor(_storage(), expected_sha=setup["sha"])
    )
    identity = stage.stage_identity(pins, "a" * 40)

    assert identity == stage.stage_identity(pins, "a" * 40)
    assert identity != stage.stage_identity(pins, "b" * 40)
    for pin in ("possession_receipt", "byplay_v2"):
        changed = {**pins, pin: {**pins[pin], "sha256": "f" * 64}}
        assert identity != stage.stage_identity(changed, "a" * 40)
    monkeypatch.setattr(stage, "STAGE_NAME", "epa-other")
    assert identity != stage.stage_identity(pins, "a" * 40)
    monkeypatch.setattr(stage, "STAGE_NAME", "epa-team")
    monkeypatch.setattr(stage, "SEASON", 2022)
    assert identity != stage.stage_identity(pins, "a" * 40)


def test_changed_code_sha_gives_a_new_identity(lab, setup) -> None:
    first = run(setup)
    lab["sha"] = "b" * 40
    second = run(setup)
    assert first["identity"] != second["identity"]
    assert first["season_totals"] == second["season_totals"]


# --- predecessor validation --------------------------------------------------------------


def test_receipt_sha_mismatch_is_refused_before_any_write(lab, setup) -> None:
    before = _files(lab)
    with pytest.raises(stage.TeamStageError, match="expected"):
        run(setup, predecessor_sha256="0" * 64)
    assert _files(lab) == before


def test_same_name_receipt_with_altered_metadata_is_refused(lab, league, setup) -> None:
    """Children stay valid, but the receipt itself differs from the committed one."""
    first = write_receipt(league)
    assert first.sha256 == setup["sha"]
    stage_path = lab["root"] / "output" / stage.RUNS / stage.PREDECESSOR_IDENTITY
    receipt = stage_path / possession.STAGE_FILE
    payload = json.loads(receipt.read_text())
    payload["metadata"]["season"] = 2022
    receipt.write_bytes(canonical_json(payload))
    with pytest.raises(stage.TeamStageError, match="expected"):
        stage.load_predecessor(_storage(), expected_sha=setup["sha"])


def test_missing_receipt_is_refused(lab) -> None:
    with pytest.raises(stage.TeamStageError, match="not found"):
        stage.load_predecessor(_storage())


@pytest.mark.parametrize(
    ("meta", "message"),
    [
        ({"passed": False}, "did not pass"),
        ({"season": 2022}, "not for season"),
        ({"identity": "epa-possession-2021-other"}, "does not describe itself"),
        ({"pins": {}}, "lacks the byplay_v2 pin"),
    ],
)
def test_receipt_that_does_not_qualify_is_refused(lab, league, meta, message) -> None:
    ref = write_receipt(league, **meta)
    with pytest.raises(stage.TeamStageError, match=message):
        stage.load_predecessor(_storage(), expected_sha=ref.sha256)


def test_receipt_with_tampered_child_is_refused(lab, league, setup) -> None:
    child = (
        lab["root"]
        / "output"
        / stage.RUNS
        / stage.PREDECESSOR_IDENTITY
        / possession.PLAYS_FILE
    )
    child.write_bytes(child.read_bytes() + b"x")
    with pytest.raises(ValueError, match="checksum mismatch"):
        stage.load_predecessor(_storage(), expected_sha=setup["sha"])


def test_byplay_without_dropback_flags_stops_the_stage(lab, setup) -> None:
    v2 = setup["league"]["v2"].drop(columns=["dropback"])
    before = _files(lab)
    with pytest.raises(stage.TeamStageError, match="no play_type fallback"):
        stage.execute_stage(
            _storage(),
            stage.load_predecessor(_storage(), expected_sha=setup["sha"]),
            v2,
            stage.repository_state(),
            None,
        )
    assert _files(lab) == before


# --- hard-check failures -----------------------------------------------------------------


def test_clean_frames_pass_every_check(league) -> None:
    game, snapshots, as_of = _metrics(league)
    assert all(c["passed"] for c in _checks(league, game, snapshots, as_of).values())


def test_changed_epa_sum_fails_reconciliation(league) -> None:
    game, snapshots, as_of = _metrics(league)
    game.loc[game["metric"] == "cfbfastr_epa_per_play", "numerator"] += 1e-6
    assert not _checks(league, game, snapshots, as_of)["reconciles_increment6"][
        "passed"
    ]


def test_changed_denominator_fails_reconciliation(league) -> None:
    game, snapshots, as_of = _metrics(league)
    mask = game["metric"] == "cfbfastr_epa_per_possession"
    game.loc[mask, "denominator"] += 1
    assert not _checks(league, game, snapshots, as_of)["reconciles_increment6"][
        "passed"
    ]


def test_changed_coverage_count_fails_reconciliation(league) -> None:
    game, snapshots, as_of = _metrics(league)
    game["valued_plays"] += 1
    assert not _checks(league, game, snapshots, as_of)["reconciles_increment6"][
        "passed"
    ]


def test_dropped_row_fails_key_set_and_metric_count(league) -> None:
    game, snapshots, as_of = _metrics(league)
    game = game.iloc[1:]
    assert not _checks(league, game, snapshots, as_of)["reconciles_increment6"][
        "passed"
    ]


def test_missing_team_game_fails_key_set(league) -> None:
    game, snapshots, as_of = _metrics(league)
    game = game[game["game_id"] != 103]
    assert not _checks(league, game, snapshots, as_of)["reconciles_increment6"][
        "passed"
    ]


def test_broken_mirror_fails(league) -> None:
    game, snapshots, as_of = _metrics(league)
    mask = (game["role"] == "defense") & (game["metric"] == "cfbfastr_epa_pass")
    game.loc[mask, "numerator"] += 0.5
    assert not stage.check_mirror(game)["passed"]


def test_corrupted_snapshot_fails_pooling(league) -> None:
    game, snapshots, as_of = _metrics(league)
    snapshots.loc[snapshots.index[0], "numerator"] += 0.01
    assert not stage.check_pooling(game, snapshots, as_of)["passed"]


def test_last_snapshot_that_misses_a_game_fails(league) -> None:
    game, snapshots, as_of = _metrics(league)
    stale = snapshots[snapshots["as_of_week"] != max(as_of)]
    assert not stage.check_last_snapshot(game, stale, as_of)["passed"]


def test_row_violating_the_contract_fails(league) -> None:
    game, *_ = _metrics(league)
    game.loc[game.index[0], "value"] = 99.0
    assert not stage.check_contract_rows(game)["passed"]


def test_failed_check_writes_nothing(lab, setup, monkeypatch) -> None:
    real = stage.team_game_metrics

    def broken(plays, possessions, v2):
        out = real(plays, possessions, v2)
        out.loc[out["role"] == "defense", "denominator"] += 1
        return out

    monkeypatch.setattr(stage, "team_game_metrics", broken)
    before = _files(lab)
    with pytest.raises(stage.TeamStageError, match="Hard checks failed"):
        run(setup)
    assert _files(lab) == before


# --- guards ------------------------------------------------------------------------------


def test_season_other_than_2021_is_refused(lab, setup) -> None:
    before = _files(lab)
    with pytest.raises(stage.TeamStageError, match="2021 only"):
        run(setup, season=2022)
    assert _files(lab) == before


def test_dirty_tree_is_refused(lab, setup) -> None:
    lab["dirty"] = True
    before = _files(lab)
    with pytest.raises(RuntimeError, match="not clean"):
        run(setup)
    assert _files(lab) == before


def test_r2_lab_variable_refuses_before_any_read(
    lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CFB_R2_LAB_BUCKET", "bucket")

    def forbidden(pins):
        raise AssertionError("inputs were read")

    with pytest.raises(RuntimeError, match="Local lab storage required"):
        stage.run_stage(loader=forbidden)
