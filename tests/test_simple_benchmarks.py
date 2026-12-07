import hashlib
import json
import os
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import ledger
from cks_picks_cfb.ratings_lab.artifacts import ResearchArtifact, canonical_json
from scripts.research import simple_benchmarks as runner
from scripts.research.pooled_team_score_totals import population
from scripts.research.replay_frozen_p3 import SEASONS
from scripts.research.verify_v5_total_replay import KEYS

FBS = list(range(1, 121))
FCS_CLASS = {1001 + i: ("fcs", "ii", "unknown")[i % 3] for i in range(30)}
PROTOCOL_ID = "offseason_2027_v1"


def synthetic_frame(seed: int = 3) -> pd.DataFrame:
    """Load-inputs-shaped frame: 6 games per week, one FBS-vs-FCS on even weeks."""
    rng = np.random.default_rng(seed)
    rows = []
    for season in SEASONS:
        for week in range(1, 9):
            start = pd.Timestamp(f"{season}-09-01 16:00", tz="UTC") + pd.Timedelta(
                weeks=week - 1
            )
            order = [int(t) for t in rng.permutation(FBS)]
            pairs = list(zip(order[::2], order[1::2]))
            if week % 2 == 0:
                pairs[-1] = (pairs[-1][0], int(rng.choice(list(FCS_CLASS))))
            for slot, (home, away) in enumerate(pairs):
                game_id = season * 1000 + week * 70 + slot
                home_points = float(max(0, round(rng.normal(28 + home % 5, 9))))
                away_points = float(max(0, round(rng.normal(25 + away % 5, 9))))
                if game_id % 13 == 0:
                    away_points = home_points
                rows.append(
                    {
                        "season": season,
                        "week": week,
                        "game_id": game_id,
                        "kickoff_utc": start + pd.Timedelta(hours=slot),
                        "home_id": home,
                        "away_id": away,
                        "home_fbs": home in FBS,
                        "away_fbs": away in FBS,
                        "neutral": game_id % 11 == 0,
                        "home_points": home_points,
                        "away_points": away_points,
                        "season_type": "regular",
                        "home_team": f"T{home}",
                        "away_team": f"T{away}",
                    }
                )
    frame = pd.DataFrame(rows)
    frame["population"] = population(frame)
    frame["fcs_opponent_class"] = frame.away_id.map(FCS_CLASS)
    return frame


@pytest.fixture(scope="module")
def frame() -> pd.DataFrame:
    return synthetic_frame()


def fake_comparators(history: pd.DataFrame, seasons) -> tuple[pd.DataFrame, list]:
    out = []
    for season in seasons:
        train = history.loc[history.season.lt(season)]
        test = history.loc[history.season.eq(season), KEYS].copy()
        test["v5_home"] = 27.0 + test.game_id % 3
        test["v5_away"] = 24.0 + test.game_id % 2
        test["v5_total"] = test.v5_home + test.v5_away
        test["v5_margin"] = test.v5_home - test.v5_away
        test["train_mean_total"] = float((train.home_points + train.away_points).mean())
        out.append(test)
    return pd.concat(out, ignore_index=True), []


def fake_v5(frame: pd.DataFrame, window: str) -> pd.DataFrame:
    rows = frame.loc[frame.season.isin(runner.WINDOWS[window]), KEYS]
    return rows.assign(target="margin", variance=180.0)


