import json
import os

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.data.lake import DatasetRef
from cks_picks_cfb.ratings_lab import ledger
from cks_picks_cfb.ratings_lab.artifacts import ResearchStorage, sha256
from scripts.research import build_classification_crosswalk
from scripts.research import repeatable_signals as signals
from scripts.research import success_rate_ridge as runner

PROTOCOL_ID = "offseason_2027_v1"
# A plays weeks 1-4, is off in week 5 and plays weeks 6-8.
SCHEDULE = {
    1: [("A", "B"), ("C", "D"), ("E", "F")],
    2: [("C", "A"), ("D", "E"), ("F", "B")],
    3: [("A", "D"), ("B", "E"), ("C", "F")],
    4: [("E", "A"), ("F", "D"), ("B", "C")],
    5: [("B", "D"), ("C", "E")],
    6: [("A", "F"), ("D", "C"), ("E", "B")],
    7: [("B", "A"), ("D", "F"), ("E", "C")],
    8: [("A", "C"), ("F", "E"), ("D", "B")],
}
SUCCESS_RATE = {"A": 0.7, "B": 0.5, "C": 0.6, "D": 0.3, "E": 0.4, "F": 0.2}


# ------------------------------------------------------------------ synthetic games
def make_games(season: int = 2019) -> pd.DataFrame:
    rows = []
    for week, pairs in SCHEDULE.items():
        start = pd.Timestamp(f"{season}-09-05 16:00", tz="UTC") + pd.Timedelta(
            weeks=week - 1
        )
        for slot, (home, away) in enumerate(pairs):
            rows.append(
                {
                    "season": season,
                    "week": week,
                    "game_id": season * 1000 + week * 10 + slot,
                    "kickoff_utc": start + pd.Timedelta(hours=slot),
                    "home_team": home,
                    "away_team": away,
                    "population": "fbs_fbs",
                    "neutral": False,
                    "home_conference": None,
                    "away_conference": None,
                    "home_points": 20.0,
                    "away_points": 17.0,
                }
            )
    return pd.DataFrame(rows)


def make_plays(games: pd.DataFrame, no_valid: set = frozenset()) -> pd.DataFrame:
    """Ten first-down rushes per team-game; `no_valid` teams have no valid down."""
    rows = []
    for game in games.itertuples(index=False):
        for offense in (game.home_team, game.away_team):
            successes = round(10 * SUCCESS_RATE[offense]) + game.week % 2
            for number in range(10):
                rows.append(
                    {
                        "season": game.season,
                        "game_id": game.game_id,
                        "offense": offense,
                        "play_type": "Rush",
                        "quarter": 1,
                        "st": 0,
                        "penalty": 0,
                        "twopoint": 0,
                        "garbage": 0,
                        "down": 0 if offense in no_valid else 1,
                        "yards_to_first": 10,
                        "yards_to_goal": 75,
                        "yards_gained": 6 if number < successes else 1,
                        "ppa": 0.0,
                        "dropback": 0,
                        "interception_turnover": 0,
                        "fumble_turnover": 0,
                    }
                )
    return pd.DataFrame(rows)


def assemble_weekly(games: pd.DataFrame, plays: pd.DataFrame) -> tuple:
    values = signals.unit_values(runner.success_values(games, plays), games)
    return values, runner.weekly_inputs(values, games)


def predictions(games: pd.DataFrame) -> pd.DataFrame:
    return games.assign(
        home_fbs=True,
        away_fbs=True,
        ridge_home=21.0,
        ridge_away=19.0,
        v5_home=22.0,
        v5_away=18.0,
        p3_margin=3.0,
    )


# ------------------------------------------------------------------ weekly assembly
def test_checkpoint_reached_in_bye_week_has_parity_row_but_no_forecast_row():
    games = make_games()
    values, weekly = assemble_weekly(games, make_plays(games))
    checkpoints, _ = signals.checkpoint_rows(games)
    reference = signals.input_rows(values, games, ("success_rate",))

    bye = checkpoints.query("team == 'A' and checkpoint == 4")
    assert bye.week.tolist() == [5]
    assert runner.check_parity(checkpoints, weekly, reference)["rows"] == len(
        checkpoints
    )
    assert len(weekly.query("team == 'A' and week == 5")) == 1

    rows = runner.attach_inputs(runner.team_rows(predictions(games)), weekly)
    week5 = rows.loc[rows.week.eq(5)]
    assert "A" not in set(week5.team)
    permuted = runner.control_values(rows).loc[week5.index]
    assert sorted(permuted) == sorted(week5.success_rate)


