"""Behavior tests for the EPA adjusted lab stage (``scripts/research/cfbfastr_epa_adjusted.py``).

A small synthetic league stands in for 2021: four FBS teams (A-D), one FCS team (X), nine games
in weeks 1-4 (one FBS-vs-FCS, one neutral). The Increment 7 receipt and the pinned inputs are
written to a temporary lab root; no real lab data is read.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.epa.team_metrics import COVERAGE_COUNTS, METRIC_ORDER
from scripts.research import cfbfastr_epa_adjusted as stage
from scripts.research import cfbfastr_epa_pilot as pilot
from scripts.research import cfbfastr_epa_team as team_stage

# (game_id, week, home, away, neutral)
GAMES = [
    (201, 1, "A", "B", False),
    (202, 1, "C", "D", False),
    (203, 2, "A", "C", False),
    (204, 2, "B", "D", False),
    (205, 2, "A", "X", False),
    (206, 3, "A", "D", False),
    (207, 3, "B", "C", True),
    (208, 4, "B", "A", False),
    (209, 4, "D", "C", False),
]
IDS = {"A": 1, "B": 2, "C": 3, "D": 4, "X": 5}
CONTRACT = {"games": 9, "included": 8, "excluded": 1, "roster": 4}
ACTIVE = 5
POSTSEASON_ID = 299


def build_league() -> dict:
    cls, schedule, neutral, metrics = [], [], [], []
    n = 0
    for game_id, week, home, away, is_neutral in GAMES:
        cls.append(
            {
                "season": 2021,
                "week": week,
                "game_id": game_id,
                "home_id": IDS[home],
                "away_id": IDS[away],
                "population": "fbs_fcs" if "X" in (home, away) else "fbs_fbs",
            }
        )
        schedule.append(
            {
                "season": 2021,
                "week": week,
                "game_id": game_id,
                "home_team": home,
                "away_team": away,
            }
        )
        neutral.append(
            {
                "season": 2021,
                "game_id": game_id,
                "status": "neutral" if is_neutral else "non_neutral",
            }
        )
        for team, opponent in ((home, away), (away, home)):
            for metric in METRIC_ORDER:
                n += 1
                denominator = float(8 + n % 5)
                numerator = float(np.sin(n)) * denominator
                for role, owner, other in (
                    ("offense", team, opponent),
                    ("defense", opponent, team),
                ):
                    metrics.append(
                        {
                            "season": 2021,
                            "game_id": game_id,
                            "week": week,
                            "team": owner,
                            "opponent": other,
                            "role": role,
                            "metric": metric,
                            "numerator": numerator,
                            "denominator": denominator,
                            "value": numerator / denominator,
                            **dict.fromkeys(COVERAGE_COUNTS, 1),
                        }
                    )
    # A postseason game the schedule must drop.
    schedule.append({**schedule[0], "week": 5, "game_id": POSTSEASON_ID})
    return {
        "classification": pd.DataFrame(cls),
        "schedule": pd.DataFrame(schedule),
        "neutral": pd.DataFrame(neutral),
        "teams": [
            {
                "id": i,
                "school": school,
                "classification": "fcs" if school == "X" else "fbs",
            }
            for school, i in IDS.items()
        ],
        "metrics": pd.DataFrame(metrics),
    }


@pytest.fixture
def league() -> dict:
    return build_league()


def sources(league: dict) -> stage.Sources:
    schedule = league["schedule"]
    return stage.Sources(
        league["classification"],
        league["neutral"],
        league["teams"],
        schedule[schedule["game_id"] != POSTSEASON_ID],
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


def _files(lab: dict) -> list[Path]:
    return [p for p in lab["root"].rglob("*") if p.is_file()]


def write_receipt(league: dict, *, stage_name=team_stage.STAGE_NAME, **meta):
    storage = _storage()
    name = stage.PREDECESSOR_IDENTITY
    child = storage.write(
        key=f"{stage.RUNS}/{name}/{team_stage.GAME_METRICS_FILE}",
        data=pilot._frame_bytes(league["metrics"]),
    )
    metadata = {"identity": name, "season": 2021, "passed": True, **meta}
    return storage.publish_stage(
        stage=stage_name, identity=name, children=[child], metadata=metadata
    )


def write_inputs(lab: dict, league: dict) -> dict:
    """Write the pinned inputs under the lab root and return their pins."""
    root = lab["root"]
    storage = _storage()
    schedule = pilot._frame_bytes(league["schedule"])
    files = {
        "classification": ("cls.parquet", pilot._frame_bytes(league["classification"])),
        "teams": ("teams.json", json.dumps(league["teams"]).encode()),
        "schedule": ("schedule.parquet", schedule),
        "postseason": ("post.json", json.dumps([[2021, POSTSEASON_ID]]).encode()),
    }
    pins = {}
    for name, (path, data) in files.items():
        (root / path).write_bytes(data)
        pins[name] = {"path": path, "sha256": hashlib.sha256(data).hexdigest()}
    child = storage.write(
        key="ratings-lab/v1/v6-foundation/simple-benchmarks/neutral-site/test/"
        f"{stage.benchmarks.NEUTRAL_FILE}",
        data=pilot._frame_bytes(league["neutral"]),
    )
    ref = storage.publish_stage(
        stage="neutral-site",
        identity="simple-benchmarks-neutral-site-test",
        children=[child],
        metadata={},
    )
    pins["neutral_site"] = {"key": ref.key, "sha256": ref.sha256}
    return pins


@pytest.fixture
def setup(lab, league) -> dict:
    ref = write_receipt(league)
    return {"sha": ref.sha256, "pins": write_inputs(lab, league), "league": league}


def run(setup, **kwargs):
    kwargs.setdefault("contract", CONTRACT)
    kwargs.setdefault("active_week", ACTIVE)
    kwargs.setdefault("predecessor_sha256", setup["sha"])
    kwargs.setdefault("pins", setup["pins"])
    return stage.run_stage(**kwargs)


def execute(league: dict, contract=CONTRACT):
    """``execute_stage`` on in-memory frames, without receipt or input files."""
    predecessor = stage.Predecessor("epa-team-2021-test", "s" * 64, league["metrics"])
    return stage.execute_stage(
        _storage(),
        predecessor,
        sources(league),
        {"classification": {"path": "x", "sha256": "y"}},
        stage.repository_state(),
        contract,
        ACTIVE,
    )


def inputs(league: dict, contract=CONTRACT):
    return stage.build_inputs(sources(league), league["metrics"], contract, ACTIVE)


# --- happy path --------------------------------------------------------------------------


def test_stage_writes_children_and_passes_every_check(lab, setup) -> None:
    result = run(setup)

    assert result["identity"].startswith("epa-adjusted-2021-")
    assert all(result["checks"].values()) and len(result["checks"]) == 10
    run_dir = lab["root"] / "output" / Path(result["stage_key"]).parent
    assert sorted(p.name for p in run_dir.iterdir()) == sorted(
        [
            "epa-adjusted.json",
            "adjusted_snapshots.parquet",
            "game_population.parquet",
            "report.json",
            "report.md",
        ]
    )
    games = pd.read_parquet(run_dir / "game_population.parquet")
    assert len(games) == 9 and int(games["included"].sum()) == 8
    assert games.set_index("game_id").loc[207, ["home_site", "away_site"]].tolist() == [
        "neutral",
        "neutral",
    ]
    snapshots = pd.read_parquet(run_dir / "adjusted_snapshots.parquet")
    assert sorted(snapshots["as_of_week"].unique()) == [3, 4, 5]
    assert set(snapshots["metric"]) == set(METRIC_ORDER)
    assert "X" not in set(snapshots["team"])
    report = json.loads((run_dir / "report.json").read_text())
    assert report["population"]["included"] == 8
    assert report["army_navy"]["tolerance"] == 1e-9
    assert "Army-Navy 2021" in (run_dir / "report.md").read_text()


def test_raw_only_metrics_are_pooled_with_null_adjustment_columns(lab, league) -> None:
    _, games, rows = inputs(league)
    snapshots, _ = stage.build_snapshots(rows, range(3, ACTIVE + 1))
    raw = snapshots[snapshots["metric"].isin(stage.RAW_METRICS)]
    one = raw[
        (raw["as_of_week"] == 4)
        & (raw["team"] == "A")
        & (raw["role"] == "offense")
        & (raw["metric"] == "cfbfastr_epa_pass")
    ].iloc[0]
    window = rows[
        (rows["week"] < 4)
        & (rows["team"] == "A")
        & (rows["role"] == "offense")
        & (rows["metric"] == "cfbfastr_epa_pass")
    ]

    assert one["numerator"] == pytest.approx(window["numerator"].sum())
    assert one["games"] == len(window)
    assert raw[stage.ADJUSTMENT_COLUMNS[1:]].isna().all().all()
    assert raw["raw"].notna().all()


def test_each_adjusted_metric_is_adjusted_once_over_included_games(
    lab, league, monkeypatch
) -> None:
    calls = []
    real = stage.adjusted_epa_metric

    def spy(frame, **kwargs):
        calls.append((kwargs["metric"], kwargs["active_week"], set(frame["game_id"])))
        return real(frame, **kwargs)

    monkeypatch.setattr(stage, "adjusted_epa_metric", spy)
    execute(league)

    assert [c[0] for c in calls] == list(stage.ADJUSTED_METRICS)
    assert all(c[1] == ACTIVE and 205 not in c[2] for c in calls)


def test_receipt_metadata_records_pins_counts_and_method(lab, setup) -> None:
    result = run(setup)
    _, payload = _storage().stage_at(result["stage_key"])
    meta = payload["metadata"]

    assert meta["registry_checksum"] == stage.cfbfastr_registry_checksum()
    assert meta["adjustment_method"] == stage.ADJUSTMENT_METHOD
    assert meta["counts"]["included"] == 8 and meta["counts"]["excluded"] == 1
    assert meta["pins"]["team_receipt"]["sha256"] == setup["sha"]
    assert meta["pins"]["schedule"] == setup["pins"]["schedule"]


def test_rerun_returns_identical_stage(lab, setup) -> None:
    first = run(setup)
    before = {p: p.read_bytes() for p in _files(lab)}
    second = run(setup)

    assert first == second
    assert {p: p.read_bytes() for p in _files(lab)} == before


# --- identity ----------------------------------------------------------------------------


def test_identity_changes_with_each_hash_input(lab, setup, monkeypatch) -> None:
    predecessor = stage.load_predecessor(_storage(), expected_sha=setup["sha"])
    pins = stage.stage_pins(predecessor, setup["pins"])
    identity = stage.stage_identity(pins, "a" * 40)

    assert identity == stage.stage_identity(pins, "a" * 40)
    assert identity != stage.stage_identity(pins, "b" * 40)
    for name in pins:
        changed = {**pins, name: {**pins[name], "sha256": "f" * 64}}
        assert identity != stage.stage_identity(changed, "a" * 40)
    monkeypatch.setattr(stage, "STAGE_NAME", "epa-other")
    assert identity != stage.stage_identity(pins, "a" * 40)
    monkeypatch.setattr(stage, "STAGE_NAME", "epa-adjusted")
    monkeypatch.setattr(stage, "SEASON", 2022)
    assert identity != stage.stage_identity(pins, "a" * 40)


# --- pins and receipt --------------------------------------------------------------------


@pytest.mark.parametrize(
    "pin", ["classification", "teams", "schedule", "postseason", "neutral_site"]
)
def test_sha_mismatch_of_a_pin_stops_before_any_write(lab, setup, pin) -> None:
    pins = {**setup["pins"], pin: {**setup["pins"][pin], "sha256": "0" * 64}}
    before = _files(lab)

    with pytest.raises(stage.AdjustedStageError, match="mismatch|refused"):
        run(setup, pins=pins)
    assert _files(lab) == before


def test_predecessor_sha_mismatch_stops_before_any_write(lab, setup) -> None:
    before = _files(lab)
    with pytest.raises(stage.AdjustedStageError, match="expected"):
        run(setup, predecessor_sha256="0" * 64)
    assert _files(lab) == before


def test_missing_predecessor_is_refused(lab, league) -> None:
    with pytest.raises(stage.AdjustedStageError, match="not found"):
        stage.load_predecessor(_storage())


@pytest.mark.parametrize(
    ("meta", "message"),
    [
        ({"passed": False}, "did not pass"),
        ({"season": 2022}, "not for season"),
        ({"identity": "epa-team-2021-other"}, "does not describe itself"),
    ],
)
def test_receipt_that_does_not_qualify_is_refused(lab, league, meta, message) -> None:
    ref = write_receipt(league, **meta)
    with pytest.raises(stage.AdjustedStageError, match=message):
        stage.load_predecessor(_storage(), expected_sha=ref.sha256)


def test_receipt_with_altered_metadata_is_refused_by_the_pinned_sha(
    lab, league
) -> None:
    write_receipt(league, extra="changed")
    with pytest.raises(stage.AdjustedStageError, match="expected"):
        stage.load_predecessor(_storage())


def test_receipt_with_tampered_child_is_refused(lab, setup) -> None:
    child = (
        lab["root"]
        / "output"
        / stage.RUNS
        / stage.PREDECESSOR_IDENTITY
        / team_stage.GAME_METRICS_FILE
    )
    child.write_bytes(child.read_bytes() + b"x")
    with pytest.raises(ValueError, match="checksum mismatch"):
        stage.load_predecessor(_storage(), expected_sha=setup["sha"])


# --- guards ------------------------------------------------------------------------------


def test_r2_dirty_tree_and_other_seasons_are_refused(lab, setup, monkeypatch) -> None:
    with pytest.raises(stage.AdjustedStageError, match="2021 only"):
        run(setup, season=2022)
    lab["dirty"] = True
    with pytest.raises(RuntimeError, match="not clean"):
        run(setup)
    lab["dirty"] = False
    monkeypatch.setenv("CFB_R2_LAB_BUCKET", "bucket")
    with pytest.raises(RuntimeError, match="Local lab storage required"):
        run(setup)


# --- hard-check failures: inputs ---------------------------------------------------------


def test_clean_inputs_pass_every_prefit_check(league) -> None:
    checks, games, rows = inputs(league)

    assert all(c["passed"] for c in checks.values()) and len(checks) == 7
    assert len(games) == 9 and len(rows) == 8 * 2 * 2 * 5
    assert rows["site"].value_counts().to_dict() == {
        "home": 70,
        "away": 70,
        "neutral": 20,
    }


@pytest.mark.parametrize("status", ["unknown", "conflict", "missing"])
def test_unknown_neutral_status_stops_before_fitting(
    lab, league, status, monkeypatch
) -> None:
    league["neutral"] = (
        league["neutral"].iloc[1:]
        if status == "missing"
        else (
            league["neutral"].assign(
                status=lambda f: f["status"].where(f["game_id"] != 203, status)
            )
        )
    )
    monkeypatch.setattr(
        stage,
        "adjusted_epa_metric",
        lambda *a, **k: pytest.fail("adjuster must not run"),
    )

    with pytest.raises(stage.AdjustedStageError, match="neutral_status"):
        execute(league)
    assert _files(lab) == []


def test_ordered_identity_mismatch_stops(lab, league) -> None:
    league["schedule"].loc[league["schedule"]["game_id"] == 203, "away_team"] = "B"
    with pytest.raises(stage.AdjustedStageError, match="ordered_identity"):
        execute(league)
    assert _files(lab) == []


def test_swapped_home_away_for_a_non_neutral_game_stops(lab, league) -> None:
    schedule = league["schedule"]
    mask = schedule["game_id"] == 201
    schedule.loc[mask, ["home_team", "away_team"]] = ["B", "A"]

    checks, _, _ = inputs(league)
    assert not checks["ordered_identity"]["passed"]
    with pytest.raises(stage.AdjustedStageError, match="ordered_identity"):
        execute(league)


def test_swapped_classification_ids_stop(league) -> None:
    cls = league["classification"]
    mask = cls["game_id"] == 206
    cls.loc[mask, ["home_id", "away_id"]] = [IDS["D"], IDS["A"]]
    assert not inputs(league)[0]["ordered_identity"]["passed"]


def test_week_mismatch_on_one_game_stops(lab, league) -> None:
    league["schedule"].loc[league["schedule"]["game_id"] == 204, "week"] = 3
    with pytest.raises(stage.AdjustedStageError, match="key_sets"):
        execute(league)
    assert _files(lab) == []


def test_increment7_missing_a_game_stops(league) -> None:
    league["metrics"] = league["metrics"][league["metrics"]["game_id"] != 209]
    checks, games, rows = inputs(league)
    assert not checks["key_sets"]["passed"] and games is None and rows is None


def test_games_past_the_last_window_stop(league) -> None:
    assert not stage.build_inputs(sources(league), league["metrics"], CONTRACT, 4)[0][
        "key_sets"
    ]["passed"]


@pytest.mark.parametrize(
    "contract",
    [
        {**CONTRACT, "included": 7, "excluded": 2},
        {**CONTRACT, "games": 10},
        {**CONTRACT, "roster": 5},
    ],
)
def test_wrong_contract_counts_stop(lab, league, contract) -> None:
    with pytest.raises(stage.AdjustedStageError, match="Hard checks failed"):
        execute(league, contract)
    assert _files(lab) == []


def test_included_team_outside_the_roster_stops(league) -> None:
    league["teams"][3]["classification"] = "fcs"
    checks, _, _ = inputs(league, {**CONTRACT, "roster": 3})
    assert not checks["included_teams_in_roster"]["passed"]


def test_broken_mirror_stops(lab, league) -> None:
    metrics = league["metrics"]
    mask = (
        (metrics["game_id"] == 201)
        & (metrics["role"] == "defense")
        & (metrics["metric"] == "cfbfastr_epa_pass")
    )
    metrics.loc[mask, "numerator"] += 0.5

    assert not inputs(league)[0]["offense_defense_mirror"]["passed"]
    with pytest.raises(stage.AdjustedStageError, match="offense_defense_mirror"):
        execute(league)


def test_wrong_venue_signs_fail(league) -> None:
    _, _, rows = inputs(league)
    assert stage.check_venue_signs(rows)["passed"]

    swapped = rows.copy()
    first = swapped[(swapped["game_id"] == 201) & (swapped["team"] == "A")].index
    swapped.loc[first, "site"] = "away"
    assert not stage.check_venue_signs(swapped)["passed"]

    not_neutral = rows.copy()
    not_neutral.loc[not_neutral["game_id"] == 207, "site"] = "home"
    assert not stage.check_venue_signs(not_neutral)["passed"]

    unknown = rows.copy()
    unknown.loc[unknown.index[0], "site"] = "unknown"
    assert not stage.check_venue_signs(unknown)["passed"]


def test_row_for_a_team_outside_its_game_has_no_venue_sign(league) -> None:
    metrics = league["metrics"]
    metrics.loc[(metrics["game_id"] == 201) & (metrics["team"] == "A"), "team"] = "C"
    assert not inputs(league)[0]["venue_signs"]["passed"]


# --- hard-check failures: snapshots ------------------------------------------------------


@pytest.fixture
def fitted(league):
    _, _, rows = inputs(league)
    snapshots, pooled = stage.build_snapshots(rows, range(3, ACTIVE + 1))
    return snapshots, pooled


def test_clean_snapshots_pass_every_postfit_check(fitted) -> None:
    snapshots, pooled = fitted
    assert stage.check_raw_equals_pool(snapshots, pooled)["passed"]
    assert stage.check_decomposition(snapshots)["passed"]
    assert stage.check_ranks(snapshots, pooled)["passed"]


def test_altered_pool_fails_raw_check(fitted) -> None:
    snapshots, pooled = fitted
    for column, delta in (("numerator", 1e-6), ("denominator", 1.0), ("games", 1)):
        altered = snapshots.copy()
        altered.loc[0, column] += delta
        assert not stage.check_raw_equals_pool(altered, pooled)["passed"]
    assert not stage.check_raw_equals_pool(snapshots.iloc[1:], pooled)["passed"]


def test_altered_raw_fails_raw_check(fitted) -> None:
    snapshots, pooled = fitted
    altered = snapshots.copy()
    altered.loc[0, "raw"] += 1e-6
    assert not stage.check_raw_equals_pool(altered, pooled)["passed"]


def test_unclosed_decomposition_fails(fitted) -> None:
    snapshots, _ = fitted
    altered = snapshots.copy()
    index = altered.index[altered["adjusted"].notna()][0]
    altered.loc[index, "opponent_adjustment"] += 1e-6
    assert not stage.check_decomposition(altered)["passed"]


def test_wrong_ranks_or_cohort_fail(fitted) -> None:
    snapshots, pooled = fitted
    index = snapshots.index[snapshots["adjusted"].notna()][0]

    ranked = snapshots.copy()
    ranked.loc[index, "adjusted_rank"] = 99
    assert not stage.check_ranks(ranked, pooled)["passed"]

    cohort = snapshots.copy()
    cohort.loc[index, "cohort_size"] = 99
    assert not stage.check_ranks(cohort, pooled)["passed"]

    raw_only = snapshots.copy()
    raw_index = raw_only.index[raw_only["adjusted"].isna()][0]
    raw_only.loc[raw_index, "adjusted_rank"] = 1
    assert not stage.check_ranks(raw_only, pooled)["passed"]


def test_offense_ranks_higher_better_and_defense_lower_better(fitted) -> None:
    snapshots, _ = fitted
    last = snapshots[
        (snapshots["as_of_week"] == ACTIVE)
        & (snapshots["metric"] == "cfbfastr_epa_per_play")
    ]
    for role, best in (("offense", "max"), ("defense", "min")):
        part = last[last["role"] == role]
        top = part.loc[part["adjusted_rank"] == 1, "adjusted"].iloc[0]
        assert top == getattr(part["adjusted"], best)()
