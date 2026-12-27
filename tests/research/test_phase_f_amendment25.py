"""Amendment 25: binding, rules, decisions before reports, and rule boundaries.

Synthetic data only; the protocol documents are the only real files read.
"""

from __future__ import annotations

import dataclasses
import hashlib
import itertools
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy.stats import norm

from cks_picks_cfb.ratings_lab import e2_layer, multiple_comparisons, scoring
from cks_picks_cfb.ratings_lab import predictive_distributions as pl
from scripts.research import phase_f_machinery as machinery
from scripts.research.phase_f_outcomes import load_outcomes

REPO = Path(__file__).resolve().parents[2]
EPS = 1e-6
WEEKS = machinery.POPULATION_WEEKS_2026
PER_WEEK = machinery.POPULATION_GAMES_PER_WEEK_2026
ARMS = ("stack", "blend", "blend_pa_v5")
GOOD, BAD = (1.0, 1.0), (6.0, 6.0)


def crafted(arms: dict):
    """The registered 445-game shape; each arm's (margin, total) MAE is V5's 6.0 shape
    moved by a constant, so every paired gain is exactly the offset."""
    rng = np.random.default_rng(0)
    n = sum(PER_WEEK)
    home, away = rng.integers(14, 42, n), rng.integers(7, 35, n)
    actual = {"margin": home - away, "total": home + away}
    sign = rng.choice([-1.0, 1.0], n)
    jitter = rng.uniform(0, 1, n)
    games = pd.DataFrame(
        {
            "season": 2026,
            "week": np.repeat(WEEKS, PER_WEEK),
            "game_id": 5_000_000 + np.arange(n),
            "population": "fbs_fbs",
            "g": 3.0,
            "v5_sigma": 17.9,
            "sigma_b": 17.0,
            "win_prob_b": 0.6,
            "win_prob_v5": 0.6,
        }
    )
    arms = {"v5": BAD, **{a: BAD for a in ARMS}, **arms}
    for arm, errors in arms.items():
        for target, error in zip(("margin", "total"), errors, strict=True):
            games[f"{arm}_{target}"] = actual[target] + sign * (error + jitter)
    outcomes = pd.DataFrame(
        {
            "season": 2026,
            "game_id": games.game_id,
            "home_points": home,
            "away_points": away,
        }
    )
    declaration = {
        "teams_frame": [
            {
                "game_id": int(g),
                "week": int(w),
                "home_id": i % 130,
                "away_id": 200 + i % 130,
                "home_team": f"H{i % 130}",
                "away_team": f"A{i % 130}",
                "neutral_site": False,
            }
            for i, (g, w) in enumerate(zip(games.game_id, games.week, strict=True))
        ]
    }
    # the count refusal under test is the registration's, not the spec's
    spec = dataclasses.replace(machinery.population_spec(), games_per_week=None)
    return spec, games, outcomes, declaration


def decide(**arms):
    return machinery.decide(*crafted(arms))[0]


def passes(result, arm):
    return {t: result["gates"][f"{arm}_{t}"]["passes"] for t in machinery.POINT_TARGETS}


# ------------------------------------------------------------------ binding and rules
def protocol_copy(tmp_path: Path) -> Path:
    for rel in (machinery.PROTOCOL_MD_PATH, machinery.PROTOCOL_YAML_PATH):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / rel, tmp_path / rel)
    return tmp_path


def rewrite(root: Path, rel: str, old: str, new: str) -> None:
    path = root / rel
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


def test_the_amendment_25_binding_records_both_clause_hashes():
    binding = machinery.equal_information_binding(REPO)
    assert binding["equal_information_clause_sha256"] == (
        "5a5ae9e8e8e080eb10692251de3cbaa5796df9627c4d6e0c6f5312a8b7bfdb63"
    )
    assert binding["comparator_clause_sha256"] == (
        machinery.EXPECTED_COMPARATOR_CLAUSE_SHA256
    )