def test_parity_refuses_a_changed_value():
    games = make_games()
    values, weekly = assemble_weekly(games, make_plays(games))
    checkpoints, _ = signals.checkpoint_rows(games)
    reference = signals.input_rows(values, games, ("success_rate",))
    reference.loc[reference.unit.eq("offense"), "success_rate"] += 1e-12

    with pytest.raises(ValueError, match="values differ"):
        runner.check_parity(checkpoints, weekly, reference)


def test_empty_history_yields_no_rows_and_one_game_history_yields_values(monkeypatch):
    games = make_games().query("week <= 2")
    real, calls = signals.window_inputs, []
    monkeypatch.setattr(
        signals, "window_inputs", lambda w, m: calls.append(len(w)) or real(w, m)
    )

    _, weekly = assemble_weekly(games, make_plays(games))

    assert calls == [12]  # week 1 has no history and never reaches the adjuster
    assert set(weekly.week) == {2}
    assert weekly.prior_games.eq(1).all()
    assert weekly.success_rate.notna().all()


def test_zero_valid_plays_is_a_zero_denominator():
    games = make_games().query("week <= 3")

    _, weekly = assemble_weekly(games, make_plays(games, no_valid={"A"}))
    a = weekly.loc[weekly.team.eq("A")]
    assert a.success_rate.isna().all()
    assert set(a.cause) == {"zero_denominator"}
    assert weekly.loc[weekly.team.ne("A"), "success_rate"].notna().all()

    _, nobody = assemble_weekly(games, make_plays(games, no_valid=set("ABCDEF")))
    assert nobody.success_rate.isna().all()
    assert set(nobody.cause) == {"zero_denominator"}


def test_prior_week_game_unavailable_at_the_cutoff_is_excluded():
    games = make_games().query("week <= 3").reset_index(drop=True)
    cutoff = games.loc[games.week.eq(3), "kickoff_utc"].min()
    late = games.week.eq(2) & games.away_team.eq("A")
    games.loc[late, "kickoff_utc"] = cutoff - pd.Timedelta(hours=5)

    _, weekly = assemble_weekly(games, make_plays(games))

    at_three = weekly.loc[weekly.week.eq(3)].set_index("team").prior_games
    assert at_three.to_dict() == {"A": 1, "B": 2, "C": 1, "D": 2, "E": 2, "F": 2}


def test_a_later_play_leaves_every_earlier_input_bit_identical():
    games = make_games()
    plays = make_plays(games)
    _, before = assemble_weekly(games, plays)
    changed = plays.copy()
    changed.loc[changed.game_id.isin(games.query("week >= 5").game_id), "down"] = 0

    _, after = assemble_weekly(games, changed)

    pd.testing.assert_frame_equal(
        after.loc[after.week.le(5)], before.loc[before.week.le(5)], check_exact=True
    )
    assert not after.equals(before)


# ------------------------------------------------------------------ candidate
def make_rows(seed: int = 3) -> pd.DataFrame:
    """Team rows for every training and scored season, one FBS-vs-FCS game each."""
    rng = np.random.default_rng(seed)
    rows = []
    for season in (*runner.TRAIN_ONLY, *runner.SCORED):
        for week in range(1, 7):
            for slot in range(4):
                fcs = slot == 3
                for side, team in (("home", 2 * slot), ("away", 2 * slot + 1)):
                    fbs = not (fcs and side == "away")
                    seen = fbs and week > 1
                    z = rng.normal(0.4, 0.1) if seen else np.nan
                    r0 = rng.normal(27, 3)
                    rows.append(
                        {
                            "season": season,
                            "week": week,
                            "game_id": season * 1000 + week * 10 + slot,
                            "team": f"T{team}",
                            "role": side,
                            "population": "fbs_fcs" if fcs else "fbs_fbs",
                            "fbs": fbs,
                            "r0": r0,
                            "v5": r0 + rng.normal(0, 1),
                            "actual": r0
                            + (20 * (z - 0.4) if seen else 0)
                            + rng.normal(0, 3),
                            "p3_margin": 1.0,
                            "success_rate": z,
                            "prior_games": week - 1 if fbs else 0,
                            "cause": None
                            if seen
                            else ("no_eligible_game" if fbs else "fcs_team"),
                        }
                    )
    return pd.DataFrame(rows).sort_values([*runner.KEYS, "role"], ignore_index=True)