def _write_parquet(path, table: pd.DataFrame) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    table.to_parquet(path, index=False)
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def lab(monkeypatch, tmp_path, frame):
    """Tmp local storage with neutral and preflight stages, CONFIG and pinned files."""
    commit = runner.subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=ledger.REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    def fake_git(*args):
        if args[0] == "status":
            return b""
        if args[0] == "rev-parse":
            return commit.encode()
        if args[0] == "show":
            return (ledger.REPO_ROOT / args[1].split(":", 1)[1]).read_bytes()
        raise AssertionError(args)

    monkeypatch.setattr(runner, "_git", fake_git)
    for name in list(os.environ):
        if name.startswith("CFB_R2_LAB_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("CFB_LAB_LOCAL_ROOT", str(tmp_path))
    storage = runner.open_research_storage()

    neutral = frame[["season", "game_id"]].assign(
        status=np.where(frame.neutral, "neutral", "non_neutral")
    )
    neutral_child = storage.write(
        key=f"{runner.NEUTRAL_PREFIX}/test/{runner.NEUTRAL_FILE}",
        data=runner._parquet(neutral),
    )
    neutral_stage = storage.publish_stage(
        stage="neutral-site",
        identity="neutral-test",
        children=[neutral_child],
        metadata={},
    )
    early = frame.loc[frame.season.isin(runner.WINDOWS["early"])]
    p3_child = storage.write(
        key=f"{runner.RUNS}/preflight-test/{runner.EARLY_P3_FILE}",
        data=runner._parquet(early[["season", "game_id"]].assign(p3=1.5)),
    )
    neutral_pin = {"key": neutral_stage.key, "sha256": neutral_stage.sha256}
    preflight_stage = storage.publish_stage(
        stage="preflight",
        identity="preflight-test",
        children=[p3_child],
        metadata={
            "early_p1_available": True,
            "neutral_stage": neutral_pin,
            "module_sha256": runner._module_sha256(),
            "input_sha256": {},
        },
    )
    config = tmp_path / "simple_benchmarks.json"
    config.write_text(
        json.dumps(
            {
                "neutral_stage": neutral_pin,
                "preflight_stage": {
                    "key": preflight_stage.key,
                    "sha256": preflight_stage.sha256,
                },
                "modules": runner._module_sha256(),
            }
        )
    )
    monkeypatch.setattr(runner, "CONFIG", config)

    for window in runner.WINDOWS:
        rows = frame.loc[frame.season.isin(runner.WINDOWS[window]), KEYS]
        path = f"pins/s1_{window}.parquet"
        digest = _write_parquet(tmp_path / path, rows.assign(s1_total=50.0))
        monkeypatch.setitem(runner.S1_PINS, window, {"path": path, "sha256": digest})
    headline = frame.loc[frame.season.isin(runner.WINDOWS["headline"])]
    digest = _write_parquet(
        tmp_path / "pins/p3.parquet", headline[["season", "game_id"]].assign(p3=2.0)
    )
    monkeypatch.setattr(runner, "P3_PIN", {"path": "pins/p3.parquet", "sha256": digest})

    monkeypatch.setattr(
        runner, "load_inputs", lambda root, neutral=None: runner.Inputs(frame, [])
    )
    monkeypatch.setattr(
        runner, "load_baseline_frame", lambda root: SimpleNamespace(frame=frame)
    )
    monkeypatch.setattr(runner, "comparators", fake_comparators)
    monkeypatch.setattr(runner, "_v5", lambda root, window: fake_v5(frame, window))
    expected = {
        window: (
            int(frame.season.isin(seasons).sum()),
            int((frame.season.isin(seasons) & frame.population.eq("fbs_fbs")).sum()),
        )
        for window, seasons in runner.WINDOWS.items()
    }
    monkeypatch.setattr(runner, "EXPECTED_GAMES", expected)
    return SimpleNamespace(root=tmp_path, storage=storage, commit=commit)


def _family(storage) -> list[str]:
    return [
        entry["run_id"]
        for entry in ledger.read_all(storage, PROTOCOL_ID)
        if entry["family"] == runner.FAMILY
    ]


def test_score_early_then_headline_registers_looks_and_writes_outputs(monkeypatch, lab):
    seen = []
    real_ridge = runner.models.ridge_forecasts
    real_elo = runner.models.elo_forecasts

    def spy(real):
        def wrapped(games, *args, **kwargs):
            seen.append(int(games.season.max()))
            return real(games, *args, **kwargs)

        return wrapped

    monkeypatch.setattr(runner.models, "ridge_forecasts", spy(real_ridge))
    monkeypatch.setattr(runner.models, "elo_forecasts", spy(real_elo))

    early = runner.score("early", lab.root)

    assert seen and max(seen) <= 2021
    assert _family(lab.storage) == [early["run_id"]]
    metrics = json.loads(
        (lab.root / "output" / early["outputs"][2]["key"]).read_bytes()
    )
    assert set(metrics["populations"]) == {"fbs_fbs", "fbs_fcs"}
    assert set(metrics["fbs_fcs_by_opponent_class"]) == {"fcs", "ii", "unknown"}
    ridge_total = metrics["populations"]["fbs_fbs"]["point_mae_gains"]["ridge"]["total"]
    assert set(ridge_total) == {"v5", "tm", "s1", "control"}
    assert metrics["p1_scored"] and isinstance(metrics["integrity_failure"], bool)
    predictions = pd.read_parquet(lab.root / "output" / early["outputs"][0]["key"])
    assert set(predictions.season) == set(runner.WINDOWS["early"])

    headline = runner.score("headline", lab.root)

    assert _family(lab.storage) == [early["run_id"], headline["run_id"]]
    with pytest.raises(ValueError, match="already registered"):
        runner.score("early", lab.root)


def test_score_headline_without_early_look_refuses_before_append(lab):
    with pytest.raises(ValueError, match="exactly the early look"):
        runner.score("headline", lab.root)

    assert _family(lab.storage) == []


def test_score_ledger_family_not_gaining_entry_raises_before_fit(monkeypatch, lab):
    monkeypatch.setattr(
        runner.ledger,
        "append",
        lambda storage, entry: ResearchArtifact("x", "ratings-lab/v1/x", "0", 0),
    )
    monkeypatch.setattr(
        runner, "_window_predictions", lambda *a: pytest.fail("fitted before check")
    )

    with pytest.raises(RuntimeError, match="did not gain"):
        runner.score("early", lab.root)


def test_score_module_hash_mismatch_refuses_before_ledger_write(lab):
    config = json.loads(runner.CONFIG.read_text())
    config["modules"][runner.MODULES[1]] = "0" * 64
    runner.CONFIG.write_text(json.dumps(config))

    with pytest.raises(ValueError, match="Module SHA mismatch"):
        runner.score("early", lab.root)

    assert ledger.read_all(lab.storage, PROTOCOL_ID) == []


def test_score_dirty_working_tree_refuses_before_storage(monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "_git", lambda *args: b" M scripts/x.py\n")
    monkeypatch.setattr(
        runner, "open_research_storage", lambda: pytest.fail("storage opened")
    )

    with pytest.raises(RuntimeError, match="not clean"):
        runner.score("early", tmp_path)


def test_score_unknown_window_refused_before_git(monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "_git", lambda *args: pytest.fail("git called"))

    with pytest.raises(ValueError, match="Unknown window"):
        runner.score("selection", tmp_path)


# ------------------------------------------------------------------ preflight seams
def _stored(variance: float, count: int) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "season": 2022,
                "target": t,
                "variance": variance,
                "calibration_count": count,
            }
            for t in ("margin", "total")
        ]
    )