def test_the_registered_values_match_the_committed_files():
    """Drift in a committed, outcome-free file shows here, before a declaration."""
    registration = machinery.REGISTERED
    assert machinery._protocol_fields(REPO)["protocol_md_sha256"]
    evidence = machinery._evidence_fields(REPO, registration)
    assert evidence["timing_evidence"]["verified_weeks"] == list(registration.weeks)
    source = machinery._outcome_source(REPO, registration)
    assert source["finals_uri"] != source["schedule_uri"]
    audit = (REPO / registration.lineage_audit_path).read_text()
    assert machinery._shared_components(audit)


CLAUSE_HASH = machinery.EQUAL_INFORMATION_CLAUSE_SHA256
GAME_HASH = machinery.REGISTERED_INPUT_SHA256["game_forecasts_sha256"]


@pytest.mark.parametrize(
    "rel, old, new",
    [
        (machinery.PROTOCOL_MD_PATH, "**Question.** Given", "**Question.** Assume"),
        (
            machinery.PROTOCOL_YAML_PATH,
            f"clause_sha256: {CLAUSE_HASH}",
            f"clause_sha256: {'0' * 64}",
        ),
        (
            machinery.PROTOCOL_YAML_PATH,
            f"game_forecasts_sha256: {GAME_HASH}",
            f"game_forecasts_sha256: {'0' * 64}",
        ),
    ],
)
def test_a_changed_clause_or_mirror_refuses(tmp_path, rel, old, new):
    root = protocol_copy(tmp_path)
    rewrite(root, rel, old, new)
    with pytest.raises(machinery.DeclarationError):
        machinery.equal_information_binding(root)


def test_a_consistently_rewritten_clause_still_refuses(tmp_path):
    root = protocol_copy(tmp_path)
    rewrite(root, machinery.PROTOCOL_MD_PATH, "**Question.** Given", "**Question.** If")
    markdown = (root / machinery.PROTOCOL_MD_PATH).read_text()
    changed = machinery.comparator_clause_text(
        markdown,
        machinery.EQUAL_INFORMATION_CLAUSE_START,
        machinery.EQUAL_INFORMATION_CLAUSE_END,
    )
    rewrite(
        root,
        machinery.PROTOCOL_YAML_PATH,
        CLAUSE_HASH,
        hashlib.sha256(changed.encode()).hexdigest(),
    )
    with pytest.raises(machinery.DeclarationError, match="registration"):
        machinery.equal_information_binding(root)


def test_the_decision_rules_quote_the_clause_completely():
    text = machinery.comparator_clause_text(
        (REPO / machinery.PROTOCOL_MD_PATH).read_text(),
        machinery.EQUAL_INFORMATION_CLAUSE_START,
        machinery.EQUAL_INFORMATION_CLAUSE_END,
    )
    rules = machinery.decision_rules(machinery.population_spec())
    quoted = ("input_timing", "point_rules", "probability_rules", "recovery")
    for key in quoted:
        for sentence in rules[key]:
            assert sentence in text, sentence
    # every point rule bullet and every recovery rule of the clause is quoted
    lines = text.split("\n")
    start = lines.index("**Point decision rules (unchanged).**") + 1
    bullets = [ln[2:] for ln in lines[start : lines.index("", start)]]
    assert rules["point_rules"] == bullets
    recovery = [ln.split(". ", 1)[1] for ln in lines if ln[:1].isdigit()][-9:]
    assert rules["recovery"] == recovery
    heading = "**Probability decision rules (unchanged).** "
    paragraph = next(ln for ln in lines if ln.startswith(heading))
    assert " ".join(rules["probability_rules"]) == paragraph.removeprefix(heading)
    assert "9-block" not in rules["sensitivity"]