def test_beta_uses_earlier_seasons_only_with_training_moments():
    rows = make_rows()
    base = runner.fit_betas(rows, "success_rate").set_index("season")
    changed = rows.copy()
    later = changed.season.ge(2023)
    changed.loc[later, "actual"] += 50
    changed.loc[later, "success_rate"] *= 3

    after = runner.fit_betas(changed, "success_rate").set_index("season")

    pd.testing.assert_frame_equal(after.loc[:2023], base.loc[:2023], check_exact=True)
    assert after.loc[2024, "beta"] != base.loc[2024, "beta"]
    train = rows.query(
        "population == 'fbs_fbs' and season < 2022 and success_rate.notna()"
    )
    z = (train.success_rate - train.success_rate.mean()) / train.success_rate.std(
        ddof=0
    )
    expected = (z * (train.actual - train.r0)).sum() / (z * z).sum()
    assert base.loc[2022, "beta"] == pytest.approx(expected, rel=1e-12)


def test_missing_input_keeps_r0_and_is_counted_by_cause():
    out, _ = runner.forecast(make_rows())
    scored = out.loc[out.season.isin(runner.SCORED)]
    missing = scored.success_rate.isna()

    for arm in ("r1", "control"):
        pd.testing.assert_series_equal(
            scored.loc[missing, arm], scored.loc[missing, "r0"], check_names=False
        )
    assert not np.isclose(scored.loc[~missing, "r1"], scored.loc[~missing, "r0"]).any()
    assert out.loc[~out.season.isin(runner.SCORED), "r1"].isna().all()
    assert runner.coverage(out)["2022:fbs_fcs"]["missing"] == {
        "fcs_team": 6,
        "no_eligible_game": 1,
    }


def test_attach_inputs_names_fcs_and_unplayed_rows():
    games = make_games().query("week <= 2").reset_index(drop=True)
    _, weekly = assemble_weekly(games, make_plays(games))
    forecasts = predictions(games)
    forecasts.loc[forecasts.week.eq(2), "away_fbs"] = False

    rows = runner.attach_inputs(runner.team_rows(forecasts), weekly)

    assert set(rows.loc[rows.week.eq(1), "cause"]) == {"no_eligible_game"}
    fcs = rows.loc[~rows.fbs]
    assert set(fcs.cause) == {"fcs_team"}
    assert fcs.success_rate.isna().all()


def test_control_is_seeded_and_keeps_missing_rows_missing():
    rows = make_rows()

    control = runner.control_values(rows)

    pd.testing.assert_series_equal(control, runner.control_values(rows))
    pd.testing.assert_series_equal(control.isna(), rows.success_rate.isna())
    assert not control.equals(rows.success_rate)
    for _, group in rows.groupby(["season", "week"]):
        np.testing.assert_array_equal(
            np.sort(control[group.index].dropna()),
            np.sort(group.success_rate.dropna()),
        )


@pytest.mark.parametrize("season", [2014, 2020, 2026])
def test_season_guard_refuses_excluded_seasons(season):
    games = make_games(season).query("week == 1")

    with pytest.raises(ValueError, match="refused"):
        runner.success_values(games, make_plays(games))
    with pytest.raises(ValueError, match="refused"):
        runner.team_rows(predictions(games))


@pytest.mark.parametrize(
    "gain, lower, upper, decision",
    [
        (0.05, 1e-9, 0.09, "advance"),
        (0.05, 0.0, 0.09, "inconclusive"),
        (0.049, 0.01, 0.09, "inconclusive"),
        (0.01, -0.02, 0.049, "close"),
        (0.01, -0.02, 0.05, "inconclusive"),
    ],
)
def test_decision_rule_boundaries(gain, lower, upper, decision):
    assert runner.decide(gain, lower, upper) == decision


