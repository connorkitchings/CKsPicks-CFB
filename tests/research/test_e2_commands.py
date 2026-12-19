"""E2 `measurements` and `reliability` commands on a tiny synthetic world."""

from __future__ import annotations

import importlib.util
import io
import json
from pathlib import Path

import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import e2_measurements as e2m
from cks_picks_cfb.ratings_lab.artifacts import (
    ReadOnlySource,
    ResearchStorage,
    sha256,
)
from scripts.research import e2_feasibility as e2

_WORLD = Path(__file__).parents[1] / "ratings_lab" / "test_e2_measurements.py"
_spec = importlib.util.spec_from_file_location("toy_world", _WORLD)
toy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(toy)

SEASONS = (2015, 2016, 2017, 2018, 2022)
SMALL = {"min_team_seasons": 10, "min_pairs": 10}
COMMIT = "a" * 40


class MemoryStore:
    def __init__(self, identity: str):
        self.identity = identity
        self.data: dict[str, bytes] = {}

    def read(self, key: str) -> bytes:
        return self.data[key]

    def create_once(self, key: str, data: bytes) -> str:
        if self.data.setdefault(key, data) != data:
            raise ValueError(f"immutable object conflict: {key}")
        return sha256(data)


FAKE_PREFLIGHT = {
    "commit": COMMIT,
    "contract": {"path": "c", "sha256": "0" * 64, "commit": "b" * 40},
    "review_pin": {"path": "r", "commit": "c" * 40, "sha256": "1" * 64},
    "external_files": {},
    "ledger_count": 12,
    "clarifications": {
        "text": "t",
        "date": "d",
        "commit": "e",
        "results_doc_sha256": "f",
    },
}


@pytest.fixture(scope="module")
def world():
    return toy.make_world(seasons=SEASONS)


def make_env(world) -> e2.Environment:
    plays, games = world
    games = games.drop(columns=[])  # schedule loader returns no points
    games = games.assign(home_points=float("nan"), away_points=float("nan"))
    modeled = games[games.season >= 2018]
    forecasts = modeled[["season", "week", "game_id"]].assign(
        blend_home=24.0, blend_away=21.0
    )
    storage = ResearchStorage(
        source=ReadOnlySource(MemoryStore("mem:src")),
        output=e2.RecordingStore(MemoryStore("mem:out")),
    )
    return e2.Environment(
        storage=storage,
        lab_root=Path("."),
        commit=lambda: COMMIT,
        git_show=lambda spec: b"",
        read_repo_file=lambda path: b"",
        protocol_id=lambda: "p",
        schedule_loader=lambda root, reader: games,
        target_loader=lambda root: pd.DataFrame(),
        forecast_loader=lambda reader: forecasts,
        play_loader=lambda root, season: (plays[plays.season == season], {}),
    )


@pytest.fixture(autouse=True)
def toy_parameters(monkeypatch):
    monkeypatch.setattr(e2, "preflight", lambda env: FAKE_PREFLIGHT)
    monkeypatch.setattr(e2, "BUILD_MINIMUMS", SMALL)
    monkeypatch.setattr(e2m, "COVERAGE_FLOOR_POOLED", 0.0)
    monkeypatch.setattr(e2m, "COVERAGE_FLOOR_BAND", 0.0)


def children(env, result) -> dict[str, bytes]:
    _, payload = env.reader().manifest(result["stage_key"], result["stage_sha256"])
    return {
        c["key"].rsplit("/", 1)[-1]: env.storage.read_output(e2.ResearchArtifact(**c))
        for c in payload["children"]
    }


def metadata(env, result) -> dict:
    return env.reader().manifest(result["stage_key"], result["stage_sha256"])[1][
        "metadata"
    ]


def test_toy_run_publishes_an_ok_stage_with_allowlisted_children(world):
    env = make_env(world)

    result = e2.run_measurements(env, seasons=SEASONS)

    assert result["status"] == "ok"
    assert result["first_failure"] is None
    names = set(children(env, result))
    assert {"profiles.parquet", "input_frame.parquet", "rows.parquet"} <= names
    assert names <= e2.ALLOWLIST_A["measurements"] | e2.ALLOWLIST_C
    meta = metadata(env, result)
    assert meta["status"] == "ok"
    assert meta["clarifications"] == FAKE_PREFLIGHT["clarifications"]
    assert {"schedule", "forecasts", "plays_2018"} <= set(meta["input_sha256"])
    assert all(result["checks"][k] is not False for k in result["checks"])


def test_published_receipts_pass_the_guard_and_frames_hold_no_outcomes(world):
    env = make_env(world)
    result = e2.run_measurements(env, seasons=SEASONS)

    for name, data in children(env, result).items():
        if name.endswith(".json"):
            e2.assert_e2_guard(json.loads(data))
        else:
            frame = pd.read_parquet(io.BytesIO(data))
            assert not set(frame.columns) & e2.OUTCOME_COLUMNS
    shares = json.loads(children(env, result)["covered_share.json"])
    assert shares["headline_seasons"] == [2022]