def test_the_decision_rules_name_the_governing_clause_and_its_population():
    rules = machinery.decision_rules(machinery.population_spec())
    assert rules["governing_clause"]["sha256"] == CLAUSE_HASH
    assert rules["governing_clause"]["amendment"] == 25
    assert "59, 56, 56, 62, 67, 66, 69, 9, 1" in rules["population"]
    assert "401874049" in rules["population"]
    assert "No served release" in rules["comparator"]
    assert {"recovery", "readouts"} <= set(rules)


# ------------------------------------------------------------------ decisions, reports
def raising(*args, **kwargs):
    raise RuntimeError("report failure")


def test_decisions_are_complete_when_every_report_raises(monkeypatch):
    case = crafted({"blend": GOOD})
    full = machinery.evaluate(*case)
    for name in ("spa", "mcs"):
        monkeypatch.setattr(multiple_comparisons, name, raising)
    monkeypatch.setattr(scoring, "dyadic_team_se", raising)
    decisions, sample = machinery.decide(*case)
    assert decisions == {k: v for k, v in full.items() if k != "sensitivity"}
    with pytest.raises(RuntimeError, match="report failure"):
        machinery.report(sample)


# ------------------------------------------------------------------ population
def refused(games, outcomes, declaration, spec):
    with pytest.raises(machinery.PhaseFError, match="scored games"):
        machinery.decide(spec, games, outcomes, declaration)


def test_the_registered_population_is_accepted_and_is_445_games():
    assert decide()["population"]["fbs_vs_fbs_games"] == 445


@pytest.mark.parametrize("case", ["444", "446", "wrong_week", "non_fbs", "excluded"])
def test_any_other_scored_population_is_refused(case):
    spec, games, outcomes, declaration = crafted({})
    teams = declaration["teams_frame"]
    if case == "444":
        games, outcomes = games.iloc[1:], outcomes.iloc[1:]
    elif case == "446":
        extra = games.iloc[[0]].assign(game_id=1)
        games = pd.concat([games, extra], ignore_index=True)
        outcomes = pd.concat([outcomes, outcomes.iloc[[0]].assign(game_id=1)])
        declaration = {"teams_frame": [*teams, {**teams[0], "game_id": 1}]}
    elif case == "wrong_week":
        games = games.copy()
        games.loc[0, "week"] = 8
    elif case == "non_fbs":
        games = games.copy()
        games.loc[0, "population"] = "fbs_fcs"
    else:
        swap = {int(games.game_id.iloc[0]): 401874049}
        games = games.assign(game_id=games.game_id.replace(swap))
        outcomes = outcomes.assign(game_id=outcomes.game_id.replace(swap))
        declaration = {"teams_frame": [{**teams[0], "game_id": 401874049}, *teams[1:]]}
    refused(games, outcomes, declaration, spec)


def test_an_excluded_game_in_the_finals_is_ignored():
    spec, games, outcomes, _ = crafted({})
    finals = pd.concat([outcomes, outcomes.iloc[[0]].assign(game_id=401874049)])
    raw = finals.to_parquet(index=False)
    loaded = load_outcomes(spec, raw, games.game_id)
    assert len(loaded) == 445 and 401874049 not in set(loaded.game_id)


# ------------------------------------------------------------------ gain and bootstrap
def sample_gain_inputs():
    rng = np.random.default_rng(11)
    diff = rng.normal(0.2, 2.0, sum(PER_WEEK))
    return diff, np.repeat(np.array(WEEKS) + 202600, PER_WEEK)


def test_gain_and_block_interval_match_an_independent_recomputation():
    diff, blocks = sample_gain_inputs()
    index = scoring.block_index_matrix(blocks, 2000, 20260928)
    got = machinery._gain(diff, blocks, index)
    groups = [diff[blocks == b].tolist() for b in sorted(set(blocks.tolist()))]
    rng = np.random.default_rng(20260928)
    boots = []
    for _ in range(2000):
        picked = [x for i in rng.integers(0, 9, 9) for x in groups[i]]
        boots.append(math.fsum(picked) / len(picked))
    ordered = sorted(boots)

    def quantile(q):
        at = q * (len(ordered) - 1)
        lo = math.floor(at)
        return ordered[lo] + (at - lo) * (ordered[lo + 1] - ordered[lo])

    gain = math.fsum(diff.tolist()) / len(diff)
    above = sum(b - gain >= gain for b in boots)
    assert got["gain"] == pytest.approx(gain, abs=1e-12)
    assert got["ci95"] == pytest.approx([quantile(0.025), quantile(0.975)], abs=1e-12)
    assert got["p"] == pytest.approx(min(1.0, 2 * (1 + above) / 2001), abs=1e-12)