def test_the_two_team_rows_of_a_game_resample_together():
    rows, betas = runner.forecast(make_rows())
    # Home rows gain exactly one point and away rows lose it in every game.
    home = rows.role.eq("home")
    rows["actual"] = 0.0
    rows["r0"] = 10.0
    rows["r1"] = np.where(home, 9.0, 11.0)

    primary = runner.metrics(rows, betas, 0.18)["primary"]

    fbs = rows.season.isin(runner.SCORED) & rows.population.eq("fbs_fbs")
    assert primary["n"] == fbs.sum() / 2
    assert primary["mean_diff"] == 0.0
    assert primary["block_ci95"] == [0.0, 0.0]


def test_cancellation_change_splits_total_error_change():
    rows, betas = runner.forecast(make_rows())

    change = runner.metrics(rows, betas, 0.18)["cancellation"]["change_r1_minus_r0"]

    assert change["total_absolute_error"] == pytest.approx(
        change["summed_absolute_team_error"] - change["cancellation"]
    )


# ------------------------------------------------------------------ one look
def _head() -> str:
    return runner.benchmarks._git("rev-parse", "HEAD").decode().strip()


@pytest.fixture
def lab(monkeypatch, tmp_path):
    """A declared run over a local lab, the real ledger and synthetic team rows."""
    for name in list(os.environ):
        if name.startswith("CFB_R2_LAB_"):
            monkeypatch.delenv(name)
    commit = _head()
    real_git = runner.benchmarks._git
    read_protocol = ledger.git_protocol_reader

    def git(*args):
        if args[0] == "show":  # the runner under test may be uncommitted
            return (ledger.REPO_ROOT / args[1].split(":", 1)[1]).read_bytes()
        return real_git(*args)

    monkeypatch.setattr(runner.benchmarks, "_git", git)
    # CI checks out one commit, so a "different commit" cannot be a real ancestor.
    monkeypatch.setattr(ledger, "git_protocol_reader", lambda _: read_protocol(commit))
    monkeypatch.setattr(runner.benchmarks, "_require_clean", lambda: commit)
    monkeypatch.setattr(runner, "assemble", lambda root, storage: make_rows())

    class Lab:
        other_commit = "0" * 40

        def open(self, name: str):
            self.root = tmp_path / name
            monkeypatch.setenv("CFB_LAB_LOCAL_ROOT", str(self.root))
            monkeypatch.setattr(runner, "CONFIG", self.root / "config.json")
            self.storage = runner.benchmarks._local_storage()
            (self.root / "input.bin").write_bytes(b"pinned")
            self.declare("success-rate-ridge-preflight-test", mde=0.18)
            return self

        def declare(self, identity: str, mde: float):
            stage = self.storage.publish_stage(
                stage="preflight",
                identity=identity,
                children=[],
                metadata={
                    "module_sha256": runner._module_sha256(),
                    "input_sha256": {"input.bin": sha256(b"pinned")},
                    "power": {"mde": mde},
                },
            )
            runner.declare(stage.key)

        def looks(self):
            return ledger.read_all(self.storage, PROTOCOL_ID)

        def output(self, name: str) -> bytes:
            key = f"{runner.RUNS}/success-rate-ridge-{commit[:12]}/{name}"
            return self.storage.output.read(key)

        def outputs(self):
            names = ("team_rows.parquet", "betas.parquet", "metrics.json")
            return [self.output(name) for name in names]

    return Lab()


def test_second_score_is_refused_and_report_registers_no_look(lab):
    lab.open("lab")
    assert lab.looks() == []  # declaring registers nothing
    with pytest.raises(ValueError, match="no registered look"):
        runner.run(lab.root, report=True)
    assert lab.looks() == []

    first = runner.run(lab.root, report=False)
    saved = lab.outputs()
    with pytest.raises(ValueError, match="second scoring look is refused"):
        runner.run(lab.root, report=False)
    again = runner.run(lab.root, report=True)

    assert again == first
    assert lab.outputs() == saved
    assert [(e["family"], e["look_count"]) for e in lab.looks()] == [(runner.FAMILY, 1)]
    assert json.loads(saved[2])["decision"] == first["decision"]


