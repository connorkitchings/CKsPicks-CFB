"""Synthetic tests for the Phase F served-V5 parity gate (tmp_path only)."""

from __future__ import annotations

import json

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from scripts.research import phase_f_v5_parity as p


def _recon(margin=3.0, total=50.0, sigma=17.0, gid=1):
    return pd.DataFrame(
        {"margin": [margin], "total": [total], "sigma": [sigma]},
        index=pd.Index([gid], name="game_id"),
    )


def _entry(passed_a=None, passed_b=None, chain=True):
    ok = {"passed": True}
    bad = {"passed": False}
    pick = {None: None, True: ok, False: bad}
    return {
        "tier_a": pick[passed_a],
        "tier_b": pick[passed_b],
        "chain": ["c"] if chain else [],
    }


def _all(entry):
    return {w: entry for w in p.WEEKS}


def test_exact_match_passes():
    assert p.compare_week(_recon(), _recon(), 1e-9)["passed"]


def test_gap_of_2e9_fails():
    served = _recon(margin=3.0 + 2e-9)
    res = p.compare_week(_recon(), served, 1e-9)
    assert not res["passed"]
    assert res["max_gap"]["margin"] > 1e-9


def test_game_missing_from_served_fails():
    res = p.compare_week(_recon(), _recon(gid=2), 1e-9)
    assert not res["passed"] and res["missing_in_served"] == [1]


def test_missing_week_is_unresolved_and_gate_fails():
    per_week = _all(_entry(passed_a=True))
    del per_week[10]
    gate = p.evaluate_gate(per_week)
    assert gate["weeks"]["10"]["status"] == "UNRESOLVED"
    assert gate["verdict"] == "FAIL" and gate["exit_code"] == 1


def test_all_tier_a_passes():
    assert p.evaluate_gate(_all(_entry(passed_a=True)))["exit_code"] == 0


def test_tier_b_without_chain_is_not_passing():
    gate = p.evaluate_gate(_all(_entry(passed_b=True, chain=False)))
    assert gate["verdict"] == "FAIL"


def test_tier_b_with_chain_needs_acceptance():
    gate = p.evaluate_gate(_all(_entry(passed_b=True)))
    assert gate["verdict"] == "PASS_PENDING_ACCEPTANCE" and gate["exit_code"] == 2
    assert gate["needs_owner_or_codex_acceptance"] == list(p.WEEKS)


def test_tier_a_mismatch_fails_even_with_tier_b():
    gate = p.evaluate_gate(_all(_entry(passed_a=False, passed_b=True)))
    assert gate["verdict"] == "FAIL"


def test_reader_rejects_forbidden_column_and_file(tmp_path):
    path = tmp_path / "predictions.parquet"
    pq.write_table(pa.table({"game_id": [1], "home_points": [7]}), path)
    with pytest.raises(p.ForbiddenReadError):
        p.read_columns(path, ["game_id", "home_points"], p.ALLOWED_FILES)
    with pytest.raises(p.ForbiddenReadError):
        p.read_columns(tmp_path / "finals.parquet", ["game_id"], p.ALLOWED_FILES)


def test_reader_requests_only_allowlisted_columns(tmp_path, monkeypatch):
    path = tmp_path / "predictions.parquet"
    pq.write_table(pa.table({"game_id": [1], "mean": [1.0], "home_points": [7]}), path)
    seen = []
    real = pq.read_table
    monkeypatch.setattr(
        pq,
        "read_table",
        lambda f, columns=None: (seen.append(columns), real(f, columns=columns))[1],
    )
    df = p.read_columns(path, ["game_id", "mean"], p.ALLOWED_FILES)
    assert set(seen[0]) <= p.ALLOWED_COLUMNS and "home_points" not in df.columns


def test_reconstruct_games_margin_total_sigma():
    inputs = pd.DataFrame(
        {
            "game_id": [1, 1],
            "is_home": [False, True],
            "v5": [20.0, 30.0],
            "v5_sigma": [17.0, 17.0],
        }
    )
    out = p.reconstruct_games(inputs).loc[1]
    assert (out.margin, out.total, out.sigma) == (10.0, 50.0, 17.0)


def test_evidence_json_is_deterministic(tmp_path):
    ev = {"b": 1, "a": {"z": [1, 2], "y": 0.5}}
    h1 = p.write_canonical(ev, tmp_path / "1.json")
    h2 = p.write_canonical(dict(reversed(list(ev.items()))), tmp_path / "2.json")
    assert h1 == h2
    assert (tmp_path / "1.json").read_bytes() == (tmp_path / "2.json").read_bytes()
    assert list(json.loads((tmp_path / "1.json").read_text())) == ["a", "b"]
