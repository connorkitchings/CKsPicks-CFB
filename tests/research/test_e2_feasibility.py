"""E2 feasibility plumbing: selective reader, loaders, guard, publishing, currency."""

from __future__ import annotations

import io
import json
import subprocess
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import ledger
from cks_picks_cfb.ratings_lab.artifacts import (
    ReadOnlySource,
    ResearchArtifact,
    ResearchStorage,
    canonical_json,
    sha256,
)
from scripts.research import e2_feasibility as e2
from scripts.research import simple_benchmarks as benchmarks

RUNS = e2.RUNS


# ------------------------------------------------------------------ fixtures
class MemoryStore:
    """In-memory create-once store with the LabStore interface."""

    def __init__(self, identity: str):
        self.identity = identity
        self.data: dict[str, bytes] = {}

    def read(self, key: str) -> bytes:
        try:
            return self.data[key]
        except KeyError:
            raise FileNotFoundError(key) from None

    def create_once(self, key: str, data: bytes) -> str:
        if self.data.setdefault(key, data) != data:
            raise ValueError(f"immutable object conflict: {key}")
        return sha256(data)


def make_storage() -> tuple[ResearchStorage, e2.RecordingStore, MemoryStore]:
    inner = MemoryStore("mem:out")
    recording = e2.RecordingStore(inner)
    storage = ResearchStorage(
        source=ReadOnlySource(MemoryStore("mem:src")), output=recording
    )
    return storage, recording, inner


def parquet(frame: pd.DataFrame) -> bytes:
    buffer = io.BytesIO()
    frame.to_parquet(buffer, index=False)
    return buffer.getvalue()


def make_stage(
    storage: ResearchStorage, identity: str, stage: str, children: dict[str, bytes]
) -> tuple[ResearchArtifact, list[ResearchArtifact]]:
    refs = [
        storage.write(key=f"{RUNS}/{identity}/{name}", data=data)
        for name, data in children.items()
    ]
    ref = storage.publish_stage(
        stage=stage, identity=identity, children=refs, metadata={"commit": "c"}
    )
    return ref, refs


@pytest.fixture
def mixed():
    """A parent-like stage: one permitted forecast child plus prohibited siblings."""
    storage, log, inner = make_storage()
    children = {
        "forecast_parent.parquet": b"forecast-bytes",
        "outcomes.parquet": b"outcome-bytes",
        "pairs.parquet": b"pair-bytes",
        "extra.json": b"{}",
    }
    ref, refs = make_stage(storage, "phase-d-parent-x", "parent", children)
    pin = e2.StagePin(ref.key, ref.sha256, frozenset({"forecast_parent.parquet"}))
    log.log.clear()
    return storage, log, inner, pin, ref


# ------------------------------------------------------------------ selective reader
def test_permitted_child_verifies_without_touching_siblings(mixed):
    storage, log, _, pin, ref = mixed
    reader = e2.SelectiveStageReader(storage)

    data = reader.child(pin, "forecast_parent.parquet")

    assert data == b"forecast-bytes"
    touched = [key.rsplit("/", 1)[-1] for _, key in log.log]
    assert sorted(touched) == ["forecast_parent.parquet", "parent.json"]
    assert all(op == "read" for op, _ in log.log)


def test_manifest_read_fetches_no_children(mixed):
    storage, log, _, pin, ref = mixed

    e2.SelectiveStageReader(storage).manifest(pin.key, pin.sha256)

    assert log.log == [("read", ref.key)]


@pytest.mark.parametrize(
    "name", ["outcomes.parquet", "pairs.parquet", "extra.json", "missing.parquet"]
)
def test_prohibited_or_unlisted_child_refuses_before_any_access(mixed, name):
    storage, log, _, pin, _ = mixed
    reader = e2.SelectiveStageReader(storage)

    with pytest.raises(e2.StageAccessError):
        reader.child(pin, name)

    assert log.log == []
    assert reader.requests == [(pin.key, name)]


def test_prohibited_name_refuses_even_if_the_allowlist_lists_it(mixed):
    storage, log, _, pin, _ = mixed
    greedy = replace(pin, children=frozenset({"outcomes.parquet"}))

    with pytest.raises(e2.StageAccessError):
        e2.SelectiveStageReader(storage).child(greedy, "outcomes.parquet")

    assert log.log == []