@pytest.mark.parametrize("interrupt", ["after_registration", "after_first_artifact"])
def test_interrupted_run_resumes_with_identical_outputs(lab, monkeypatch, interrupt):
    lab.open("clean")
    runner.run(lab.root, report=False)
    expected = lab.outputs()

    lab.open("interrupted")
    with monkeypatch.context() as patch:
        if interrupt == "after_registration":

            def fail(root, storage):
                raise KeyboardInterrupt

            patch.setattr(runner, "assemble", fail)
        else:
            write = ResearchStorage.write

            def write_then_fail(self, *, key, data):
                ref = write(self, key=key, data=data)
                if key.endswith("team_rows.parquet"):
                    raise KeyboardInterrupt
                return ref

            patch.setattr(ResearchStorage, "write", write_then_fail)
        with pytest.raises(KeyboardInterrupt):
            runner.run(lab.root, report=False)
    assert len(lab.looks()) == 1

    runner.run(lab.root, report=False)

    assert lab.outputs() == expected
    assert len(lab.looks()) == 1


@pytest.mark.parametrize("change", ["commit", "config", "preflight", "input"])
def test_resume_with_a_changed_declaration_stops(lab, monkeypatch, change):
    lab.open("lab")
    with monkeypatch.context() as patch:

        def fail(root, storage):
            raise KeyboardInterrupt

        patch.setattr(runner, "assemble", fail)
        with pytest.raises(KeyboardInterrupt):
            runner.run(lab.root, report=False)

    if change == "commit":
        monkeypatch.setattr(
            runner.benchmarks, "_require_clean", lambda: lab.other_commit
        )
        match = "refusing to resume"
    elif change == "config":
        config = json.loads(runner.CONFIG.read_text())
        runner.CONFIG.write_text(json.dumps({**config, "delta": 0.01}))
        match = "CONFIG differs"
    elif change == "preflight":
        lab.declare("success-rate-ridge-preflight-other", mde=0.2)
        match = "refusing to resume"
    else:
        (lab.root / "input.bin").write_bytes(b"changed")
        match = "checksum mismatch"

    with pytest.raises(ValueError, match=match):
        runner.run(lab.root, report=False)
    assert len(lab.looks()) == 1
    with pytest.raises(FileNotFoundError):
        lab.output("team_rows.parquet")


def test_mirror_preflight_declare_and_score_chain_together(lab, monkeypatch):
    lab.open("lab")
    payload = runner.benchmarks._parquet(pd.DataFrame({"season": [2022, 2022]}))
    ref = DatasetRef(
        dataset="byplay",
        version_id="v1",
        schema_version="byplay_v1",
        content_sha=sha256(payload),
        uri="lake/byplay",
    )
    lake = type("Lake", (), {"read_bytes": lambda self, uri: payload})()
    monkeypatch.setattr(build_classification_crosswalk, "_lake_source", lambda: lake)
    monkeypatch.setattr(runner, "silver_byplay_refs", lambda root: {2022: ref})
    runner.mirror_silver(lab.root)

    games = make_games()
    values, weekly = assemble_weekly(games, make_plays(games))
    reference = signals.input_rows(values, games, ("success_rate",))
    dummy = lab.storage.publish_stage(
        stage="silver-mirror", identity="increment-three", children=[], metadata={}
    )
    proxy = {"mde": 0.18, "exploratory": True}
    for name, value in {
        "MIRROR3_STAGE": {"key": dummy.key, "sha256": dummy.sha256},
        "input_pins": lambda root, stage: {"input.bin": sha256(b"pinned")},
        "load_weekly": lambda root, storage: (None, games, weekly),
        "read_predictions": lambda root: predictions(games),
        "replay_r0": lambda root, neutral: {},
        "_increment3_rows": lambda storage: reference,
        "power": lambda root: proxy,
    }.items():
        monkeypatch.setattr(runner, name, value)

    stage = runner.preflight(lab.root)
    assert runner.preflight(lab.root) == stage  # create-once rerun
    assert lab.looks() == []
    runner.declare(stage["stage_key"])

    assert runner.run(lab.root, report=False)["exploratory"] is True


def test_pinned_input_hashes_carry_the_contract_prefixes():
    pins = {
        "549723d1": runner.R0_PINS["early"]["sha256"],
        "82313a93": runner.R0_PINS["headline"]["sha256"],
        "a27b2585": runner.METRICS_PIN["sha256"],
        "1840a888": runner.INCREMENT3_STAGE["sha256"],
        "b4713213": runner.MIRROR3_STAGE["sha256"],
    }
    assert all(
        digest.startswith(prefix) and len(digest) == 64
        for prefix, digest in pins.items()
    )