def test_the_bootstrap_gives_the_same_bytes_in_two_processes():
    code = (
        "import numpy as np\n"
        "from cks_picks_cfb.ratings_lab import scoring\n"
        "d = np.random.default_rng(11).normal(0.2, 2.0, 445)\n"
        "b = np.arange(445) % 9\n"
        "i = scoring.block_index_matrix(b, 2000, 20260928)\n"
        "print(scoring.block_bootstrap(d, b, i)['replicates'].tobytes().hex())\n"
    )
    env = {
        **os.environ,
        "PYTHON_DOTENV_DISABLED": "1",
        "PYTHONPATH": os.pathsep.join((str(REPO / "src"), str(REPO))),
    }
    first, second = (
        subprocess.run(
            [sys.executable, "-c", code], env=env, capture_output=True, check=True
        ).stdout
        for _ in range(2)
    )
    assert first == second and len(first) > 2000


# ------------------------------------------------------------------ Holm and pass rule
def holm(p: dict, lower: float = 1.0):
    return machinery._holm_pass(
        {k: {"p": v, "ci95": [lower, 2.0]} for k, v in p.items()}, 0.05
    )


def test_holm_steps_down_over_the_family_of_four():
    out = holm({"a": 0.01, "b": 0.04, "c": 0.0125, "d": 0.5})
    assert {k: v["p_holm"] for k, v in out.items()} == pytest.approx(
        {"a": 0.04, "c": 0.04, "b": 0.08, "d": 0.5}
    )
    assert [k for k, v in out.items() if v["passes"]] == ["a", "c"]


def test_the_control_never_enters_the_candidate_family():
    weak, strong = decide(blend=GOOD), decide(blend=GOOD, blend_pa_v5=(0.5, 0.5))
    for key in ("stack_margin", "stack_total", "blend_margin", "blend_total"):
        assert weak["hypotheses"][key] == strong["hypotheses"][key]


@pytest.mark.parametrize(
    "p, lower, expected",
    [
        (0.05, EPS, True),
        (0.05 + EPS, EPS, False),
        (0.01, 0.0, False),
        (0.01, EPS, True),
    ],
)
def test_a_pass_needs_p_at_most_alpha_and_a_positive_lower_bound(p, lower, expected):
    assert holm({"a": p}, lower)["a"]["passes"] is expected


@pytest.mark.parametrize("arm", ARMS)
@pytest.mark.parametrize("target", [0, 1])
def test_a_target_worse_by_more_than_a_tenth_fails_both_targets(arm, target):
    for worse, ok in ((0.099999, True), (0.100001, False)):
        errors = [1.0, 1.0]
        errors[target] = 6.0 + worse
        result = decide(**{arm: tuple(errors)})
        other = machinery.POINT_TARGETS[1 - target]
        assert passes(result, arm)[other] is ok
        assert passes(result, arm)[machinery.POINT_TARGETS[target]] is False


def test_the_stack_must_beat_the_blend_on_team_score():
    # equal margin error, better total: better team score, so the stack is confirmed
    better = decide(stack=(1.0, 1.0), blend=(1.0, 5.0))
    assert better["stack_over_blend_team_score"]["ci95"][0] > 0
    assert better["scientific_confirmation"]["label"] == "confirmed_stack"
    # identical forecasts: the lower bound is exactly 0, which is not above 0
    tied = decide(stack=GOOD, blend=GOOD)
    assert tied["stack_over_blend_team_score"]["ci95"][0] == 0.0
    assert tied["scientific_confirmation"]["label"] == "confirmed_blend"


