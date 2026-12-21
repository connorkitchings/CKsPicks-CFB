"""Synthetic tests for the Phase F Week 14 parity audit (tmp_path only)."""

from __future__ import annotations

import json

import pandas as pd
import pytest

from scripts.research import phase_f_week14_parity_audit as audit
from scripts.research.phase_f_v5_parity import ForbiddenReadError, write_canonical

OUTCOME_LIKE = ("points", "score", "result", "grade", "final", "winner", "postgame")


def test_allowlist_excludes_outcome_like_columns():
    bad = [
        c
        for c in audit.ALLOWED_COLUMNS
        if any(token in c.lower() for token in OUTCOME_LIKE)
    ]
    assert bad == []
    assert isinstance(audit.ALLOWED_COLUMNS, frozenset)


def test_reader_refuses_forbidden_column_and_file(tmp_path):
    frame = pd.DataFrame({"game_id": [1], "home_points": [10], "mean": [1.0]})
    path = tmp_path / "predictions.parquet"
    frame.to_parquet(path)
    assert list(audit.read_parquet(path, ["game_id", "mean"]).columns) == [
        "game_id",
        "mean",
    ]
    with pytest.raises(ForbiddenReadError):
        audit.read_parquet(path, ["game_id", "home_points"])
    other = tmp_path / "finals.parquet"
    frame.to_parquet(other)
    with pytest.raises(ForbiddenReadError):
        audit.read_parquet(other, ["game_id"])


def test_pin_reader_refuses_outcome_datasets():
    with pytest.raises(ForbiddenReadError):
        audit.read_pin(
            "lake/silver/dataset=game_outcomes/version=abc123/data.parquet",
            b"",
            ["game_id"],
        )
    with pytest.raises(ForbiddenReadError):
        audit.read_pin(
            "lake/silver/dataset=games/version=abc123/data.parquet",
            b"",
            ["home_points"],
        )


def _bridge(home_coef, away_coef, intercept):
    names = ["home_offense", "home_defense", "away_offense", "away_defense"]
    return {
        "intercept": intercept,
        "coefficients": [*home_coef, *away_coef],
        "feature_names": names,
        "center": dict.fromkeys(names, 0.0),
        "scale": dict.fromkeys(names, 1.0),
    }


def test_swapping_home_label_flips_margin_sign_and_keeps_total():
    h = 3.0
    margin = _bridge((2.0, 1.0), (-2.0, -1.0), h)  # antisymmetric rating part
    total = _bridge((0.5, -0.25), (0.5, -0.25), 50.0)  # symmetric rating part
    a_home = {
        "home_offense": 1.0,
        "home_defense": 0.5,
        "away_offense": 0.2,
        "away_defense": 0.1,
    }
    b_home = audit.swap_home_away(a_home)
    m_a = audit.bridge_head(margin, a_home)["value"]
    m_b = audit.bridge_head(margin, b_home)["value"]
    # team A seen from A's side: home gets +h, away loses h
    assert audit.perspective_margin(m_a, "A", "A") == pytest.approx(m_a)
    assert audit.perspective_margin(m_b, "B", "A") == pytest.approx(-m_b)
    assert m_a - (-m_b) == pytest.approx(2 * h)
    assert audit.effective_home_advantage(m_a, m_b) == pytest.approx(h)
    t_a = audit.bridge_head(total, a_home)["value"]
    t_b = audit.bridge_head(total, b_home)["value"]
    assert t_a == pytest.approx(t_b)


def test_asymmetric_total_head_is_the_only_total_difference():
    total = _bridge((1.6, -1.0), (0.5, -1.1), 52.0)
    a_home = {
        "home_offense": 0.8,
        "home_defense": 1.4,
        "away_offense": 0.5,
        "away_defense": 1.0,
    }
    gap = (
        audit.bridge_head(total, a_home)["value"]
        - audit.bridge_head(total, audit.swap_home_away(a_home))["value"]
    )
    expected = (1.6 - 0.5) * (0.8 - 0.5) + (-1.0 + 1.1) * (1.4 - 1.0)
    assert gap == pytest.approx(expected)


def test_population_reconciliation_counts_444_445_446():
    per_week = {7: 59, 8: 56, 9: 56, 10: 62, 11: 67, 12: 66, 13: 69, 14: 9, 15: 1}
    out = audit.population_reconciliation(per_week, {"401874049": "late"})
    assert out["weeks_7_14"] == 444
    assert out["weeks_7_15_reconstructed"] == 445
    assert out["week_15"] == 1
    assert out["amendment_population"] == 446


def _frame(rows):
    return pd.DataFrame(
        rows, columns=["game_id", "week", "margin", "total", "sigma"]
    ).set_index("game_id")


def test_count_games_separates_matched_mismatched_missing_other_only():
    ref = _frame(
        [(1, 7, 1.0, 50.0, 17.0), (2, 7, 2.0, 51.0, 17.0), (3, 7, 3.0, 52.0, 17.0)]
    )
    other = _frame(
        [(1, 7, 1.0, 50.0, 17.0), (2, 7, 2.5, 51.0, 17.0), (9, 7, 0.0, 0.0, 1.0)]
    )
    out = audit.count_games(ref, other)
    assert (out["matched"], out["mismatched"], out["missing"], out["other_only"]) == (
        1,
        1,
        1,
        1,
    )
    assert out["mismatched_game_ids"] == [2]
    assert out["max_gap"]["margin"] == pytest.approx(0.5)
    assert audit.count_games(ref, ref)["matched"] == 3


def test_active_release_respects_chain_bounds_and_rollbacks():
    def event(n, minute, release):
        return {
            "activation_id": n,
            "time": pd.Timestamp(f"2026-11-01T00:{minute:02d}:00Z"),
            "release": release,
            "release_id": f"production-season-2026-{release}",
            "prior": None,
            "action": "activate",
            "readback_sha256": "x",
            "source": "t",
        }

    chain = audit.build_chain(
        [[event(2, 10, "bbbbbbbb"), event(1, 0, "aaaaaaaa"), event(3, 20, "aaaaaaaa")]],
        "2026-11-01T00:30:00Z",
    )
    at = lambda m: audit.active_at(chain, pd.Timestamp(f"2026-11-01T00:{m:02d}:00Z"))  # noqa: E731
    assert at(5)["release"] == "aaaaaaaa"
    assert at(10)["release"] == "bbbbbbbb"
    assert at(25)["release"] == "aaaaaaaa"
    assert at(45)["release"] is None
    assert (
        audit.active_at(chain, pd.Timestamp("2026-10-31T00:00:00Z"))["release"] is None
    )
    first, last = (
        pd.Timestamp("2026-11-01T00:05:00Z"),
        pd.Timestamp("2026-11-01T00:25:00Z"),
    )
    served = [s["release"] for s in audit.served_during(chain, first, last)]
    assert served == ["aaaaaaaa", "bbbbbbbb", "aaaaaaaa"]


def test_canonical_json_is_deterministic_and_round_trip_stable(tmp_path):
    evidence = audit.jsonable(
        {
            "b": {"x": float("nan"), "t": pd.Timestamp("2026-12-06T01:00:00Z")},
            "a": [3, 2, 1],
        }
    )
    one, two = tmp_path / "one.json", tmp_path / "two.json"
    assert write_canonical(evidence, one) == write_canonical(evidence, two)
    assert one.read_bytes() == two.read_bytes()
    text = one.read_text()
    assert json.dumps(json.loads(text), sort_keys=True, indent=2) + "\n" == text
    assert json.loads(text)["b"]["x"] is None