def test_tampered_manifest_refuses(mixed):
    storage, _, inner, pin, ref = mixed
    inner.data[ref.key] = inner.data[ref.key].replace(b"parent", b"parenT")

    with pytest.raises(e2.StageAccessError, match="SHA-256"):
        e2.SelectiveStageReader(storage).child(pin, "forecast_parent.parquet")


def test_tampered_child_bytes_refuse(mixed):
    storage, _, inner, pin, _ = mixed
    key = f"{RUNS}/phase-d-parent-x/forecast_parent.parquet"
    inner.data[key] = b"forecast-bytez"

    with pytest.raises(ValueError, match="checksum"):
        e2.SelectiveStageReader(storage).child(pin, "forecast_parent.parquet")


def _pinned_manifest(storage, inner, children, schema="ratings_lab_stage_v1"):
    key = f"{RUNS}/forged/forged.json"
    payload = canonical_json(
        {
            "schema_version": schema,
            "stage": "forged",
            "identity": "forged",
            "children": children,
            "metadata": {},
        }
    )
    inner.data[key] = payload
    return key, sha256(payload)


def test_wrong_manifest_size_refuses():
    storage, _, inner = make_storage()
    data = b"abc"
    inner.data[f"{RUNS}/forged/a.parquet"] = data
    meta = {
        "storage_identity": "mem:out",
        "key": f"{RUNS}/forged/a.parquet",
        "sha256": sha256(data),
        "size": len(data) + 1,
    }
    key, digest = _pinned_manifest(storage, inner, [meta])
    pin = e2.StagePin(key, digest, frozenset({"a.parquet"}))

    with pytest.raises(ValueError, match="checksum"):
        e2.SelectiveStageReader(storage).child(pin, "a.parquet")


def test_wrong_stage_schema_refuses():
    storage, _, inner = make_storage()
    key, digest = _pinned_manifest(storage, inner, [], schema="other")

    with pytest.raises(e2.StageAccessError, match="schema"):
        e2.SelectiveStageReader(storage).manifest(key, digest)


def test_bad_child_metadata_refuses():
    storage, _, inner = make_storage()
    meta = {
        "storage_identity": "mem:out",
        "key": f"{RUNS}/forged/a.parquet",
        "sha256": "xyz",
        "size": 3,
    }
    key, digest = _pinned_manifest(storage, inner, [meta])
    pin = e2.StagePin(key, digest, frozenset({"a.parquet"}))

    with pytest.raises(e2.StageAccessError, match="metadata"):
        e2.SelectiveStageReader(storage).child(pin, "a.parquet")


def test_child_pin_mismatch_refuses(mixed):
    storage, _, _, pin, _ = mixed
    pinned = replace(pin, child_sha256={"forecast_parent.parquet": "0" * 64})

    with pytest.raises(e2.StageAccessError, match="pin"):
        e2.SelectiveStageReader(storage).child(pinned, "forecast_parent.parquet")


def test_real_stage_pins_never_allow_prohibited_children():
    pins = [e2.PARENT_PIN, e2.HISTORY_PIN, e2.SCORING_PIN, e2.NEUTRAL_PIN]
    assert all(not (p.children & e2.PROHIBITED_CHILDREN) for p in pins)
    assert e2.SCORING_PIN.children == frozenset()


# ------------------------------------------------------------------ loaders
def test_schedule_with_points_for_headline_seasons_is_refused():
    games = pd.DataFrame(
        {
            "season": [2021, 2022],
            "home_points": [np.nan, 21.0],
            "away_points": [np.nan] * 2,
        }
    )

    with pytest.raises(ValueError, match=">= 2022"):
        e2.assert_schedule_without_scores(games)


def test_schedule_without_points_passes():
    games = pd.DataFrame(
        {
            "season": [2021, 2022],
            "home_points": [np.nan] * 2,
            "away_points": [np.nan] * 2,
        }
    )
    e2.assert_schedule_without_scores(games)


