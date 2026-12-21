from __future__ import annotations

import hashlib
import json

import numpy as np
import pandas as pd
import pytest

from scripts.research import phase_f_inputs as pi
from scripts.research import phase_f_wiring_anchors as wa


def _games(n=6, week=3):
    return pd.DataFrame(
        {
            "season": 2025,
            "week": week,
            "game_id": np.arange(n),
            "r0_home": np.linspace(20, 30, n),
            "r0_away": np.linspace(10, 25, n),
        }
    ).assign(ridge_home=lambda f: f.r0_home, ridge_away=lambda f: f.r0_away)


def _patch_r0(monkeypatch, shift=0.0):
    registered = _games()
    monkeypatch.setattr(pi, "ridge_state", lambda history: object())

    def fake(state, games, week, season):
        out = registered[["season", "week", "game_id", "r0_home", "r0_away"]].copy()
        out["r0_home"] += shift
        return out

    monkeypatch.setattr(pi, "r0_week", fake)
    history = pd.DataFrame(
        {
            "season": [2024, 2025],
            "week": [1, 3],
            "home_points": [1.0, 2.0],
            "away_points": [1.0, 2.0],
        }
    )
    return history, registered


def test_r0_zero_gap_passes_exact(monkeypatch):
    history, registered = _patch_r0(monkeypatch)
    report = wa.r0_gap(history, registered)
    assert report["status"] == wa.PASS and report["exact"]
    assert report["max_abs_gap"] == 0.0


def test_r0_gap_of_1e6_fails(monkeypatch):
    history, registered = _patch_r0(monkeypatch, shift=1e-6)
    report = wa.r0_gap(history, registered)
    assert report["status"] == wa.FAIL
    assert report["max_abs_gap"] == pytest.approx(1e-6)


def test_partial_join_cannot_pass():
    mine = _games(5)
    report = wa.gap_report(mine, _games(6), ["season", "game_id"], ["r0_home"])
    assert report["status"] == wa.FAIL


def test_nan_value_cannot_pass():
    mine = _games()
    mine.loc[0, "r0_home"] = np.nan
    report = wa.gap_report(mine, _games(), ["season", "game_id"], ["r0_home"])
    assert report["status"] == wa.FAIL


def _stage(tmp_path, data=b"rows"):
    (tmp_path / "games.parquet").write_bytes(data)
    receipt = {
        "children": [
            {
                "key": "runs/x/games.parquet",
                "sha256": hashlib.sha256(b"rows").hexdigest(),
            }
        ]
    }
    (tmp_path / "scoring.json").write_text(json.dumps(receipt))
    return tmp_path


def test_verify_stage_returns_hashes(tmp_path):
    hashes = wa.verify_stage(_stage(tmp_path))
    assert hashes["games.parquet"] == hashlib.sha256(b"rows").hexdigest()


def test_hash_mismatch_refuses(tmp_path):
    with pytest.raises(wa.AnchorRefusalError):
        wa.verify_stage(_stage(tmp_path, data=b"tampered"))


def test_missing_registered_artifact_is_unresolved(tmp_path):
    report = wa.resolved(lambda: wa.verify_stage(tmp_path / "absent"))
    assert report["status"] == wa.UNRESOLVED
    assert "absent" in report["missing"]


def test_missing_child_is_unresolved(tmp_path):
    stage = _stage(tmp_path)
    (stage / "games.parquet").unlink()
    report = wa.resolved(lambda: wa.verify_stage(stage))
    assert report["status"] == wa.UNRESOLVED


def test_e2_gap_by_week_passes_and_fails():
    registered = pd.DataFrame(
        {
            "season": 2025,
            "game_id": [1, 1, 2, 2],
            "team": ["a", "b", "c", "d"],
            **{name: [0.1, 0.2, 0.3, 0.4] for name in wa.E2_INPUTS},
        }
    )

    def compute(offset):
        def week(w):
            part = registered.iloc[2 * (w - 1) : 2 * w].copy()
            part[list(wa.E2_INPUTS)] += offset
            return part

        return week

    assert wa.e2_gap(registered, compute(0.0), [1, 2])["status"] == wa.PASS
    assert wa.e2_gap(registered, compute(1e-6), [1, 2])["status"] == wa.FAIL


def test_sanity_refuses_outcome_column():
    frame = pd.DataFrame({"game_id": [1], "home_points": [3]})
    with pytest.raises(pi.HoldoutInputError):
        wa.sanity_week(frame)


def test_sanity_orientation_math_on_toy_frame():
    rows = pd.DataFrame(
        {
            "game_id": [1, 1, 2, 2],
            "is_home": [True, False, True, False],
            "team": ["a", "b", "c", "d"],
            "opponent": ["b", "a", "d", "c"],
            "r0": [30.0, 20.0, 25.0, 30.0],
            "v5": [31.0, 19.0, 24.0, 31.0],
            **{name: [1.0, 0.0, 0.5, 2.0] for name in wa.E2_INPUTS},
        }
    )
    out = wa.sanity_week(rows)
    orient = out["orientation"]
    assert orient["games_with_one_home_and_one_away_row"] == 2
    assert orient["opponent_swapped"]
    assert orient["mean_v5_margin_home_minus_away"] == pytest.approx((12 - 7) / 2)
    assert orient["share_home_v5_margin_positive"] == 0.5
    assert orient["share_margin_sign_agrees_r0_v5"] == 1.0
    assert out["corr_with_v5"]["r0"]["sign"] == 1
    assert out["corr_with_v5"]["r0"]["n"] == 4


def test_inputs_manifest_hash_mismatch_refuses(tmp_path):
    directory = tmp_path / wa.INPUTS_2026
    directory.mkdir(parents=True)
    (directory / "inputs_week07.parquet").write_bytes(b"x")
    (directory / "manifest.json").write_text(
        json.dumps({"files": {"inputs_week07.parquet": "0" * 64}})
    )
    with pytest.raises(wa.AnchorRefusalError):
        wa.inputs_2026(tmp_path)
