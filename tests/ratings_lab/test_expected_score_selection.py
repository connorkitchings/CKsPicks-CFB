import io
import json
import os

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import ledger
from cks_picks_cfb.ratings_lab.artifacts import sha256
from scripts.research import expected_score_selection as runner

PROTOCOL_ID = "offseason_2027_v1"
EARLY = (2018, 2019, 2021)
WEEKS, SLOTS = 6, 4  # per season; the last slot of each week is FBS-vs-FCS
FIXTURE_POPULATIONS = {"fbs_fbs": 72, "fbs_fcs": 24}


@pytest.fixture(autouse=True)
def fixture_populations(monkeypatch):
    monkeypatch.setattr(runner, "POPULATIONS", FIXTURE_POPULATIONS)


# ------------------------------------------------------------------ synthetic inputs
def make_inputs(control_error: float = 0.5, v5_from=(*EARLY, *runner.SCORED)) -> dict:
    """Pinned-shaped frames. R1 halves V5's errors, so it wins; P3's margin is bad.

    `control_error` scales V5's errors into the placebo: 0.5 makes it equal to R1.
    """
    rng = np.random.default_rng(7)
    rows, games, p3 = [], [], []
    for season in (*EARLY, *runner.SCORED):
        for week in range(1, WEEKS + 1):
            for slot in range(SLOTS):
                key = {
                    "season": season,
                    "week": week,
                    "game_id": season * 1000 + week * 10 + slot,
                }
                population = "fbs_fcs" if slot == SLOTS - 1 else "fbs_fbs"
                points = rng.integers(10, 40, 2).astype(float)
                error = rng.normal(0, 8, 2)
                v5, r0 = points + error, points + 0.9 * error
                p3_margin = float(points[0] - points[1] + 30)
                scored = season in runner.SCORED
                for side, i in (("home", 0), ("away", 1)):
                    rows.append(
                        key
                        | {
                            "population": population,
                            "p3_margin": p3_margin,
                            "role": side,
                            "team": f"{side}{slot}",
                            "fbs": True,
                            "r0": r0[i],
                            "v5": v5[i],
                            "actual": points[i],
                            "prior_games": week - 1,
                            "r1": points[i] + 0.5 * error[i] if scored else np.nan,
                            "control": points[i] + control_error * error[i]
                            if scored
                            else np.nan,
                        }
                    )
                games.append(
                    key
                    | {
                        "home_team": f"home{slot}",
                        "away_team": f"away{slot}",
                        "population": population,
                        "p3_margin": p3_margin,
                        "v5_home": v5[0],
                        "v5_away": v5[1],
                        "ridge_home": r0[0],
                        "ridge_away": r0[1],
                        "home_points": points[0],
                        "away_points": points[1],
                    }
                )
                if scored:
                    p3.append(
                        {
                            "season": season,
                            "game_id": key["game_id"],
                            "actual_margin": points[0] - points[1],
                            "fbs_vs_fbs": population == "fbs_fbs",
                            "p3": p3_margin,
                        }
                    )
    games = pd.DataFrame(games)
    early = games.loc[games.season.isin(EARLY)]

    def v5_file(seasons):
        return pd.DataFrame(
            {"season": [s for s in seasons if s in v5_from], "prediction": 1.0}
        )

    return {
        "team_rows": pd.DataFrame(rows),
        "headline": games.loc[games.season.isin(runner.SCORED)].reset_index(drop=True),
        "p3": pd.DataFrame(p3),
        "early": early.reset_index(drop=True),
        "v5_early": v5_file(EARLY),
        "v5_headline": v5_file(runner.SCORED),
    }


def built(frames: dict) -> pd.DataFrame:
    games, _ = runner.build_games(frames["team_rows"], frames["headline"], frames["p3"])
    return games


def write_pins(root, monkeypatch, frames: dict) -> None:
    pins = {}
    for name, frame in frames.items():
        buffer = io.BytesIO()
        frame.to_parquet(buffer, index=False)
        root.mkdir(parents=True, exist_ok=True)
        (root / f"{name}.parquet").write_bytes(buffer.getvalue())
        pins[name] = {"path": f"{name}.parquet", "sha256": sha256(buffer.getvalue())}
    monkeypatch.setattr(runner, "PINS", pins)