@pytest.fixture
def lab(tmp_path, monkeypatch):
    """A tiny lab root with the pinned files replaced by fixtures."""
    games = pd.DataFrame(
        {
            "season": [2018, 2021, 2022, 2022],
            "week": [1, 1, 1, 2],
            "game_id": [1, 2, 3, 4],
            "kickoff_utc": pd.to_datetime(
                ["2018-09-01", "2021-09-04", "2022-09-03", "2022-09-10"], utc=True
            ),
            "home_team": ["A", "B", "C", "D"],
            "away_team": ["B", "C", "D", "A"],
            "home_points": [30.0, 21.0, 10.0, 99.0],
            "away_points": [20.0, 14.0, 17.0, 3.0],
        }
    )
    population = games[["season", "week", "game_id"]].assign(
        home_classification="fbs", away_classification="fbs"
    )
    neutral = pd.DataFrame(
        {"season": games.season, "game_id": games.game_id, "status": "non_neutral"}
    )
    files = {
        "features.parquet": games,
        "population.parquet": population,
    }
    for name, frame in files.items():
        frame.to_parquet(tmp_path / name, index=False)
    (tmp_path / "post.json").write_text("[]")

    def pin(name):
        return {"path": name, "sha256": sha256((tmp_path / name).read_bytes())}

    monkeypatch.setattr(e2, "FEATURE_FRAME", pin("features.parquet"))
    monkeypatch.setattr(e2, "POSTSEASON", pin("post.json"))
    monkeypatch.setattr(benchmarks, "GAME_POPULATION", pin("population.parquet"))
    storage, log, _ = make_storage()
    ref, _ = make_stage(
        storage, "neutral", "neutral-site", {benchmarks.NEUTRAL_FILE: parquet(neutral)}
    )
    monkeypatch.setattr(
        e2,
        "NEUTRAL_PIN",
        e2.StagePin(ref.key, ref.sha256, frozenset({benchmarks.NEUTRAL_FILE})),
    )
    reads = []
    real_read = e2.pq.read_table

    def spy(source, **kwargs):
        reads.append(kwargs)
        return real_read(source, **kwargs)

    monkeypatch.setattr(e2.pq, "read_table", spy)
    return tmp_path, storage, reads


def test_schedule_loader_projects_away_score_columns_and_returns_no_points(lab):
    root, storage, reads = lab

    games = e2.load_schedule(root, e2.SelectiveStageReader(storage))

    assert games[["home_points", "away_points"]].isna().all().all()
    assert len(games) == 4
    assert all(
        "home_points" not in (kw.get("columns") or [])
        for kw in reads
        if kw.get("columns")
    )
    assert games.kickoff_utc.dt.tz is not None


def test_target_loader_filters_seasons_before_python_and_returns_no_headline_rows(lab):
    root, _, reads = lab

    targets = e2.load_training_targets(root)

    assert set(targets.season) == {2018, 2021}
    (kwargs,) = [kw for kw in reads if "home_points" in (kw.get("columns") or [])]
    (_, op, seasons) = kwargs["filters"][0]
    assert op == "in" and max(seasons) < e2.FIRST_HEADLINE


def test_target_assertion_refuses_a_headline_season():
    frame = pd.DataFrame({"season": [2021, 2022]})

    with pytest.raises(ValueError, match="2022"):
        e2.assert_targets_allowed(frame)


def play_frame(rows: list[dict]) -> pd.DataFrame:
    base = {
        "season": 2018,
        "game_id": 1,
        "offense": "A",
        "defense": "B",
        "quarter": 2,
        "down": 1,
        "yards_to_first": 10,
        "yards_to_goal": 60,
        "yards_gained": 3,
        "st": 0,
        "penalty": 0,
        "twopoint": 0,
        "garbage": 0,
        "rush_attempt": 1,
        "dropback": 0,
        "play_type": "Rush",
        "play_number": 1,
        "play_text": "run for 3",
        "offense_score": 7,
        "defense_score": 7,
    }
    return pd.DataFrame([{**base, **row} for row in rows])


def test_play_projection_reduces_score_to_neutral_clip_and_garbage_check():
    raw = play_frame(
        [
            {"offense_score": 10, "defense_score": 7},  # +3 neutral
            {"offense_score": 31, "defense_score": 7},  # +24 not neutral
            {"offense_score": 0, "defense_score": 14},  # -14 neutral boundary
            {"offense_score": 40, "defense_score": 5, "quarter": 3, "garbage": 1},
            {"offense_score": 0, "defense_score": 27, "quarter": 4, "garbage": 1},
            {"offense_score": 0, "defense_score": 26, "quarter": 4, "garbage": 1},
        ]
    )

    out, report = e2.project_plays(raw)

    assert out.neutral.tolist() == [True, False, True, False, False, False]
    assert out.diff_clip.iloc[0] == 3 and out.diff_clip.iloc[2] == -14
    assert out.diff_clip.iloc[[1, 3, 4, 5]].isna().all()
    assert out.garbage_check.tolist() == [0, 0, 0, 1, 1, 0]
    assert report["garbage_agreement"] == pytest.approx(5 / 6)


