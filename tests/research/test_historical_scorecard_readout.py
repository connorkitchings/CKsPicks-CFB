"""Historical scorecard: readout behavior on a toy lab, plus the real lab when present."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from scripts.research import historical_scorecard as hs
from tests import real_lab

SEASONS = hs.SEASONS
WEEKS = (1, 2, 5)
PER_WEEK = 4


# ------------------------------------------------------------------ toy lab
def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _parquet(frame: pd.DataFrame) -> bytes:
    import io

    buf = io.BytesIO()
    frame.to_parquet(buf, index=False)
    return buf.getvalue()


def _json(value) -> bytes:
    return hs.canonical_bytes(value)


def _toy_frames() -> dict:
    rng = np.random.default_rng(7)
    rows = []
    game = 400000000
    for season in SEASONS:
        for week in WEEKS:
            for _ in range(PER_WEEK):
                game += 1
                rows.append((season, week, game))
    base = pd.DataFrame(rows, columns=["season", "week", "game_id"])
    n = len(base)
    ah = rng.integers(10, 45, n).astype(float)
    aa = rng.integers(3, 40, n).astype(float)
    ah[aa == ah] += 1  # no ties
    models = {
        name: (
            ah + rng.normal(0, spread, n) + rng.normal(0, 3, n),
            aa + rng.normal(0, spread, n) + rng.normal(0, 3, n),
        )
        for name, spread in (("v5", 6), ("f3a", 5), ("blend", 4), ("stack", 3))
    }
    return {"base": base, "ah": ah, "aa": aa, "models": models, "rng": rng}


def build_lab(root: Path, *, ledger_looks: int = 13, perturb: str | None = None):
    """Write a toy lab with every stage the readout reads; returns (env, anchors)."""
    f = _toy_frames()
    base, ah, aa, models = f["base"], f["ah"], f["aa"], f["models"]
    n = len(base)
    runs = root / hs.RUNS

    team = []
    for side, (home, y) in {"home": (True, ah), "away": (False, aa)}.items():
        team.append(
            base.assign(
                is_home=home,
                blend=models["blend"][0 if home else 1],
                add=models["stack"][0 if home else 1],
                v5=models["v5"][0 if home else 1],
                int=1.0,  # excluded column: must never be read
            )
        )
    predictions = pd.concat(team, ignore_index=True)
    outcomes = pd.concat(
        [
            base[["season", "game_id"]].assign(is_home=True, points=ah),
            base[["season", "game_id"]].assign(is_home=False, points=aa),
        ],
        ignore_index=True,
    )
    pairs = base.assign(
        population="fbs_fbs",
        v5_home=models["v5"][0],
        v5_away=models["v5"][1],
        f3a_home=models["f3a"][0],
        f3a_away=models["f3a"][1],
        blend_f3a_v5_home=models["blend"][0],
        blend_f3a_v5_away=models["blend"][1],
    )
    fcs = pairs.iloc[:2].assign(
        population="fbs_fcs", game_id=lambda d: d.game_id + 900000
    )
    pairs = pd.concat([pairs, fcs], ignore_index=True)
    d_out = pd.concat(
        [
            base.assign(actual_home=ah, actual_away=aa),
            fcs[["season", "week", "game_id"]].assign(actual_home=1.0, actual_away=2.0),
        ],
        ignore_index=True,
    )
    e_out = base.assign(actual_home=ah, actual_away=aa)
    won = (ah > aa).astype(float)
    prob = {
        "V5": np.clip(0.5 + 0.02 * (models["v5"][0] - models["v5"][1]), 0.05, 0.95),
        "A": np.clip(
            0.5 + 0.02 * (models["blend"][0] - models["blend"][1]), 0.05, 0.95
        ),
    }
    prob["B"] = np.clip(prob["A"] * 0.95 + 0.025, 0.05, 0.95)
    forecast = base[["game_id"]].assign(
        V5_win_prob=prob["V5"], A_win_prob=prob["A"], B_win_prob=prob["B"]
    )
    paired = base[["game_id"]].assign(V5_win_prob=prob["V5"], B_win_prob=prob["B"])

    files = {
        "look13": {
            "predictions.parquet": _parquet(predictions),
            "outcomes.parquet": _parquet(outcomes),
        },
        "phase_d": {
            "pairs.parquet": _parquet(pairs),
            "outcomes.parquet": _parquet(d_out),
        },
        "phase_e_distributions": {
            "forecast_rows.parquet": _parquet(forecast),
            "outcomes.parquet": _parquet(e_out),
        },
        "phase_e_finalists": {"paired_rows.parquet": _parquet(paired)},
    }

    # Registered statistics, taken from the same definitions the readout reproduces.
    checks = hs.Checks()
    games = hs.assemble_games(
        {k: {n_: b for n_, b in v.items()} for k, v in files.items()}, checks
    )
    metrics = hs.game_metrics(games)
    labels = hs._blocks_phase_d(games)
    index = hs.scoring.block_index_matrix(labels, hs.REPLICATES, hs.SEED)
    registered_d = {"v5": {}, "f3a": {}}
    for metric in hs.METRICS:
        got = hs._block_summary(
            metrics["v5"][metric] - metrics["blend"][metric], labels, index
        )
        registered_d["v5"][metric] = {
            "arm_mae": float(metrics["blend"][metric].mean()),
            "comparator_mae": float(metrics["v5"][metric].mean()),
            "mean_diff": got["gain"],
            "block_ci95": got["block_ci95"],
            "game_level_ci95": got["game_level_ci95"],
        }
        registered_d["f3a"][metric] = {"arm_mae": float(metrics["f3a"][metric].mean())}
    blocks = hs._blocks_numeric(games)
    shared = hs.scoring.block_index_matrix(blocks, hs.REPLICATES, hs.SEED)
    h_add = hs._block_summary(
        metrics["blend"]["team"] - metrics["stack"]["team"], blocks, shared
    )
    if perturb == "h_add":
        h_add["gain"] += 0.01
    log_loss = {
        a: float(hs.scoring.log_loss(prob[a], won).mean()) for a in ("V5", "A", "B")
    }
    brier = {a: float(hs.scoring.brier(prob[a], won).mean()) for a in ("V5", "A", "B")}
    arms = {
        a: {
            "log_loss": log_loss[a],
            "brier": brier[a],
            "n": n,
            "crps_mean": 9.0,
            "recalibration_slope": 1.0,
            "recalibration_intercept": 0.0,
            "coverage": 0.9,
            "mean_width": 55.0,
        }
        for a in ("V5", "A", "B")
    }
    comparison = {
        "mean": 0.2,
        "block_ci95": [0.1, 0.3],
        "log_loss": {"mean": 0.01, "block_ci95": [0.0, 0.02]},
        "brier": {"mean": 0.004, "block_ci95": [0.001, 0.006]},
    }
    files["look13"]["evaluation.json"] = _json(
        {
            "comparisons": {
                "H_add": {
                    "gain": h_add["gain"],
                    "L": h_add["block_ci95"][0],
                    "R": h_add["block_ci95"][1],
                }
            }
        }
    )
    files["phase_d"]["metrics.json"] = _json(
        {
            "comparisons": {
                "blend_f3a_v5": registered_d["v5"] and {"v5": registered_d["v5"]},
                "f3a": {"v5": registered_d["f3a"]},
            }
        }
    )
    files["phase_e_distributions"]["metrics.json"] = _json(
        {"arms": arms, "comparisons": {"A>V5": comparison, "B>V5": comparison}}
    )

    for label, (stage, record, names) in hs.INPUTS.items():
        for name in names:
            _write(runs / stage / name, files[label][name])
        children = [
            {
                "key": f"{hs.RUNS}/{stage}/{name}",
                "sha256": hs.sha256(files[label][name]),
            }
            for name in names
        ]
        _write(runs / stage / record, _json({"children": children}))

    ledger = root / hs.LEDGER / hs.PROTOCOL_ID
    for look in range(1, ledger_looks + 1):
        _write(ledger / f"{look:06d}.json", _json({"look": look}))

    mean = {m: {k: float(v.mean()) for k, v in metrics[m].items()} for m in hs.MODELS}
    anchors = {
        "games": n,
        "early_games": int((games["week"] <= hs.EARLY_WEEK_MAX).sum()),
        "v5": {
            "team": None,
            **{k: round(mean["v5"][k], 3) for k in ("margin", "total")},
        },
        "blend": {k: round(mean["blend"][k], 3) for k in hs.METRICS},
        "mae_decimals": 3,
        "h_add_gain": round(
            hs._block_summary(
                metrics["blend"]["team"] - metrics["stack"]["team"], blocks, shared
            )["gain"],
            4,
        ),
        "h_add_decimals": 4,
    }

    config_path = root.parent / "historical_scorecard.json"

    def git_show(spec: str) -> bytes:
        _, path = spec.split(":", 1)
        if path == hs.CONFIG_IN_REPO:
            return config_path.read_bytes()
        return (hs.REPO_ROOT / path).read_bytes()

    env = hs.Env(
        storage_root=root,
        config_path=config_path,
        commit=lambda: "a" * 40,
        git_show=git_show,
        anchors=anchors,
    )
    return env


@pytest.fixture
def lab(tmp_path):
    env = build_lab(tmp_path / "output")
    hs.declare(env)
    return env


def _ledger_snapshot(env) -> dict:
    d = env.storage_root / hs.LEDGER / hs.PROTOCOL_ID
    return {p.name: p.read_bytes() for p in sorted(d.glob("*.json"))}


def _readouts(env) -> list[str]:
    d = env.storage_root / hs.READOUTS
    return sorted(p.name for p in d.iterdir()) if d.exists() else []


# ------------------------------------------------------------------ behavior
def test_run_writes_readout_and_report_recomputes_identically(lab):
    before = _ledger_snapshot(lab)
    result = hs.run(lab)
    readout = lab.storage_root / hs.READOUTS / hs.readout_id("a" * 40)
    assert sorted(p.name for p in readout.iterdir()) == sorted(hs.OUTPUT_NAMES)
    assert result["ledger_looks"] == 13 and _ledger_snapshot(lab) == before

    stored = {n: (readout / n).read_bytes() for n in hs.OUTPUT_NAMES}
    again = hs.report(lab)
    assert again["identical"] is True
    assert {n: (readout / n).read_bytes() for n in hs.OUTPUT_NAMES} == stored

    receipt = json.loads(stored["receipt.json"])
    assert receipt["code_commit"] == "a" * 40
    assert receipt["outputs"]["scorecard.json"]["sha256"] == hs.sha256(
        stored["scorecard.json"]
    )
    entry = json.loads((lab.storage_root / hs.REGISTER / "000001.json").read_bytes())
    assert entry["receipt_sha256"] == hs.sha256(stored["receipt.json"])
    assert entry["previous_entry_sha256"] is None


def test_every_table_carries_the_exploratory_banner(lab):
    hs.run(lab)
    readout = lab.storage_root / hs.READOUTS / hs.readout_id("a" * 40)
    card = json.loads((readout / "scorecard.json").read_bytes())
    assert sorted(card["tables"]) == ["T1", "T2", "T3", "T4", "T5", "T6"]
    assert all(t["banner"] == hs.BANNER for t in card["tables"].values())
    markdown = (readout / "scorecard.md").read_bytes().decode()
    assert markdown.count(hs.BANNER) >= 1 + len(card["tables"])


def test_excluded_columns_are_never_read(lab, monkeypatch):
    seen = []
    original = hs._parquet

    def spy(data, columns=None):
        frame = original(data, columns)
        seen.append(set(frame.columns))
        return frame

    monkeypatch.setattr(hs, "_parquet", spy)
    hs.build_scorecard(lab, hs.load_declaration(lab, "a" * 40))
    assert all("int" not in cols for cols in seen)


def test_wrong_input_hash_refuses_and_writes_nothing(lab):
    stage = lab.storage_root / hs.RUNS / hs.INPUTS["look13"][0]
    target = stage / "outcomes.parquet"
    target.write_bytes(target.read_bytes() + b"x")
    with pytest.raises(
        hs.DeclarationError
    ):  # live inputs no longer match the declaration
        hs.run(lab)
    assert _readouts(lab) == []

    config = json.loads(lab.config_path.read_bytes())
    with pytest.raises(hs.HashMismatchError):
        hs.verify_inputs(lab, config)


def test_file_that_disagrees_with_its_stage_record_refuses(lab, tmp_path):
    stage = lab.storage_root / hs.RUNS / hs.INPUTS["phase_d"][0]
    config = json.loads(lab.config_path.read_bytes())
    record = json.loads((stage / "scoring.json").read_bytes())
    record["children"][0]["sha256"] = "0" * 64
    data = hs.canonical_bytes(record)
    (stage / "scoring.json").write_bytes(data)
    config["inputs"]["phase_d"]["record_sha256"] = hs.sha256(data)
    with pytest.raises(hs.HashMismatchError):
        hs.verify_inputs(lab, config)


def test_failed_anchor_stops_and_preserves_evidence(tmp_path):
    env = build_lab(tmp_path / "output", perturb="h_add")
    hs.declare(env)
    before = _ledger_snapshot(env)
    with pytest.raises(hs.AnchorFailureError) as caught:
        hs.run(env)
    failed = [c["name"] for c in caught.value.checks if not c["passed"]]
    assert "h_add_gain_registered" in failed
    names = _readouts(env)
    assert names == [f"{hs.readout_id('a' * 40)}-anchor-failure"]
    evidence = json.loads(
        (env.storage_root / hs.READOUTS / names[0] / "anchors.json").read_bytes()
    )
    assert any(not c["passed"] for c in evidence["checks"])
    assert not (env.storage_root / hs.REGISTER).exists()
    assert _ledger_snapshot(env) == before


def test_ledger_with_a_different_look_count_refuses(tmp_path):
    env = build_lab(tmp_path / "output", ledger_looks=12)
    hs.declare(env)
    with pytest.raises(hs.LedgerCountError):
        hs.run(env)
    assert _readouts(env) == []


def test_run_leaves_the_ledger_unchanged(lab):
    before = _ledger_snapshot(lab)
    hs.run(lab)
    assert _ledger_snapshot(lab) == before
    assert hs.count_ledger(lab) == 13


def test_second_run_refuses_to_overwrite(lab):
    hs.run(lab)
    readout = lab.storage_root / hs.READOUTS / hs.readout_id("a" * 40)
    stored = {n: (readout / n).read_bytes() for n in hs.OUTPUT_NAMES}
    with pytest.raises(hs.OverwriteRefusedError):
        hs.run(lab)
    assert {n: (readout / n).read_bytes() for n in hs.OUTPUT_NAMES} == stored
    assert [p.name for p in (lab.storage_root / hs.REGISTER).iterdir()] == [
        "000001.json"
    ]


def test_report_detects_a_changed_output(lab):
    hs.run(lab)
    readout = lab.storage_root / hs.READOUTS / hs.readout_id("a" * 40)
    (readout / "scorecard.md").write_bytes(b"edited")
    with pytest.raises(hs.ReportMismatchError):
        hs.report(lab)


def test_declaration_not_committed_unchanged_refuses(lab):
    env = hs.Env(
        storage_root=lab.storage_root,
        config_path=lab.config_path,
        commit=lab.commit,
        git_show=lambda spec: b"{}",
        anchors=lab.anchors,
    )
    with pytest.raises(hs.DeclarationError):
        hs.run(env)


def test_declare_refuses_to_overwrite(lab):
    with pytest.raises(hs.DeclarationError):
        hs.declare(lab)


# ------------------------------------------------------------------ real lab
REAL = real_lab.ROOT / "output" if real_lab.ROOT else None


@pytest.mark.skipif(
    REAL is None or not (REAL / hs.RUNS / hs.INPUTS["look13"][0]).exists(),
    reason="no V6 lab: set CKS_REAL_LAB_TESTS=1 and CFB_LAB_LOCAL_ROOT",
)
def test_real_lab_reproduces_every_anchor():
    env = hs.Env(storage_root=REAL)
    config = json.loads(hs.canonical_bytes(hs.build_config(env)))
    result = hs.build_scorecard(env, config)
    assert all(c["passed"] for c in result["anchors"])
    rows = {r["model"]: r for r in result["tables"]["T1"]["content"]["rows"]}
    assert round(rows["V5"]["margin_mae"], 3) == 13.345
    assert round(rows["Blend"]["team_mae"], 3) == 9.303
    assert result["tables"]["T1"]["content"]["n_games"] == 2998