TARGET_PASSES = [
    dict(zip(("margin", "total"), v, strict=True))
    for v in itertools.product((True, False), repeat=2)
]


@pytest.mark.parametrize("beats", [True, False])
def test_the_label_precedence_over_all_pass_combinations(beats):
    for stack, blend in itertools.product(TARGET_PASSES, repeat=2):
        if all(stack.values()) and beats:
            expected = "confirmed_stack"
        elif all(blend.values()):
            expected = "confirmed_blend"
        elif all(stack.values()):
            expected = "v5_retained_stack_descriptive"
        elif any([*stack.values(), *blend.values()]):
            expected = "partial_confirmation"
        else:
            expected = "unsuccessful"
        got = machinery.classify({"stack": stack, "blend": blend}, beats)
        assert got["label"] == expected


# ------------------------------------------------------------------ probability
def probability(
    monkeypatch,
    *,
    log_loss=(1.0, 0.001),
    crps=(1.0, 0.001),
    slope=1.0,
    coverage=0.9,
    label="confirmed_blend",
):
    """`_probability` with its gains, slope and coverage dictated as (gain, p)."""
    gains = iter(
        {"gain": g, "p": p, "ci95": [EPS, 2.0], "se": 0.1} for g, p in (log_loss, crps)
    )
    monkeypatch.setattr(machinery, "_gain", lambda *a: next(gains))
    monkeypatch.setattr(
        pl,
        "score_rows",
        lambda *a: {"recalibration_slope": slope, "coverage": coverage},
    )
    spec, games, outcomes, _ = crafted({})
    frame = games.merge(outcomes, on=["season", "game_id"])
    margin = (frame.home_points - frame.away_points).to_numpy(float)
    err = {
        (m, t): np.zeros(len(frame))
        for m in ("v5", "blend")
        for t in machinery.POINT_TARGETS
    }
    return machinery._probability(spec, frame, margin, None, None, label, err)


def test_b_needs_both_hypotheses_of_a_two_member_family(monkeypatch):
    both = probability(monkeypatch)
    assert set(both["family"]) == {"log_loss", "crps"} and both["b_passes"]
    assert both["family"]["log_loss"]["p_holm"] == pytest.approx(0.002)
    one = probability(monkeypatch, crps=(1.0, 0.06))
    assert one["family"]["log_loss"]["passes"] and not one["b_passes"]


@pytest.mark.parametrize("name, floor", [("log_loss", 0.0025), ("crps", 0.025)])
def test_b_gain_floors(monkeypatch, name, floor):
    at = probability(monkeypatch, **{name: (floor, 0.001)})
    below = probability(monkeypatch, **{name: (floor - EPS, 0.001)})
    assert at["b_passes"] and not below["b_passes"]


@pytest.mark.parametrize(
    "name, value, ok",
    [
        ("slope", 0.85, True),
        ("slope", 0.85 - EPS, False),
        ("slope", 1.15, True),
        ("slope", 1.15 + EPS, False),
        ("coverage", 0.87, True),
        ("coverage", 0.87 - EPS, False),
        ("coverage", 0.93, True),
        ("coverage", 0.93 + EPS, False),
    ],
)
def test_b_calibration_band_edges(monkeypatch, name, value, ok):
    assert probability(monkeypatch, **{name: value})["b_passes"] is ok


@pytest.mark.parametrize(
    "label",
    [
        "confirmed_stack",
        "confirmed_blend",
        "v5_retained_stack_descriptive",
        "partial_confirmation",
        "unsuccessful",
    ],
)
def test_b_is_informational_only_for_a_confirmed_stack(monkeypatch, label):
    got = probability(monkeypatch, label=label)
    assert got["informational_only"] is (label == "confirmed_stack")