def test_play_projection_drops_every_score_column_and_renames_distance():
    out, _ = e2.project_plays(play_frame([{}]))

    assert not set(e2.DROPPED_PLAY_COLUMNS) & set(out.columns)
    assert list(out.columns) == e2.PLAY_OUTPUT_COLUMNS
    assert out.distance.iloc[0] == 10


def test_play_text_rules_match_case_insensitively_and_ignore_knee():
    texts = [
        ("QB Kneel", "Rush"),
        ("clock stop SPIKE", "Pass"),
        ("knee injury timeout", "Rush"),
        ("Scramble for 5", "Rush"),
        ("sacked for -7", "Sack"),
        ("plain run", "Rush"),
        ("plain run", "Kneel Down"),
    ]
    raw = play_frame([{"play_text": t, "play_type": p} for t, p in texts])

    out, _ = e2.project_plays(raw)

    assert out.kneel.tolist() == [True, False, False, False, False, False, True]
    assert out.spike.tolist() == [False, True, False, False, False, False, False]
    assert out.scramble_text.tolist() == [
        False,
        False,
        False,
        True,
        False,
        False,
        False,
    ]
    assert out.sack_text.tolist() == [False, False, False, False, True, False, False]


def test_canonical_team_names_map_known_aliases_and_keep_unknown():
    assert e2.canonical_team_names(["Zzz State", None]) == ["Zzz State", None]


@pytest.fixture
def forecast_stages(monkeypatch):
    storage, log, _ = make_storage()
    parent = pd.DataFrame(
        {
            "season": [2022, 2023, 2024, 2025],
            "week": 1,
            "game_id": [10, 11, 12, 13],
            "population": "fbs_fbs",
            "fold": 1,
            "fit_through_season": [2021, 2022, 2023, 2024],
            "mu_margin": [6.0, 0.0, -4.0, 2.0],
            "mu_total": [50.0, 40.0, 60.0, 44.0],
        }
    )
    history = pd.DataFrame(
        {
            "season": [2018, 2019, 2021],
            "week": 1,
            "game_id": [1, 2, 3],
            "population": "fbs_fbs",
            "fold": 1,
            "fit_through_season": [2017, 2018, 2019],
            "f3a_home": 1.0,
            "f3a_away": 1.0,
            "blend_f3a_v5_home": [30.0, 28.0, 27.0],
            "blend_f3a_v5_away": [20.0, 21.0, 22.0],
        }
    )
    feasible = {
        "historical_folds": {str(s): {"valid": True} for s in (2018, 2019, 2021)}
    }
    p_ref, _ = make_stage(
        storage,
        "parent",
        "parent",
        {
            "forecast_parent.parquet": parquet(parent),
            "outcomes.parquet": b"never-read",
        },
    )
    h_ref, _ = make_stage(
        storage,
        "history",
        "history",
        {
            "earlier_fold_forecasts.parquet": parquet(history),
            "feasibility.json": json.dumps(feasible).encode(),
        },
    )
    monkeypatch.setattr(
        e2, "PARENT_PIN", e2.StagePin(p_ref.key, p_ref.sha256, e2.PARENT_PIN.children)
    )
    monkeypatch.setattr(
        e2, "HISTORY_PIN", e2.StagePin(h_ref.key, h_ref.sha256, e2.HISTORY_PIN.children)
    )
    log.log.clear()
    return storage, log, history


def test_forecast_loader_builds_team_points_and_never_reads_outcomes(forecast_stages):
    storage, log, _ = forecast_stages

    forecasts = e2.load_forecasts(e2.SelectiveStageReader(storage))

    row = forecasts.loc[forecasts.game_id.eq(10)].iloc[0]
    assert (row.blend_home, row.blend_away) == (28.0, 22.0)  # (50+6)/2, (50-6)/2
    assert set(forecasts.season) == {2018, 2019, 2021, 2022, 2023, 2024, 2025}
    assert not any(key.endswith("outcomes.parquet") for _, key in log.log)
    assert "mu_margin" not in forecasts.columns