# ------------------------------------------------------------------ input guards
def test_build_games_carries_population_and_both_prior_games():
    games = built(make_inputs())

    assert games.population.value_counts().to_dict() == FIXTURE_POPULATIONS
    assert games.prior_games_home.equals(games.week - 1)
    assert games.prior_games_away.equals(games.week - 1)


def _first_scored(rows: pd.DataFrame, role: str) -> int:
    return rows.index[rows.season.eq(2022) & rows.role.eq(role)][0]


def test_missing_away_row_is_refused():
    frames = make_inputs()
    rows = frames["team_rows"]
    frames["team_rows"] = rows.drop(_first_scored(rows, "away"))

    with pytest.raises(ValueError, match="missing its home or away row"):
        built(frames)


def test_duplicated_home_row_is_refused():
    frames = make_inputs()
    rows = frames["team_rows"]
    frames["team_rows"] = pd.concat([rows, rows.loc[[_first_scored(rows, "home")]]])

    with pytest.raises(ValueError, match="Duplicated"):
        built(frames)


@pytest.mark.parametrize("name", ["headline", "p3"])
def test_a_lost_game_key_is_refused(name):
    frames = make_inputs()
    frames[name] = frames[name].iloc[1:]

    with pytest.raises(ValueError, match="differ in keys"):
        built(frames)


@pytest.mark.parametrize("population", ["fbs_fbs", "fbs_fcs"])
def test_each_population_count_is_asserted(monkeypatch, population):
    monkeypatch.setattr(
        runner,
        "POPULATIONS",
        FIXTURE_POPULATIONS | {population: FIXTURE_POPULATIONS[population] + 1},
    )

    with pytest.raises(ValueError, match="Expected"):
        built(make_inputs())


@pytest.mark.parametrize(
    "name, column", [("headline", "v5_home"), ("headline", "p3_margin"), ("p3", "p3")]
)
def test_unequal_values_across_inputs_are_refused(name, column):
    frames = make_inputs()
    frames[name].loc[0, column] += 1e-6

    with pytest.raises(ValueError, match="Parity"):
        built(frames)


@pytest.mark.parametrize("season", [2020, 2026])
@pytest.mark.parametrize("name", ["team_rows", "headline", "p3"])
def test_season_guard_refuses_excluded_seasons(name, season):
    frames = make_inputs()
    frames[name] = pd.concat([frames[name], frames[name].head(1).assign(season=season)])

    with pytest.raises(ValueError, match="refused"):
        built(frames)


@pytest.mark.parametrize("season", [2020, 2026])
def test_season_guard_covers_availability_files(monkeypatch, tmp_path, season):
    frames = make_inputs()
    frames["v5_early"].loc[0, "season"] = season
    write_pins(tmp_path, monkeypatch, frames)

    with pytest.raises(ValueError, match="refused"):
        runner.qualification(tmp_path)


def test_coherence_and_composite_identities():
    pairs = runner.build_pairs(built(make_inputs(control_error=1.5)))

    for name, source in (
        ("p3_r1_composite", "r1"),
        ("p3_control_composite", "control"),
    ):
        home, away = pairs[f"{name}_home"], pairs[f"{name}_away"]
        np.testing.assert_allclose(home - away, pairs.p3_margin, atol=1e-9)
        np.testing.assert_allclose(
            home + away,
            pairs[f"{source}_home"] + pairs[f"{source}_away"],
            atol=1e-9,
        )
    np.testing.assert_allclose(pairs.blend_eq_home, (pairs.r1_home + pairs.v5_home) / 2)
    np.testing.assert_allclose(
        pairs.blend_control_away, (pairs.control_away + pairs.v5_away) / 2
    )
    result = {"retained_parent": "blend_eq", "outcome": "provisional_parent"}
    parent = runner.parent_table(pairs, result)
    np.testing.assert_allclose(parent.H - parent.A, parent.margin, atol=1e-9)
    np.testing.assert_allclose(parent.H + parent.A, parent.total, atol=1e-9)
    assert runner.check_identities(pairs)["p3_r1_composite"]["margin"] <= 1e-9
    with pytest.raises(ValueError, match="identity failed"):
        runner.check_identities(
            pairs.assign(p3_r1_composite_home=pairs.p3_r1_composite_home + 1e-6)
        )