def test_variance_recipe_miss_raises(monkeypatch):
    monkeypatch.setattr(runner, "_calibration_variance", lambda f, **k: (100.0, 50))

    assert runner.check_variance_recipe(None, _stored(100.0, 50), (2022,))
    with pytest.raises(ValueError, match="recipe miss"):
        runner.check_variance_recipe(None, _stored(100.1, 50), (2022,))
    with pytest.raises(ValueError, match="recipe miss"):
        runner.check_variance_recipe(None, _stored(100.0, 49), (2022,))


def test_early_lineage_miss_drops_p1_without_raising(monkeypatch):
    monkeypatch.setattr(runner, "_calibration_variance", lambda f, **k: (100.0, 50))
    stored = pd.concat(
        _stored(99.0, 50).assign(season=s) for s in runner.WINDOWS["early"]
    )

    lineage = runner.early_lineage(None, stored)

    assert lineage["passed"] is False and "recipe miss" in lineage["error"]


def _early_v5_case():
    games = pd.DataFrame(
        {"season": 2018, "week": 1, "game_id": [1, 2], "v5_margin": [3.0, -1.0]}
    ).assign(v5_total=[50.0, 40.0])
    stored = pd.concat(
        [
            games[KEYS].assign(target="margin", prediction=games.v5_margin),
            games[KEYS].assign(target="total", prediction=games.v5_total),
        ]
    )
    return games, stored


@pytest.mark.parametrize("miss", ["keys", "margin", "total"])
def test_early_v5_key_or_parity_miss_raises(monkeypatch, miss):
    monkeypatch.setitem(runner.EXPECTED_GAMES, "early", (2, 2))
    games, stored = _early_v5_case()
    assert runner.check_early_v5(games, stored)["margin_max_absolute_difference"] == 0
    if miss == "keys":
        stored = stored.assign(game_id=stored.game_id.replace(2, 3))
    else:
        stored.loc[stored.target.eq(miss), "prediction"] += 1e-6

    with pytest.raises(ValueError, match="keys differ|parity failed"):
        runner.check_early_v5(games, stored)