def test_forecast_loader_refuses_in_fold_history(forecast_stages, monkeypatch):
    storage, _, history = forecast_stages
    bad = history.assign(fit_through_season=history.season)
    reader = e2.SelectiveStageReader(storage)
    monkeypatch.setattr(
        e2,
        "load_history",
        lambda r: {"forecasts": bad},
    )

    with pytest.raises(ValueError, match="out of fold"):
        e2.load_forecasts(reader)


def test_team_rows_attach_blend_points_and_flag_a_missing_game(forecast_stages):
    storage, _, _ = forecast_stages
    forecasts = e2.load_forecasts(e2.SelectiveStageReader(storage))
    games = pd.DataFrame(
        {
            "season": [2022, 2022],
            "week": 1,
            "game_id": [10, 99],
            "kickoff_utc": pd.Timestamp("2022-09-03", tz="UTC"),
            "home_team": ["A", "C"],
            "away_team": ["B", "D"],
            "home_fbs": True,
            "away_fbs": True,
        }
    )

    with pytest.raises(ValueError, match="lacks a blend"):
        e2.team_rows(games, forecasts)

    rows = e2.team_rows(games.iloc[:1], forecasts)
    assert rows.set_index("team").blend_points.to_dict() == {"A": 28.0, "B": 22.0}
    assert rows.is_home.tolist() == [True, False]


def test_team_rows_keep_only_fbs_vs_fbs_games():
    games = pd.DataFrame(
        {
            "season": 2015,
            "week": 1,
            "game_id": [1, 2],
            "kickoff_utc": pd.Timestamp("2015-09-05", tz="UTC"),
            "home_team": ["A", "C"],
            "away_team": ["B", "D"],
            "home_fbs": [True, True],
            "away_fbs": [True, False],
        }
    )

    rows = e2.team_rows(games)

    assert set(rows.game_id) == {1} and rows.blend_points.isna().all()


# ------------------------------------------------------------------ guard
@pytest.mark.parametrize(
    "token",
    [
        *e2.pl._FORBIDDEN_KEY_TOKENS,
        "mae",
        "error",
        "residual",
        "loss",
    ],
)
def test_guard_rejects_each_forbidden_token_at_any_depth(token):
    with pytest.raises(ValueError):
        e2.assert_e2_guard({"ok": [{"nested": {f"x_{token.upper()}_y": 1}}]})


def test_guard_passes_the_descriptive_replacement_names():
    e2.assert_e2_guard(
        {
            "covered_share": 0.9,
            "lambda_coef": 0.1,
            "reliability_lower": 0.2,
            "reliability_upper": 0.4,
            "target_variance": 1.0,
        }
    )


def test_own_receipt_keys_pass_the_guard():
    e2.assert_e2_guard(e2.LOADER_AUDIT)
    storage, log, _ = make_storage()
    reader = e2.SelectiveStageReader(storage)
    env = e2.Environment(
        storage=storage,
        lab_root=Path("."),
        commit=lambda: "a" * 40,
        git_show=lambda s: b"",
        read_repo_file=lambda p: b"",
        protocol_id=lambda: "p",
        schedule_loader=e2.load_schedule,
        target_loader=e2.load_training_targets,
        forecast_loader=e2.load_forecasts,
        play_loader=e2.load_plays,
    )
    e2.assert_e2_guard(e2.access_receipt(env, reader))


@pytest.mark.parametrize("kind", [k for k in e2.ALLOWLIST_A])
def test_every_real_kind_accepts_its_names_and_refuses_foreign_ones(kind):
    own = {
        name: {"covered_share": 1}
        for name in e2.ALLOWLIST_A[kind]
        if name.endswith(".json")
    }
    e2.validate_export(kind, own, e2.stage_identity(kind, "a" * 12))

    with pytest.raises(e2.ExportRefusedError, match="allowlist"):
        e2.validate_export(
            kind, {"replicates.json": [{"synthetic": True}]}, "e2-feasibility-x"
        )
    with pytest.raises(e2.ExportRefusedError, match="allowlist"):
        e2.validate_export(kind, {"anything_else.json": {}}, "e2-feasibility-x")


def test_real_stage_refuses_a_metric_key_inside_an_allowed_child():
    with pytest.raises(ValueError, match="forbidden"):
        e2.validate_export(
            "measurements", {"covered_share.json": {"mean_abs_error": 1}}, "id"
        )