# ------------------------------------------------------------------ rules
V5_ERRORS = (10.0, -2.0)  # team MAE 6, total 8, margin 12


def scored(**errors) -> pd.DataFrame:
    """Games whose arms miss by the given (home, away) errors; scalars or arrays."""
    games = pd.DataFrame(
        [
            {
                "season": season,
                "week": week,
                "home_team": f"H{slot}",
                "away_team": f"A{slot}",
                "population": "fbs_fbs",
                "actual_home": 30.0,
                "actual_away": 20.0,
            }
            for season in runner.SCORED
            for week in range(1, WEEKS + 1)
            for slot in range(3)
        ]
    )
    for arm, (home, away) in {"v5": V5_ERRORS, **errors}.items():
        games[f"{arm}_home"] = games.actual_home + home
        games[f"{arm}_away"] = games.actual_away + away
    return games


def check_gates(games: pd.DataFrame) -> dict:
    return runner.gates(games, "r1", *runner.shared_index(games))


def test_e1_needs_a_lower_bound_above_zero():
    assert not check_gates(scored(r1=V5_ERRORS))["E1"]["passed"]
    assert check_gates(scored(r1=(9.99, -2.0)))["E1"]["passed"]


@pytest.mark.parametrize("excess, passed", [(0.0, True), (1e-6, False)])
def test_e2_boundary_is_a_tenth_of_a_point_in_any_season(excess, passed):
    season = scored().season.eq(2024).to_numpy()
    # Margin and total are each worse by exactly 0.10 (plus the excess) in 2024.
    home = np.where(season, 10.1 + excess, 10.0)

    result = check_gates(scored(r1=(home, -2.0)))["E2"]

    assert result["passed"] is passed
    assert result["worse_by"]["2024"]["margin"] == pytest.approx(0.1, abs=1e-5)


@pytest.mark.parametrize("excess, passed", [(0.0, True), (1e-6, False)])
def test_e3_boundary_is_no_worse_in_weeks_up_to_four(excess, passed):
    week = scored().week.to_numpy()
    home = np.where(week <= 4, 10.0 + excess, 10.05)  # later weeks do not count

    result = check_gates(scored(r1=(home, -2.0)))["E3"]

    assert result["passed"] is passed
    assert result["games"] == 4 * 4 * 3


def choose(games: pd.DataFrame, arms=runner.CANDIDATES) -> dict:
    return runner.select(games, arms, *runner.shared_index(games))


def test_a_candidate_tied_with_the_leader_wins_on_margin():
    swing = np.where(scored().week % 2 == 1, 2.0, 4.2)  # team MAE 3.1 on average
    games = scored(r1=(3.0, -3.0), blend_eq=(swing, swing), p3_r1_composite=V5_ERRORS)

    result = choose(games)

    assert result["leader"] == "r1"
    assert result["tied"] == ["r1", "blend_eq"]
    assert result["winner"] == "blend_eq"


def test_a_clearly_worse_team_score_cannot_win_on_margin():
    games = scored(r1=(3.0, -3.0), blend_eq=(4.0, 4.0), p3_r1_composite=V5_ERRORS)

    result = choose(games)

    assert result["tied"] == ["r1"]
    assert result["winner"] == "r1"


def test_total_breaks_a_margin_tie():
    games = scored(r1=(4.0, -2.0), blend_eq=(3.0, -3.0), p3_r1_composite=V5_ERRORS)

    assert choose(games)["winner"] == "blend_eq"


def test_final_tie_break_is_the_fixed_order():
    same = (3.0, -3.0)
    every = scored(r1=same, blend_eq=same, p3_r1_composite=same)
    without_r1 = scored(r1=V5_ERRORS, blend_eq=same, p3_r1_composite=same)

    assert choose(every)["winner"] == "r1"
    assert choose(without_r1)["winner"] == "blend_eq"