def _p1_case(n: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    stored = pd.DataFrame(
        {
            "season": 2023,
            "week": 1,
            "game_id": range(n),
            "target": "margin",
            "actual": np.where(np.arange(n) % 2, 7.0, -3.0),
            "prediction": 2.0,
            "variance": 150.0,
        }
    )
    flags = stored[["season", "game_id"]].assign(fbs=True)
    return stored, flags


def test_p1_count_miss_raises():
    stored, flags = _p1_case(10)

    with pytest.raises(ValueError, match="P1 needs"):
        runner.reproduce_p1(stored, flags)


def test_p1_metric_miss_raises(monkeypatch):
    monkeypatch.setattr(runner, "P1_GAMES", 10)
    stored, flags = _p1_case(10)

    with pytest.raises(ValueError, match="P1 reproduction failed"):
        runner.reproduce_p1(stored, flags)


# ------------------------------------------------------------------ neutral join
KEYS_8520 = pd.DataFrame({"season": [2021, 2021, 2022], "game_id": [1, 2, 3]})
POSTSEASON = [[2021, 99]]


def _source(rows) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["season", "game_id", "neutral_site"])


def test_neutral_join_statuses_postseason_excluded_and_conflicts_counted():
    primary = _source([(2021, 1, True), (2021, 2, False), (2021, 99, True)])
    second = _source([(2021, 2, True), (2022, 3, None), (2021, 99, False)])

    table = runner.join_neutral_sources(
        KEYS_8520, {"primary_neutral": primary, "second_neutral": second}, POSTSEASON
    )

    assert table.status.tolist() == ["neutral", "conflict", "unknown"]
    counts = runner.neutral_counts(table)
    assert counts["2021"]["conflict"] == 1 and counts["2022"]["unknown"] == 1


def test_neutral_join_duplicates_and_unexplained_extras_fail():
    duplicate = _source([(2021, 1, True), (2021, 1, True)])
    extra = _source([(2024, 7, False)])

    with pytest.raises(ValueError, match="duplicate"):
        runner.join_neutral_sources(
            KEYS_8520, {"primary_neutral": duplicate, "second_neutral": extra[:0]}, []
        )
    with pytest.raises(ValueError, match="outside the 8,520"):
        runner.join_neutral_sources(
            KEYS_8520, {"primary_neutral": extra[:0], "second_neutral": extra}, []
        )


def test_neutral_join_lake_unplayed_keys_are_excluded_before_key_checks():
    lake = pd.DataFrame(
        {
            "season": [2024, 2024],
            "game_id": [3, 7],
            "season_type": ["regular", "regular"],
            "completed": [True, False],
        }
    )
    extra = _source([(2024, 7, False)])

    excluded = runner.unplayed_lake_keys(lake)
    table = runner.join_neutral_sources(
        KEYS_8520, {"primary_neutral": extra[:0], "second_neutral": extra}, excluded
    )

    assert excluded == [[2024, 7]]
    assert table.status.tolist() == ["unknown", "unknown", "unknown"]


# ------------------------------------------------------------------ P3 source
@pytest.fixture
def p3_source(monkeypatch, tmp_path):
    source = (
        tmp_path / "repo/.worktrees/model-head-start-evidence/p3/predictions.parquet"
    )
    source.parent.mkdir(parents=True)
    source.write_bytes(b"frozen p3")
    digest = hashlib.sha256(b"frozen p3").hexdigest()
    monkeypatch.setattr(
        runner, "P3_PIN", {"path": "mirror/p3.parquet", "sha256": digest}
    )
    return source


def test_p3_source_argument_and_git_common_dir_fallback(
    monkeypatch, tmp_path, p3_source
):
    explicit = tmp_path / "elsewhere.parquet"
    assert runner.resolve_p3_source(explicit) == explicit
    monkeypatch.setattr(runner, "_git", lambda *a: f"{tmp_path}/repo/.git\n".encode())

    resolved = runner.resolve_p3_source(None)

    assert resolved == p3_source
    copied = runner.mirror_p3(tmp_path / "lab", resolved)
    assert copied.read_bytes() == b"frozen p3"
    assert runner.mirror_p3(tmp_path / "lab", resolved) == copied