def test_unknown_stage_kind_fails_closed():
    with pytest.raises(e2.ExportRefusedError, match="unknown"):
        e2.validate_export("mystery", {}, "id")


def test_real_stage_refuses_outcome_columns_in_a_frame():
    frame = pd.DataFrame({"game_id": [1], "home_points": [3.0]})

    with pytest.raises(e2.ExportRefusedError, match="outcome"):
        e2.validate_export("fold-2022", {"predictions.parquet": frame}, "id")


def test_no_colocation_of_prediction_and_outcome_columns():
    with pytest.raises(e2.ExportRefusedError, match="co-located"):
        e2.assert_no_colocation(["game_id", "blend_points", "away_points"])
    e2.assert_no_colocation(["game_id", "blend_points", "int_points"])
    e2.assert_no_colocation(["season", "game_id", "home_points", "away_points"])


def test_loader_outputs_never_colocate_predictions_with_outcomes(forecast_stages, lab):
    storage, _, _ = forecast_stages
    forecasts = e2.load_forecasts(e2.SelectiveStageReader(storage))
    e2.assert_no_colocation(forecasts.columns)
    e2.assert_no_colocation(
        e2.team_rows(
            pd.DataFrame(
                {
                    "season": [2022],
                    "week": 1,
                    "game_id": [10],
                    "kickoff_utc": pd.Timestamp("2022-09-03", tz="UTC"),
                    "home_team": ["A"],
                    "away_team": ["B"],
                    "home_fbs": True,
                    "away_fbs": True,
                }
            ),
            forecasts,
        ).columns
    )
    e2.assert_no_colocation(e2.load_training_targets(lab[0]).columns)
    e2.assert_no_colocation(e2.PLAY_OUTPUT_COLUMNS)


def test_synthetic_stage_needs_prefix_and_provenance_but_not_the_metric_guard():
    record = {"synthetic": True, "crps_gain": 0.1}
    receipts = {"replicates.json": [record], "receipt.json": {"commit": "c"}}

    e2.validate_export("synthetic", receipts, "e2-feasibility-synthetic-abc")

    with pytest.raises(e2.ExportRefusedError, match="start"):
        e2.validate_export("synthetic", receipts, "e2-feasibility-real-abc")
    with pytest.raises(e2.ExportRefusedError, match="synthetic: true"):
        e2.validate_export(
            "synthetic",
            {"replicates.json": [{"synthetic": True}, {"crps_gain": 1}]},
            "e2-feasibility-synthetic-abc",
        )
    with pytest.raises(e2.ExportRefusedError, match="allowlist"):
        e2.validate_export(
            "synthetic",
            {"profiles.parquet": pd.DataFrame()},
            "e2-feasibility-synthetic-abc",
        )


# ------------------------------------------------------------------ access receipt
def _env(storage, git=None, files=None):
    return e2.Environment(
        storage=storage,
        lab_root=Path("."),
        commit=lambda: "a" * 40,
        git_show=lambda spec: (git or {})[spec],
        read_repo_file=lambda path: (files or {})[path],
        protocol_id=lambda: "p",
        schedule_loader=e2.load_schedule,
        target_loader=e2.load_training_targets,
        forecast_loader=e2.load_forecasts,
        play_loader=e2.load_plays,
    )


def test_access_receipt_records_refusals_and_no_prohibited_open(mixed):
    storage, _, _, pin, _ = mixed
    reader = e2.SelectiveStageReader(storage)
    with pytest.raises(e2.StageAccessError):
        reader.child(pin, "outcomes.parquet")

    receipt = e2.access_receipt(_env(storage), reader)

    assert receipt["prohibited_file_opened"] is False
    assert receipt["prohibited_requests_refused"] == ["outcomes.parquet"]


def test_access_receipt_raises_when_a_prohibited_file_was_touched(mixed):
    storage, log, _, pin, _ = mixed
    storage.output.read(f"{RUNS}/phase-d-parent-x/outcomes.parquet")

    with pytest.raises(e2.StageAccessError, match="prohibited"):
        e2.access_receipt(_env(storage), e2.SelectiveStageReader(storage))


def test_access_receipt_asserts_no_headline_target_season():
    storage, _, _ = make_storage()
    env = _env(storage)
    reader = e2.SelectiveStageReader(storage)

    with pytest.raises(ValueError):
        e2.access_receipt(env, reader, pd.DataFrame({"season": [2021, 2022]}))
    ok = e2.access_receipt(env, reader, pd.DataFrame({"season": [2018, 2021]}))
    assert ok["latest_target_season"] == 2021


