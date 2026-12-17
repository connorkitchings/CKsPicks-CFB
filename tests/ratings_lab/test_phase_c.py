"""Isolated ledger and provenance tests. No research lab access."""

import os

import pandas as pd
import pytest

from scripts.research import phase_c as runner


@pytest.fixture
def lab(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith("CFB_R2_LAB_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("CFB_LAB_LOCAL_ROOT", str(tmp_path))
    head = runner.bench._git("rev-parse", "HEAD").decode().strip()
    monkeypatch.setattr(runner.bench, "_require_clean", lambda: head)
    monkeypatch.setattr(runner, "CONFIG", tmp_path / "config.json")
    monkeypatch.setattr(runner, "EXPECTED_LOOK", 1)
    monkeypatch.setattr(
        runner, "pins", lambda _: {"inputs": {"fixture": "abc"}, "modules": {}}
    )

    def execute(root, hashes, commit, *, synthetic):
        return {"test": pd.DataFrame({"x": [1]})}, {
            "synthetic": synthetic,
            "evaluation": {"disposition": "not validated", "selected": None},
            "checks": {"power": {"mde": 0.1}},
        }

    monkeypatch.setattr(runner, "execute", execute)
    return tmp_path


def test_reproducible_look_requires_two_preflights(lab):
    first = runner.preflight(lab)
    with pytest.raises(ValueError, match="verified rerun"):
        runner.declare(lab, first["key"])
    second = runner.preflight(lab)
    assert second["verified_rerun"] and first["sha256"] == second["sha256"]
    runner.declare(lab, first["key"])
    with pytest.raises(FileNotFoundError):
        runner.run(lab, report=True)
    result = runner.run(lab, report=False)
    assert result == runner.run(lab, report=True)
    with pytest.raises(ValueError, match="unused"):
        runner.run(lab, report=False)
    assert (
        len(runner.ledger.read_all(runner.bench._local_storage(), "offseason_2027_v1"))
        == 1
    )


def test_pin_drift_stops_before_registration(lab, monkeypatch):
    runner.preflight(lab)
    runner.declare(lab, runner.preflight(lab)["key"])
    monkeypatch.setattr(runner, "pins", lambda _: {"inputs": {}, "modules": {}})
    with pytest.raises(ValueError, match="inputs changed"):
        runner.run(lab, report=False)
    assert not runner.ledger.read_all(
        runner.bench._local_storage(), "offseason_2027_v1"
    )


def test_snapshot_provenance():
    df = pd.DataFrame(dict(season=2023, week=1, team_id=[5, 8], arm="a", R=[1, -1]))
    snaps = runner._snapshots(df, {"inputs": {}, "modules": {}}, "fake")
    assert snaps.reference_sha256.nunique() == 1
    assert snaps.row_sha256.nunique() == 2
    games = pd.DataFrame([dict(season=2023, week=1, arm="a", home_id=8, away_id=5)])
    got = runner._references(games, snaps)
    assert got.home_snapshot_sha256.item() == snaps.row_sha256.iloc[1]
    with pytest.raises(ValueError, match="snapshot"):
        runner._references(games.assign(home_id=4), snaps)