def test_the_recalibration_slope_matches_an_independent_newton_solver():
    rng = np.random.default_rng(5)
    p = rng.uniform(0.02, 0.98, 445)
    logit = np.log(p / (1 - p))
    y = (rng.uniform(size=445) < 1 / (1 + np.exp(-(0.2 + 0.8 * logit)))).astype(float)
    w = [0.0, 1.0]
    for _ in range(50):
        fitted = [1 / (1 + math.exp(-(w[0] + w[1] * x))) for x in logit]
        weight = [q * (1 - q) for q in fitted]
        g0 = math.fsum(t - q for t, q in zip(y, fitted, strict=True))
        g1 = math.fsum((t - q) * x for t, q, x in zip(y, fitted, logit, strict=True))
        h00 = math.fsum(weight)
        h01 = math.fsum(v * x for v, x in zip(weight, logit, strict=True))
        h11 = math.fsum(v * x * x for v, x in zip(weight, logit, strict=True))
        det = h00 * h11 - h01 * h01
        w = [w[0] + (h11 * g0 - h01 * g1) / det, w[1] + (h00 * g1 - h01 * g0) / det]
    assert scoring.recalibration(p, y) == pytest.approx(tuple(w), abs=1e-4)


@pytest.mark.parametrize(
    "first, second, ok",
    [
        (1e-9, 1e-9, True),  # overall exactly at the tolerance
        (EPS, EPS, False),
        (0.10 + 1e-9, -1.0, True),  # one season exactly at the season limit
        (0.10 + EPS, -1.0, False),
    ],
)
def test_blend_mean_non_regression_edges(first, second, ok):
    frame = pd.DataFrame({"season": [2025, 2026]})
    err = {("v5", t): np.zeros(2) for t in machinery.POINT_TARGETS}
    err |= {("blend", t): np.array([first, second]) for t in machinery.POINT_TARGETS}
    got = machinery._mae_non_regression(frame, err)
    assert [v["ok"] for v in got.values()] == [ok, ok]


# ------------------------------------------------------------------ adoption
@pytest.mark.parametrize("cleared", ["margin", "total"])
def test_a_control_clearing_either_target_blocks_the_blend(cleared):
    for label in ("confirmed_blend", "confirmed_stack", "unsuccessful"):
        got = machinery.adoption_eligibility(
            label, {t: t == cleared for t in machinery.POINT_TARGETS}
        )
        assert not got["blend"]["eligible"] and got["amendment_16_blocks_adoption"]
    assert machinery.OPERATIONAL_STATUS["displaced"] is False


# ------------------------------------------------------------------ numeric check
def test_the_layer_adjustment_matches_a_non_blas_computation():
    """Accelerate raises spurious matmul flags at this size; the values must be right."""
    rng = np.random.default_rng(7)
    train = rng.normal(size=(2000, len(e2_layer.INPUTS)))
    fit = e2_layer.fit_fold(train, train @ np.arange(1.0, 6.0) + rng.normal(size=2000))
    rows = rng.normal(size=(890, len(e2_layer.INPUTS)))
    rows[::7, 2] = np.nan
    expected = [
        math.fsum(
            0.0 if math.isnan(x) else (x - m) / s * b
            for x, m, s, b in zip(
                row, fit.params.means, fit.params.sds, fit.ridge.beta, strict=True
            )
        )
        for row in rows.tolist()
    ]
    got = e2_layer.layer_adjustment(fit, rows)
    np.testing.assert_allclose(got, expected, rtol=0, atol=1e-12)


# ------------------------------------------------------------------ independent check
SEED, REPLICATES = 20260928, 2000