# ------------------------------------------------------------------ preflight
def test_contract_hash_mismatch_refuses_before_anything_else():
    storage, _, _ = make_storage()
    env = _env(storage, files={e2.CONTRACT_PATH: b"edited contract"})

    with pytest.raises(e2.PreflightError, match="contract file"):
        e2.preflight(env)


def _git(*args: str) -> bytes:
    try:
        return benchmarks._git(*args)
    except (subprocess.CalledProcessError, FileNotFoundError):
        pytest.skip("pinned commits are not available in this checkout")


def test_clarification_block_carries_text_date_commit_and_verified_hash():
    document = _git("show", f"{e2.CLARIFICATION['commit']}:{e2.RESULTS_PATH}")
    env = _env(
        make_storage()[0],
        git={f"{e2.CLARIFICATION['commit']}:{e2.RESULTS_PATH}": document},
    )

    block = e2.clarification_block(env)

    assert block["date"] == "2026-12-19"
    assert block["commit"] == e2.CLARIFICATION["commit"]
    assert block["results_doc_sha256"] == e2.CLARIFICATION["results_doc_sha256"]
    assert block["text"].startswith("## Implementation clarification")
    assert "r_S" in block["text"] and "Provenance" in block["text"]


def test_clarification_hash_mismatch_refuses():
    spec = f"{e2.CLARIFICATION['commit']}:{e2.RESULTS_PATH}"
    env = _env(
        make_storage()[0], git={spec: b"## Implementation clarification\nedited"}
    )

    with pytest.raises(e2.PreflightError, match="clarification"):
        e2.clarification_block(env)


def test_pinned_contract_review_and_contract_commit_hold_in_the_repository():
    contract = (ledger.REPO_ROOT / e2.CONTRACT_PATH).read_bytes()
    assert sha256(contract) == e2.CONTRACT_SHA256
    assert _git("show", f"{e2.CONTRACT_COMMIT}:{e2.CONTRACT_PATH}") == contract
    review = _git("show", f"{e2.REVIEW_COMMIT}:{e2.REVIEW_PATH}")
    assert sha256(review) == e2.REVIEW_SHA256


def test_external_file_report_flags_a_changed_blob():
    old, new = b"old", b"new"
    git = {}
    for i, path in enumerate(e2.EXTERNAL_FILES):
        git[f"{e2.RULES_COMMIT}:{path}"] = old
        git[f"HEAD:{path}"] = new if i == 0 else old
    report = e2.external_file_report(_env(make_storage()[0], git=git))

    changed = [p for p, r in report.items() if not r["unchanged"]]
    assert changed == [e2.EXTERNAL_FILES[0]]
    assert len(report) == 8


# ------------------------------------------------------------------ publishing
def _metadata(modules: dict | None = None) -> dict:
    return {"commit": "c" * 40, "module_sha256": modules or {}}


def test_publish_twice_identical_returns_one_stage_sha():
    storage, _, _ = make_storage()
    env = _env(storage)

    def build():
        return {
            "covered_share.json": {"covered_share": 0.97},
            "profiles.parquet": pd.DataFrame({"team": ["A"], "value": [1.5]}),
        }

    result = e2.publish_twice_identical(
        env, "measurements", "a" * 40, build, _metadata()
    )

    assert result["stage_key"].endswith(
        "e2-feasibility-measurements-aaaaaaaaaaaa/measurements.json"
    )
    assert set(result["receipt_sha256"]) == {"covered_share.json", "profiles.parquet"}


def test_publish_twice_detects_a_nondeterministic_rebuild():
    storage, _, _ = make_storage()
    calls = iter([0.1, 0.2])

    with pytest.raises((RuntimeError, ValueError)):
        e2.publish_twice_identical(
            _env(storage),
            "measurements",
            "a" * 40,
            lambda: {"covered_share.json": {"covered_share": next(calls)}},
            _metadata(),
        )


def test_every_stage_kind_has_a_valid_stage_argument():
    storage, _, _ = make_storage()
    env = _env(storage)
    for kind in e2.ALLOWLIST_A:
        stage, _ = e2.publish_stage(env, kind, "b" * 40, {}, _metadata())
        assert f"e2-feasibility-{kind}-" in stage.key