def test_construction_failure_publishes_a_stopped_stage_with_evidence(
    world, monkeypatch
):
    env = make_env(world)
    monkeypatch.setattr(
        e2, "BUILD_MINIMUMS", {"min_team_seasons": 10**6, "min_pairs": 10}
    )

    result = e2.run_measurements(env, seasons=SEASONS)

    assert result["status"] == "stopped"
    assert result["failure"]["type"] == "InputUnavailable"
    assert result["first_failure"].startswith("InputUnavailable")
    assert metadata(env, result)["status"] == "stopped"
    kept = children(env, result)
    assert "play_shares.json" in kept and "profiles.parquet" not in kept
    assert json.loads(kept["summary.json"])["status"] == "stopped"


def test_failed_floor_stops_the_stage_but_keeps_all_evidence(world, monkeypatch):
    monkeypatch.setattr(e2m, "COVERAGE_FLOOR_POOLED", 1.01)
    env = make_env(world)

    result = e2.run_measurements(env, seasons=SEASONS)

    assert result["status"] == "stopped"
    assert result["checks"]["headline_covered_share_floors"] is False
    assert result["first_failure"] == "failed check: headline_covered_share_floors"
    assert "profiles.parquet" in children(env, result)


def test_two_independent_runs_publish_identical_stage_bytes(world):
    first = e2.run_measurements(make_env(world), seasons=SEASONS)
    second = e2.run_measurements(make_env(world), seasons=SEASONS)

    assert first["stage_sha256"] == second["stage_sha256"]


def test_verify_rerun_confirms_determinism_in_the_summary(world):
    result = e2.run_measurements(make_env(world), seasons=SEASONS, verify_rerun=True)

    assert result["checks"]["deterministic_rerun"] is True
    assert result["status"] == "ok"


def test_smoke_run_builds_but_publishes_nothing(world, monkeypatch):
    env = make_env(world)
    monkeypatch.setattr(e2, "SMOKE_SEASONS", (2015, 2016, 2017, 2018))

    result = e2.run_measurements(env, smoke=True)

    assert result["dry_run"] is True
    assert not [k for op, k in env.storage.output.log if op == "write"]


def test_parquet_bytes_are_reproducible_and_round_trip():
    frame = pd.DataFrame(
        {"t": pd.to_datetime(["2020-01-01"], utc=True), "x": [1.5], "s": ["a"]}
    )

    assert e2.parquet_bytes(frame) == e2.parquet_bytes(frame.copy())
    back = pd.read_parquet(io.BytesIO(e2.parquet_bytes(frame)))
    assert back.equals(frame)


def test_main_exits_nonzero_when_the_stage_is_stopped(monkeypatch, capsys):
    monkeypatch.setattr(
        e2.Environment, "real", classmethod(lambda cls, lab_root=None: None)
    )
    monkeypatch.setitem(
        e2.HANDLERS,
        "measurements",
        lambda env, **o: {"status": "stopped", "first_failure": "boom"},
    )

    with pytest.raises(SystemExit) as stop:
        e2.main(["measurements"])

    assert stop.value.code == 1
    assert "boom" in capsys.readouterr().err


# ------------------------------------------------------------------ reliability
@pytest.fixture
def acceptance(monkeypatch):
    monkeypatch.setattr(e2m, "ACCEPTANCE_SEASONS", (2015, 2016, 2017, 2018))
    monkeypatch.setattr(
        e2,
        "ACCEPTANCE_OPTIONS",
        {
            "resamples": 60,
            "seed": 20260928,
            "min_games": 6,
            "min_plays": 20,
            "min_team_seasons": 10,
        },
    )


def run_upstream(env):
    return e2.run_measurements(env, seasons=SEASONS)


def test_reliability_stage_records_its_upstream_and_gates_each_input(world, acceptance):
    env = make_env(world)
    upstream = run_upstream(env)

    result = e2.run_reliability(
        env,
        measurements_key=upstream["stage_key"],
        measurements_sha256=upstream["stage_sha256"],
    )

    meta = metadata(env, result)
    assert meta["upstream"]["measurements"]["sha256"] == upstream["stage_sha256"]
    assert set(result["checks"]) == {f"{k}_reliable" for k in e2m.INPUTS}
    assert (result["status"] == "ok") == all(result["checks"].values())
    kept = children(env, result)
    assert {"acceptance_reliability.json", "construction_reliability.json"} <= set(kept)
    e2.assert_e2_guard(json.loads(kept["acceptance_reliability.json"]))


def test_reliability_below_the_minimum_count_stops(world, acceptance, monkeypatch):
    env = make_env(world)
    upstream = run_upstream(env)
    options = {**e2.ACCEPTANCE_OPTIONS, "min_team_seasons": 10**6}
    monkeypatch.setattr(e2, "ACCEPTANCE_OPTIONS", options)

    result = e2.run_reliability(
        env,
        measurements_key=upstream["stage_key"],
        measurements_sha256=upstream["stage_sha256"],
    )

    assert result["status"] == "stopped"
    assert result["first_failure"].startswith("acceptance reliability unavailable")


def test_reliability_refuses_a_stopped_upstream_stage(world, acceptance, monkeypatch):
    env = make_env(world)
    monkeypatch.setattr(
        e2, "BUILD_MINIMUMS", {"min_team_seasons": 10**6, "min_pairs": 10}
    )
    upstream = run_upstream(env)

    with pytest.raises(e2.PreflightError, match="not status ok"):
        e2.run_reliability(
            env,
            measurements_key=upstream["stage_key"],
            measurements_sha256=upstream["stage_sha256"],
        )