def test_no_eligible_candidate_falls_back_to_v5():
    games = scored(r1=V5_ERRORS, blend_eq=V5_ERRORS, p3_r1_composite=V5_ERRORS)

    result = choose(games)

    assert (result["winner"], result["eligible"]) == ("v5", [])
    blocks, index = runner.shared_index(games)
    assert runner.placebo_check(games, "v5", blocks, index)["passed"] is None


@pytest.mark.parametrize(
    "control, outcome, parent",
    [
        ((3.0, -3.0), "paused_for_diagnosis", "v5"),
        ((5.0, -3.0), "provisional_parent", "r1"),
    ],
)
def test_the_winner_must_beat_its_placebo(control, outcome, parent):
    games = scored(
        r1=(3.0, -3.0),
        blend_eq=V5_ERRORS,
        p3_r1_composite=V5_ERRORS,
        control=control,
        blend_control=V5_ERRORS,
        p3_control_composite=V5_ERRORS,
    )
    blocks, index = runner.shared_index(games)
    selection = runner.select(games, runner.CANDIDATES, blocks, index)
    placebo = runner.select(games, runner.PLACEBOS, blocks, index)
    check = runner.placebo_check(games, selection["winner"], blocks, index)

    result = runner.disposition(selection, placebo, check)

    assert check["counterpart"] == "control"
    assert (result["real_winner"], result["outcome"], result["retained_parent"]) == (
        "r1",
        outcome,
        parent,
    )
    assert (result["statement"] is None) == (outcome == "provisional_parent")
    assert result["placebos_clearing_v5_gates"] == ["control"]
    assert result["amendment_16_blocks_adoption"] is True


# ------------------------------------------------------------------ qualification
def test_qualification_blocks_challengers_and_counts_v5_folds(monkeypatch, tmp_path):
    write_pins(tmp_path, monkeypatch, make_inputs())

    result = runner.qualification(tmp_path)

    assert result["components"]["r1"] == list(runner.SCORED)
    for parent in runner.CANDIDATES:
        assert result["parents"][parent]["status"] == "blocked"
    assert result["parents"]["r1"]["fold_counts"]["2022"] == 0
    assert result["parents"]["v5"]["status"] == "eligible"
    assert result["parents"]["v5"]["earlier_seasons"]["2022"] == list(EARLY)


def test_v5_is_blocked_when_2022_has_too_few_earlier_folds(monkeypatch, tmp_path):
    write_pins(tmp_path, monkeypatch, make_inputs(v5_from=(2019, 2021, *runner.SCORED)))

    result = runner.qualification(tmp_path)["parents"]["v5"]

    assert result["status"] == "blocked"
    assert result["fold_counts"]["2022"] == 2


# ------------------------------------------------------------------ one look
@pytest.fixture
def lab(monkeypatch, tmp_path):
    """A preflighted and declared run over a local lab with synthetic pinned files."""
    for name in list(os.environ):
        if name.startswith("CFB_R2_LAB_"):
            monkeypatch.delenv(name)
    commit = runner.benchmarks._git("rev-parse", "HEAD").decode().strip()
    real_git = runner.benchmarks._git

    def git(*args):
        if args[0] == "show":  # the runner under test may be uncommitted
            return (ledger.REPO_ROOT / args[1].split(":", 1)[1]).read_bytes()
        return real_git(*args)

    monkeypatch.setattr(runner.benchmarks, "_git", git)
    monkeypatch.setattr(runner.benchmarks, "_require_clean", lambda: commit)

    class Lab:
        def open(self, control_error: float):
            self.root = tmp_path / "lab"
            monkeypatch.setenv("CFB_LAB_LOCAL_ROOT", str(self.root))
            monkeypatch.setattr(runner, "CONFIG", self.root / "config.json")
            write_pins(self.root, monkeypatch, make_inputs(control_error))
            self.storage = runner.benchmarks._local_storage()
            self.stage = runner.preflight(self.root)
            assert runner.preflight(self.root) == self.stage  # deterministic rerun
            runner.declare(self.stage["stage_key"])
            return self

        def looks(self):
            return ledger.read_all(self.storage, PROTOCOL_ID)

        def output(self, name: str) -> bytes:
            run_id = f"expected-score-selection-{commit[:12]}"
            return self.storage.output.read(f"{runner.RUNS}/{run_id}/{name}")

    return Lab()