def test_synthetic_stage_is_marked_synthetic_in_its_metadata():
    storage, _, _ = make_storage()
    stage, _ = e2.publish_stage(
        _env(storage),
        "synthetic",
        "b" * 40,
        {"replicates.json": [{"synthetic": True, "x": 1}]},
        _metadata(),
    )
    payload = json.loads(storage.output.read(stage.key))
    assert payload["metadata"]["synthetic"] is True
    assert "e2-feasibility-synthetic-" in stage.key


def test_stage_metadata_records_hashes_pins_and_provenance(tmp_path):
    for path in e2.DEPENDENCY_MODULES:
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(path)
    receipt = {
        "commit": "c" * 40,
        "contract": {"sha256": e2.CONTRACT_SHA256},
        "review_pin": {"sha256": e2.REVIEW_SHA256},
        "external_files": {},
        "clarifications": e2.CLARIFICATION,
    }

    meta = e2.stage_metadata(
        _env(make_storage()[0]),
        receipt,
        inputs={"x": "h"},
        upstream={"history": {"k": "s"}},
        repo_root=tmp_path,
    )

    assert set(meta["module_sha256"]) == set(e2.DEPENDENCY_MODULES)
    assert meta["input_sha256"] == {"x": "h"}
    assert meta["upstream"] == {"history": {"k": "s"}}
    assert meta["contract"]["sha256"] == e2.CONTRACT_SHA256


# ------------------------------------------------------------------ currency
def test_docs_only_paths_are_never_dependencies():
    assert not any(p.startswith(e2.DOCS_ONLY_PREFIXES) for p in e2.DEPENDENCY_MODULES)
    with pytest.raises(ValueError, match="Docs-only"):
        e2.module_hashes(["docs/plans/x.md"])


@pytest.fixture
def published(tmp_path):
    for path in e2.DEPENDENCY_MODULES:
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(f"# {path}")
    storage, _, _ = make_storage()
    env = _env(storage)
    hashes = e2.module_hashes(e2.DEPENDENCY_MODULES, tmp_path)
    stages = {}
    for kind in ("measurements", "history", "derangements", "fold-2022"):
        ref, _ = e2.publish_stage(env, kind, "d" * 40, {}, _metadata(hashes))
        stages[kind] = (ref.key, ref.sha256)
    return tmp_path, env, stages


def test_currency_is_clean_when_no_dependency_changed(published):
    root, env, stages = published

    report = e2.verify_currency(env.reader(), stages, repo_root=root)

    assert report["reverify"] == []


def test_currency_flags_the_stage_and_everything_downstream(published):
    root, env, stages = published
    (root / "src/cks_picks_cfb/ratings_lab/e2_placebo.py").write_text("changed")

    report = e2.verify_currency(env.reader(), stages, repo_root=root)

    assert set(report["reverify"]) == {
        "measurements",
        "history",
        "derangements",
        "fold-2022",
    }


def test_currency_ignores_changes_to_docs(published):
    root, env, stages = published
    (root / "docs").mkdir()
    (root / "docs/note.md").write_text("edit")

    assert e2.verify_currency(env.reader(), stages, repo_root=root)["reverify"] == []


def test_currency_propagates_only_to_dependents(published):
    root, env, stages = published
    stages_without_history = {k: v for k, v in stages.items() if k != "history"}
    # a stage recorded with an older hash for one module marks only itself and dependents
    old = e2.module_hashes(e2.DEPENDENCY_MODULES, root)
    old["src/cks_picks_cfb/ratings_lab/e2_decisions.py"] = "0" * 64
    ref, _ = e2.publish_stage(env, "derangements", "e" * 40, {}, _metadata(old))
    stages_without_history["derangements"] = (ref.key, ref.sha256)

    report = e2.verify_currency(env.reader(), stages_without_history, repo_root=root)

    assert report["stages"]["measurements"]["stale"] is False
    assert report["stages"]["derangements"]["stale"] is True
    assert report["stages"]["fold-2022"]["stale_upstream"] == ["derangements"]
    assert set(report["reverify"]) == {"derangements", "fold-2022"}


# ------------------------------------------------------------------ command line
@pytest.mark.parametrize("name", ["history", "derangements", "fold-2022", "summary"])
def test_unimplemented_command_bodies_are_stubs(name):
    with pytest.raises(NotImplementedError):
        e2.HANDLERS[name](None)