def independent(diff, weeks):
    """Gain, 95% interval and p-value from the clause alone."""
    rng = np.random.default_rng(SEED)
    groups = [diff[weeks == w] for w in np.unique(weeks)]
    boots = np.array(
        [
            np.concatenate(
                [groups[i] for i in rng.integers(0, len(groups), len(groups))]
            ).mean()
            for _ in range(REPLICATES)
        ]
    )
    gain = diff.mean()
    above = np.count_nonzero(boots - gain >= gain)
    p = 1.0 if gain <= 0 else min(1.0, 2 * (1 + above) / (REPLICATES + 1))
    return gain, np.quantile(boots, [0.025, 0.975]), p


def holm_by_hand(p: dict) -> dict:
    out, running = {}, 0.0
    for rank, key in enumerate(sorted(p, key=lambda k: (p[k], k))):
        running = max(running, min(1.0, (len(p) - rank) * p[key]))
        out[key] = running
    return out


#: error spreads of (v5, stack, blend, control). The two orders tell the four-member
#: families apart from each other family: a control behind the stack, and ahead of it.
@pytest.mark.parametrize("spreads", [(12, 9, 11.6, 11), (12, 11, 11.6, 9)])
def test_the_holm_families_and_bootstrap_match_the_registration(spreads):
    spec = machinery.population_spec().to_dict()
    assert (spec["replicates"], spec["seed"], spec["alpha"]) == (2000, 20260928, 0.05)
    _, games, outcomes, declaration = crafted({})
    rng = np.random.default_rng(1)
    margin = outcomes.home_points - outcomes.away_points
    total = outcomes.home_points + outcomes.away_points
    for arm, spread in zip(("v5", *ARMS), spreads, strict=True):
        games[f"{arm}_margin"] = margin + rng.normal(0, spread, len(games))
        games[f"{arm}_total"] = total + rng.normal(0, spread, len(games))
    result = machinery.decide(
        machinery.population_spec(), games, outcomes, declaration
    )[0]
    weeks = games.week.to_numpy()
    raw = {}
    for arm in ARMS:
        for target, actual in (("margin", margin), ("total", total)):
            diff = np.abs(games[f"v5_{target}"] - actual) - np.abs(
                games[f"{arm}_{target}"] - actual
            )
            raw[f"{arm}_{target}"] = independent(diff.to_numpy(), weeks)
    for key, (gain, ci, p) in raw.items():
        got = result["hypotheses"][key]
        assert got["gain"] == pytest.approx(gain, abs=1e-12)
        assert got["ci95"] == pytest.approx(list(ci), abs=1e-12)
        assert got["p"] == pytest.approx(p, abs=1e-12)
    candidate = [k for k in raw if not k.startswith("blend_pa")]
    control = [k for k in raw if k.startswith(("stack", "blend_pa"))]
    assert len(candidate) == len(control) == 4
    for keys, reported in ((candidate, candidate), (control, control[2:])):
        expected = pl.holm_adjust({k: raw[k][2] for k in keys})
        assert expected == pytest.approx(holm_by_hand({k: raw[k][2] for k in keys}))
        for key in reported:
            assert result["hypotheses"][key]["p_holm"] == pytest.approx(expected[key])


def b_case():
    """Noisy games on which B passes: a calibrated blend Gaussian with sigma 14 against
    a V5 forecast that adds noise to the same mean and keeps sigma 17.9."""
    spec, games, outcomes, declaration = crafted({})
    rng = np.random.default_rng(2)
    n = len(games)
    mu = rng.normal(0, 14, n)
    margin = np.rint(mu + rng.normal(0, 14, n))
    margin[margin == 0] = 1
    total = np.abs(margin) + 2 * rng.integers(10, 25, n)
    outcomes = outcomes.assign(
        home_points=(total + margin) / 2, away_points=(total - margin) / 2
    )
    games = games.assign(
        blend_margin=mu,
        v5_margin=mu + rng.normal(0, 8, n),
        sigma_b=14.0,
        blend_total=total + 1.0,
        v5_total=total + 1.0,
    )
    games["win_prob_b"] = norm.cdf(games.blend_margin / games.sigma_b)
    games["win_prob_v5"] = norm.cdf(games.v5_margin / games.v5_sigma)
    return spec, games, outcomes, declaration


