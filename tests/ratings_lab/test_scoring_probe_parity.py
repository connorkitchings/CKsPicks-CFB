"""Reproduce the recorded P1/P6 probe values with the shared scoring module.

Skipped unless the run opts in to a real lab (see ``tests/real_lab.py``) that holds
the probe inputs and recorded report. The frozen probe script is imported read-only;
it is never modified.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import scoring as sc
from tests import real_lab

PROBE_PATH = (
    Path(__file__).resolve().parents[2] / "scripts/research/run_probabilistic_probes.py"
)
PROBE_SHA256 = "8994da1c5b873864541f558cb259b1399c82a674c1e7b5b2cbe9d981a679c302"
REPORT = "output/probabilistic-probes-2026-11-29/probe_report.json"
SEED, EPS, N_P6, N_PROBE = 20261129, 1e-9, 2264, 2998
ABS = 1e-12

ROOT = real_lab.ROOT


def _inputs_present() -> bool:
    if ROOT is None:
        return False
    return all(
        (ROOT / rel).exists()
        for rel in (
            "output/regular-season-benchmark-2026-11-15/predictions_operational_v5.parquet",
            "output/step3-2026-11-15/predictions_preseason_prior_only.parquet",
            REPORT,
        )
    )


def test_probe_file_is_frozen():
    assert hashlib.sha256(PROBE_PATH.read_bytes()).hexdigest() == PROBE_SHA256


pytestmark_lab = pytest.mark.skipif(
    not _inputs_present(),
    reason="no probe inputs: set CKS_REAL_LAB_TESTS=1 and CFB_LAB_LOCAL_ROOT",
)


@pytest.fixture(scope="module")
def probe():
    spec = importlib.util.spec_from_file_location("frozen_probe", PROBE_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules["frozen_probe"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def recorded():
    return json.loads((ROOT / REPORT).read_text())


@pytest.fixture(scope="module")
def frames(probe):
    flags = probe.fbs_flags(ROOT)
    wide = probe.load_wide(ROOT, probe.OPERATIONAL, flags)
    priors = pd.read_parquet(ROOT / probe.PRIORS)
    return probe, flags, wide, priors


def _decisive_p(d):
    y = (d.margin_actual > 0).astype(float).to_numpy()
    p = sc.win_probability(d.margin_prediction, np.sqrt(d.margin_variance))
    return p, y


@pytestmark_lab
@pytest.mark.parametrize("label", ["fbs_vs_fbs", "fcs_involved"])
def test_p1_matches_recorded_report(frames, recorded, label):
    probe, _, wide, _ = frames
    mask = wide.fbs if label == "fbs_vs_fbs" else ~wide.fbs
    d = wide.loc[mask & wide.season.isin(probe.SCORED) & (wide.margin_actual != 0)]
    p, y = _decisive_p(d)
    want = recorded["P1"][label]
    assert len(d) == want["n"]
    assert sc.brier(p, y).mean() == pytest.approx(want["brier"], abs=ABS, rel=0)
    assert sc.log_loss(p, y, clip=EPS).mean() == pytest.approx(
        want["log_loss"], abs=ABS, rel=0
    )
    base = sc.log_loss(np.full_like(p, y.mean()), y, clip=EPS).mean()
    assert base == pytest.approx(want["base_rate_log_loss"], abs=ABS, rel=0)
    a, b = sc.recalibration(p, y, clip=EPS)
    assert a == pytest.approx(want["recalibration_intercept"], abs=1e-6, rel=0)
    assert b == pytest.approx(want["recalibration_slope"], abs=1e-6, rel=0)


def _metric_vectors(mu, var, y_margin):
    sigma = np.sqrt(var)
    decisive = y_margin != 0
    y = (y_margin > 0).astype(float)
    p = sc.win_probability(mu, sigma)
    return {
        "log_loss": sc.log_loss(p, y, clip=EPS)[decisive],
        "brier": sc.brier(p, y)[decisive],
        "crps": sc.gaussian_crps(mu, sigma, y_margin),
        "mae": np.abs(y_margin - mu),
    }, decisive


def _paired(rng, arm_a, arm_b, blocks, decisive):
    out = {}
    for name in ("log_loss", "brier", "crps", "mae"):
        diff = arm_a[name] - arm_b[name]
        b = blocks[decisive] if name in ("log_loss", "brier") else blocks
        index = sc.block_index_matrix(b, replicates=2000, rng=rng)
        boot = sc.block_bootstrap(diff, b, index)
        out[name] = {
            "n": len(diff),
            "mean_diff": float(diff.mean()),
            "per_game_sd": float(diff.std(ddof=1)),
            "game_level_se": float(diff.std(ddof=1) / np.sqrt(len(diff))),
            "season_week_block_se": boot["se"],
            "block_ci95": boot["ci95"],
            "mde_projected": sc.mde(boot["se"], len(diff), N_PROBE),
        }
    return out


def _assert_matches(got, want_by_metric):
    for name, want in want_by_metric.items():
        g = got[name]
        assert g["n"] == want["n"]
        for key in (
            "mean_diff",
            "per_game_sd",
            "game_level_se",
            "season_week_block_se",
        ):
            assert g[key] == pytest.approx(want[key], abs=ABS, rel=0), (name, key)
        assert g["block_ci95"] == pytest.approx(want["block_ci95"], abs=ABS, rel=0)
        # probe scales by sqrt(2998/n), the reciprocal; corrected MDE is x n/2998
        corrected = want["mde_80pct_at_n_2998_block"] * g["n"] / N_PROBE
        assert g["mde_projected"] == pytest.approx(corrected, rel=1e-12)


@pytestmark_lab
def test_p6_matches_recorded_report_and_corrected_mde(frames, recorded):
    probe, flags, wide, priors = frames
    rng = np.random.default_rng(SEED)

    # (a) V5 vs priors-only
    pri = probe.load_wide_from(priors, flags)
    key = ["season", "game_id"]
    a = wide.loc[wide.fbs & wide.season.isin(probe.SCORED)].merge(
        pri[key + ["margin_prediction", "margin_variance"]].rename(
            columns={"margin_prediction": "pmu", "margin_variance": "pvar"}
        ),
        on=key,
        how="inner",
    )
    y = a.margin_actual.to_numpy()
    v5, decisive = _metric_vectors(
        a.margin_prediction.to_numpy(), a.margin_variance.to_numpy(), y
    )
    pr, _ = _metric_vectors(a.pmu.to_numpy(), a.pvar.to_numpy(), y)
    got_a = _paired(rng, pr, v5, a.block.to_numpy(), decisive)
    rec_a = recorded["P6"]["a_v5_vs_priors_only"]
    assert len(a) == rec_a["n_games"] == N_P6
    _assert_matches(got_a, rec_a["paired_priors_minus_v5"])

    # (b) constant vs binned sigma
    sig2 = probe.binned_sigma(wide)
    b = wide.loc[sig2.index].copy()
    b["bvar"] = sig2
    y = b.margin_actual.to_numpy()
    mu = b.margin_prediction.to_numpy()
    const, decisive = _metric_vectors(mu, b.margin_variance.to_numpy(), y)
    binned, _ = _metric_vectors(mu, b.bvar.to_numpy(), y)
    got_b = _paired(rng, const, binned, b.block.to_numpy(), decisive)
    rec_b = recorded["P6"]["b_constant_vs_binned_sigma"]
    assert len(b) == rec_b["n_games"] == N_P6
    _assert_matches(got_b, rec_b["paired_constant_minus_binned"])
    for name, rounded in (("log_loss", 0.0017), ("brier", 0.0006), ("crps", 0.0167)):
        assert round(got_b[name]["mde_projected"], 4) == rounded