def test_paused_winner_saves_v5_and_report_reproduces_it(lab):
    lab.open(control_error=0.5)  # the placebo equals R1, so R1 cannot beat it
    assert lab.looks() == []  # preflight and declare register nothing
    with pytest.raises(ValueError, match="no registered look"):
        runner.run(lab.root, report=True)
    assert lab.looks() == []

    first = runner.run(lab.root, report=False)

    result = first["disposition"]
    assert result["real_winner"] == "r1"
    assert result["outcome"] == "paused_for_diagnosis"
    assert result["retained_parent"] == "v5"
    assert result["statement"] == runner.PAUSE_STATEMENT
    assert first["placebo"]["passed"] is False
    assert first["qualification"]["parent"] == "v5"
    assert first["qualification"]["status"] == "eligible"
    assert first["qualification"]["real_winner_status"] == "blocked"

    parent = pd.read_parquet(io.BytesIO(lab.output("provisional_parent.parquet")))
    headline = pd.read_parquet(lab.root / "headline.parquet")
    assert len(parent) == len(headline)
    assert set(parent.candidate_id) == {"v5"}
    assert set(parent.outcome) == {"paused_for_diagnosis"}
    pair = parent.merge(headline, on=runner.KEYS, suffixes=("", "_ref"))
    np.testing.assert_array_equal(pair.H, pair.v5_home)
    np.testing.assert_array_equal(pair.A, pair.v5_away)
    sidecar = json.loads(lab.output("provisional_parent.json"))
    assert sidecar["formula"] == runner.FORMULAS["v5"]
    assert sidecar["control_outcome"]["placebo_check"]["passed"] is False

    with pytest.raises(ValueError, match="second scoring look is refused"):
        runner.run(lab.root, report=False)
    again = runner.run(lab.root, report=True)

    assert again == first  # same disposition and output hashes
    assert [(e["family"], e["look_count"]) for e in lab.looks()] == [(runner.FAMILY, 1)]


def test_winner_beating_its_placebo_is_saved_as_the_parent(lab):
    lab.open(control_error=1.5)

    result = runner.run(lab.root, report=False)

    assert result["disposition"]["outcome"] == "provisional_parent"
    assert result["disposition"]["retained_parent"] == "r1"
    assert result["qualification"]["status"] == "blocked"
    parent = pd.read_parquet(io.BytesIO(lab.output("provisional_parent.parquet")))
    assert set(parent.candidate_id) == {"r1"}


def test_interrupted_run_resumes_under_the_same_look(lab, monkeypatch):
    lab.open(control_error=0.5)
    with monkeypatch.context() as patch:

        def fail(pairs, folds):
            raise KeyboardInterrupt

        patch.setattr(runner, "evaluate", fail)
        with pytest.raises(KeyboardInterrupt):
            runner.run(lab.root, report=False)
    assert len(lab.looks()) == 1

    runner.run(lab.root, report=False)

    assert len(lab.looks()) == 1


def test_parity_failure_registers_no_look(lab, monkeypatch):
    lab.open(control_error=0.5)
    real = runner.assemble
    monkeypatch.setattr(
        runner, "assemble", lambda root: (*real(root)[:2], real(root)[2].iloc[1:])
    )

    with pytest.raises(ValueError, match="differ in keys"):
        runner.run(lab.root, report=False)

    assert lab.looks() == []


@pytest.mark.parametrize("change", ["config", "input"])
def test_a_changed_declaration_registers_no_look(lab, change):
    lab.open(control_error=0.5)
    if change == "config":
        config = json.loads(runner.CONFIG.read_text())
        runner.CONFIG.write_text(
            json.dumps({**config, "seeds": {"bootstrap": 1, "replicates": 2000}})
        )
        match = "CONFIG differs"
    else:
        (lab.root / "p3.parquet").write_bytes(b"changed")
        match = "checksum mismatch"

    with pytest.raises(ValueError, match=match):
        runner.run(lab.root, report=False)

    assert lab.looks() == []