def test_b_matches_an_independent_calculation_end_to_end():
    spec, games, outcomes, declaration = b_case()
    got = machinery.decide(spec, games, outcomes, declaration)[0]["probability"]
    margin = (outcomes.home_points - outcomes.away_points).to_numpy()
    won = (margin > 0).astype(float)
    p_b = np.clip(games.win_prob_b.to_numpy(), 0.001, 0.999)
    p_v5 = np.clip(games.win_prob_v5.to_numpy(), 0.001, 0.999)

    def log_loss(p):
        return -(won * np.log(p) + (1 - won) * np.log(1 - p))

    def crps(mean, sigma):
        z = (margin - mean.to_numpy()) / sigma.to_numpy()
        return sigma.to_numpy() * (
            z * (2 * norm.cdf(z) - 1) + 2 * norm.pdf(z) - 1 / math.sqrt(math.pi)
        )

    diffs = {
        "log_loss": log_loss(p_v5) - log_loss(p_b),
        "crps": crps(games.v5_margin, games.v5_sigma)
        - crps(games.blend_margin, games.sigma_b),
    }
    family = {k: independent(d, games.week.to_numpy()) for k, d in diffs.items()}
    adjusted = holm_by_hand({k: v[2] for k, v in family.items()})
    for key, (gain, ci, p) in family.items():
        value = got["family"][key]
        assert value["gain"] == pytest.approx(gain, abs=1e-12) and gain > 0
        assert value["ci95"] == pytest.approx(list(ci), abs=1e-12)
        assert value["p"] == pytest.approx(p, abs=1e-12)
        assert value["p_holm"] == pytest.approx(adjusted[key], abs=1e-12)
    # Newton's method for the logistic recalibration of the win probability
    design = np.column_stack([np.ones_like(p_b), np.log(p_b / (1 - p_b))])
    w = np.array([0.0, 1.0])
    for _ in range(50):
        fitted = 1 / (1 + np.exp(-(design @ w)))
        hessian = design.T @ (design * (fitted * (1 - fitted))[:, None])
        w = w + np.linalg.solve(hessian, design.T @ (won - fitted))
    calibration = got["calibration"]
    assert calibration["recalibration_intercept"] == pytest.approx(w[0], abs=1e-4)
    assert calibration["recalibration_slope"] == pytest.approx(w[1], abs=1e-4)
    half = norm.ppf(0.95) * games.sigma_b.to_numpy()
    coverage = np.mean(np.abs(margin - games.blend_margin.to_numpy()) <= half)
    assert calibration["coverage"] == pytest.approx(coverage, abs=1e-12)
    assert got["slope_ok"] and got["coverage_ok"] and got["b_passes"]


def test_b_fails_when_only_the_blend_mean_is_worse_than_v5():
    spec, games, outcomes, declaration = b_case()
    games = games.assign(blend_total=games.blend_total + 5)
    got = machinery.decide(spec, games, outcomes, declaration)[0]["probability"]
    assert all(v["passes"] for v in got["family"].values())
    assert got["slope_ok"] and got["coverage_ok"]
    assert not got["mae_non_regression"]["total"]["ok"] and not got["b_passes"]


@pytest.mark.parametrize(
    "change, message",
    [
        ("fractional_week", "whole number"),
        ("season", "season"),
    ],
)
def test_a_fractional_week_or_wrong_season_is_refused(change, message):
    _, games, _, _ = crafted({})
    if change == "season":
        games = games.assign(season=2025)
    else:  # extra rows under week 7.5, which int() would fold into week 7
        extra = games[games.week == 7].assign(week=7.5, game_id=lambda g: g.game_id + 1)
        games = pd.concat([games, extra], ignore_index=True)
    with pytest.raises(machinery.PhaseFError, match=message):
        machinery.require_registered_population(games, machinery.REGISTERED)