def test_p3_wrong_source_sha_refuses_before_copy(tmp_path, p3_source):
    p3_source.write_bytes(b"tampered")

    with pytest.raises(ValueError, match="source SHA"):
        runner.mirror_p3(tmp_path / "lab", p3_source)

    assert not (tmp_path / "lab/mirror/p3.parquet").exists()


def test_p3_existing_destination_with_wrong_sha_raises(tmp_path, p3_source):
    destination = tmp_path / "lab/mirror/p3.parquet"
    destination.parent.mkdir(parents=True)
    destination.write_bytes(b"stale")

    with pytest.raises(ValueError, match="checksum mismatch"):
        runner.mirror_p3(tmp_path / "lab", p3_source)


# ------------------------------------------------------------------ metrics seams
def test_team_error_is_per_game_mean_of_side_errors():
    rows = pd.DataFrame(
        {
            "home_points": [30.0],
            "away_points": [10.0],
            "x_home": [20.0],
            "x_away": [20.0],
        }
    )

    assert runner.team_error(rows, "x").tolist() == [10.0]


def test_base_rate_uses_strictly_earlier_decisive_seasons():
    history = pd.DataFrame(
        {
            "season": [2018, 2018, 2018, 2019, 2019],
            "home_points": [21, 10, 7, 30, 0],
            "away_points": [14, 17, 7, 0, 3],
        }
    )

    rates = runner.base_rate(history, (2019, 2021))

    assert rates == {2019: 0.5, 2021: 0.5}


def test_training_means_use_earlier_seasons_and_identities():
    history = pd.DataFrame(
        {
            "season": [2018, 2018, 2019],
            "week": 1,
            "game_id": [1, 2, 3],
            "home_points": [30.0, 20.0, 99.0],
            "away_points": [10.0, 20.0, 0.0],
        }
    )

    means = runner.training_means(history, history.loc[history.season.eq(2019)])

    assert means[["tm_home", "tm_away", "tm_total", "tm_margin"]].iloc[0].tolist() == [
        25.0,
        15.0,
        40.0,
        10.0,
    ]


def test_population_metrics_remove_ties_before_probability(frame):
    rows = frame.loc[frame.season.eq(2021) & frame.population.eq("fbs_fbs")].copy()
    for arm in ("ridge", "control", "v5", "tm"):
        rows[f"{arm}_home"], rows[f"{arm}_away"] = 27.0, 24.0
        rows[f"{arm}_total"], rows[f"{arm}_margin"] = 51.0, 3.0
    rows = rows.assign(
        elo_p=0.6, elo_margin=3.0, p3_margin=2.0, s1_total=50.0, p1=0.55, base_rate=0.58
    )
    ties = int(rows.home_points.eq(rows.away_points).sum())
    assert ties > 0

    result = runner.population_metrics(rows, {})

    assert result["ties_removed_from_probability"] == ties
    assert result["probability_gains"]["log_loss"]["p1"]["n"] == len(rows) - ties


def test_integrity_failure_flags_control_ci_above_zero():
    def population_(lower):
        gains = {"tm": {"n": 9, "block_ci95": [lower, lower + 1]}}
        return {"point_mae_gains": {"control": {t: gains for t in runner.TARGETS}}}

    clean = runner.integrity_failure({"fbs_fbs": population_(-0.1)})
    failed = runner.integrity_failure(
        {"fbs_fbs": population_(-0.1), "fbs_fcs": population_(0.2)}
    )

    assert clean == {"integrity_failure": False, "triggered_by": []}
    assert failed["integrity_failure"] and failed["triggered_by"][0] == "fbs_fcs:team"


def test_canonical_metrics_serializable_for_small_class(frame):
    rows = frame.loc[frame.season.eq(2021)].head(1).copy()
    for arm in ("ridge", "control", "v5", "tm"):
        rows[f"{arm}_home"], rows[f"{arm}_away"] = 27.0, 24.0
        rows[f"{arm}_total"], rows[f"{arm}_margin"] = 51.0, 3.0
    rows = rows.assign(elo_p=0.6, elo_margin=3.0, p3_margin=2.0, s1_total=50.0)

    assert canonical_json(runner.population_metrics(rows, {}))
