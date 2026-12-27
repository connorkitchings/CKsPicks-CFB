"""Phase F forecast, evaluation and declaration machinery (amendments 19 and 25).

Pure, outcome-blind forecast construction from the frozen fits, pure decision functions,
and the declaration that binds everything a scoring run may use. Nothing here reads a
2026 outcome.

    forecast(spec, frozen, team_rows) -> (team forecasts, game forecasts)   outcome-blind
    decide(spec, games, outcomes, ...) -> (decisions, sample)                pure
    report(sample) -> the reports that decide nothing                        pure
    build_declaration(sources, reader, authorization=...) -> declaration     reads nine pins
    check_declaration(declaration, sources) -> (team, games)                 reads no pin
    verify_declaration(path, sources) -> (declaration, team, games)          before scoring

`build_declaration` needs the exact text "Authorized: read Phase F schedule pins." and
reads only the nine weekly schedule pins, through the reader it is given. Every other
bound item is checked before the first pin is read. `check_declaration` has no reader:
it re-derives every field from committed files and the lab, and checks the recorded team
frame against its hash and the inputs files. `verify_declaration` also requires a clean
tree, a declaration file identical to HEAD and no loaded module outside the closure.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from cks_picks_cfb.ratings_lab import e2_layer, ledger, multiple_comparisons, scoring
from cks_picks_cfb.ratings_lab import predictive_distributions as pl
from cks_picks_cfb.ratings_lab.artifacts import ResearchStorage, sha256
from scripts.research import e2_feasibility as e2
from scripts.research import phase_f_binding as binding
from scripts.research import phase_f_controls as controls
from scripts.research import phase_f_fits as fits
from scripts.research import phase_f_outcomes as outcome_loader
from scripts.research import phase_f_teams_frame as teams_frame
from scripts.research.expected_score_selection import SEASON_LIMIT
from scripts.research.phase_e_distributions import TOL as MAE_TOL

AUTHORIZATION_TEXT = "Authorized: score Phase F."
DECLARE_AUTHORIZATION_TEXT = "Authorized: read Phase F schedule pins."
DECLARATION_SCHEMA = 2
FAMILY = "v6_phase_f_confirmation"
ARM = "phase_f_stack_blend_b"
EXPECTED_LOOK = 14
PHASE_F_ROOT = "ratings-lab/v1/phase-f"
POINT_TARGETS = ("margin", "total")
CANDIDATES = ("stack", "blend")
#: Amendment 23: the only registered control, `blend_pa_v5` (0.5 * p_a + 0.5 * V5),
#: controls the blend. The stack and B have no eligible control: their results are
#: reported descriptively and are not adoptable.
CONTROL = "blend_pa_v5"
CONTROLLED_CANDIDATE = "blend"
NO_CONTROL_LABEL = "reported_not_adoptable"
#: Amendment 23 corrected population (Weeks 7 to 15, FBS-vs-FBS): 445 games.
POPULATION_WEEKS_2026 = (7, 8, 9, 10, 11, 12, 13, 14, 15)
POPULATION_GAMES_PER_WEEK_2026 = (59, 56, 56, 62, 67, 66, 69, 9, 1)
#: Amendment 25: absent from the Week 14 pre-cutoff schedule, so never scored.
EXCLUDED_GAME_IDS_2026 = (401874049,)
TEAM_COLUMNS = (
    "season",
    "week",
    "game_id",
    "is_home",
    "population",
    "v5",
    "f3a",
    "p_a",
    "g",
    "v5_sigma",
    *e2_layer.INPUTS,
)
#: The loader's columns (`phase_f_outcomes.OUTCOME_COLUMNS`); `week` comes from the games.
OUTCOME_COLUMNS = ("season", "game_id", "home_points", "away_points")
TEAM_ID_COLUMNS = ("game_id", "home_team", "away_team")
FORECAST_FILES = ("team_forecasts.parquet", "game_forecasts.parquet")
PROTOCOL_YAML_PATH = "conf/research/offseason_2027/protocol.yaml"
PROTOCOL_MD_PATH = "docs/plans/2026-11-12/02-offseason-research-protocol.md"
CLAUSE_START = "<!-- amendment-24-clause:start -->"
CLAUSE_END = "<!-- amendment-24-clause:end -->"
#: Registered protocol hashes; the declaration refuses any other bytes.
EXPECTED_PROTOCOL_YAML_SHA256 = (
    "d4880b2a69afdc406878af409b129eeae415f4e5b6a5b84f9116f6af6e47f7a0"
)
EXPECTED_PROTOCOL_MD_SHA256 = (
    "8d2f0397f35e9db06fbd9d0aa6e38759013ef637622526a8ce4f4e7fd0b3a3bb"
)
EXPECTED_COMPARATOR_CLAUSE_SHA256 = (
    "ef9e54c451b947629a21465e2e0ae88e7bd77118eb060507cf9393befa271692"
)
EXPECTED_INPUTS_MANIFEST_SHA256 = (
    "edda1b11ec658686e6850511fb85fcb28e58023a77f253f85c1ad8117a3965af"
)
EXPECTED_FORECAST_MANIFEST_SHA256 = (
    "090f2df2d2f731178d67b8e434a42654da07b8b6bd666a6fa2687e4bb299f684"
)
EQUAL_INFORMATION_CLAUSE_START = "<!-- amendment-25-clause:start -->"
EQUAL_INFORMATION_CLAUSE_END = "<!-- amendment-25-clause:end -->"
EQUAL_INFORMATION_CLAUSE_SHA256 = (
    "5a5ae9e8e8e080eb10692251de3cbaa5796df9627c4d6e0c6f5312a8b7bfdb63"
)
#: The frozen files the amendment 25 clause names; the forecast three are also mirrored
#: in protocol.yaml.
REGISTERED_INPUT_SHA256 = {
    "game_forecasts_sha256": "5f9fc3f627aff60b537e50497a80eaee185164436c00469c90a322a6708a2f72",
    "team_forecasts_sha256": "a14b4e58770491dfc50789d029ead751d7b7432c8fa4f2462eb4f225a20bcb02",
    "forecast_manifest_sha256": EXPECTED_FORECAST_MANIFEST_SHA256,
    "inputs_manifest_sha256": EXPECTED_INPUTS_MANIFEST_SHA256,
    "frozen_fits_manifest_sha256": "68867e9c379cd601be29e371979864bf79b7b646bb0b19ccd50e796c1e6a216e",
    "control_fits_manifest_sha256": "c52287d163024494ebb444461cd89c5e895d761195b431d242ad12782a883d2b",
}
MIRRORED_INPUT_KEYS = (
    "game_forecasts_sha256",
    "team_forecasts_sha256",
    "forecast_manifest_sha256",
)
#: The registered statistical values; deriving a declaration refuses any other.
REGISTERED_SPEC_VALUES = {
    "replicates": 2000,
    "seed": 20260928,
    "alpha": 0.05,
    "worse_tolerance": 0.10,
}
REGISTERED_THRESHOLDS = {
    "gain_floor_log_loss": 0.0025,
    "gain_floor_crps": 0.025,
    "mae_tolerance": 1e-9,
    "season_limit": 0.10,
    "recalibration_slope": [0.85, 1.15],
    "coverage": [0.87, 0.93],
}
#: Confirmation never displaces Operational V5 (amendments 19 and 23).
OPERATIONAL_STATUS = {
    "model": "operational_v5",
    "displaced": False,
    "note": "V5 remains operational pending a separate promotion contract and "
    "owner approval",
}
#: Amendment 20 descriptive tables, produced after the registered look.
READOUT_DEFINITIONS = (
    {"table": "v5_verified_as_served", "games": 189, "interval": "95% block"},
    {
        "table": "without_listed_games",
        "games": 441,
        "excluded_game_ids": [401871053, 401871054, 401871067, 401871068],
        "interval": "95% block",
    },
    {"table": "without_neutral_site", "games": 436, "interval": "95% block"},
    {"table": "neutral_site_only", "games": 9, "interval": None},
    {
        "table": "each_week",
        "games_per_week": list(POPULATION_GAMES_PER_WEEK_2026),
        "interval": None,
    },
)


class PhaseFError(RuntimeError):
    """A Phase F machinery refusal."""


class RepeatEvaluationError(PhaseFError):
    """This run already started or completed its one scoring."""


class AuthorizationError(PermissionError):
    """The exact authorization text was not supplied."""


class DeclarationError(PhaseFError):
    """The declaration does not match the spec, the frozen fits or the forecasts."""


@dataclass(frozen=True)
class PhaseFSpec:
    """The claim definition, supplied as input and recorded in the declaration.

    `verified_weeks` is the amendment 22 population (weeks that passed verification).
    `early_week_max`: pooled weeks 0..N must not be worse than V5 on margin and total;
    None means the amendment 22 form with no early-week condition. `games_per_week`
    (amendment 23: 445 games), when given, pairs with `verified_weeks` in ascending
    week order and every forecast week must hold exactly that many games. Both weeks
    and gates are required arguments: nothing about the claim is hard-coded here.
    """

    verified_weeks: tuple[int, ...]
    early_week_max: int | None
    games_per_week: tuple[int, ...] | None = None
    season: int = 2026
    worse_tolerance: float = 0.10
    alpha: float = 0.05
    replicates: int = 2000
    seed: int = scoring.DEFAULT_SEED

    def __post_init__(self) -> None:
        if not self.verified_weeks or len(set(self.verified_weeks)) != len(
            self.verified_weeks
        ):
            raise PhaseFError("verified_weeks must be a non-empty set of weeks")
        if self.early_week_max is not None and not any(
            w <= self.early_week_max for w in self.verified_weeks
        ):
            raise PhaseFError("an early-week gate needs a verified week inside it")
        if self.games_per_week is not None and len(self.games_per_week) != len(
            self.verified_weeks
        ):
            raise PhaseFError("games_per_week must pair with verified_weeks")

    def to_dict(self) -> dict:
        d = asdict(self)
        d["verified_weeks"] = sorted(int(w) for w in self.verified_weeks)
        if self.games_per_week is not None:
            d["games_per_week"] = [int(n) for n in self.games_per_week]
        return d


def population_spec(**overrides) -> PhaseFSpec:
    """The amendment 23 claim: Weeks 7 to 15, 445 FBS-vs-FBS games, no early-week gate."""
    return PhaseFSpec(
        verified_weeks=POPULATION_WEEKS_2026,
        early_week_max=None,
        games_per_week=POPULATION_GAMES_PER_WEEK_2026,
        **overrides,
    )


@dataclass(frozen=True)
class Registration:
    """Every registered value. `REGISTERED` is the only real one; only tests inject
    another. The first three fields are the scored population."""

    weeks: tuple[int, ...]
    games_per_week: tuple[int, ...]
    excluded_game_ids: tuple[int, ...] = ()
    #: The claim the forecasts were built under.
    spec: PhaseFSpec = field(default_factory=population_spec)
    input_sha256: Mapping[str, str] = field(
        default_factory=lambda: dict(REGISTERED_INPUT_SHA256)
    )
    #: (repository path, SHA-256)
    timing_evidence: tuple[str, str] = (
        "docs/plans/2026-12-20/evidence/holdout-week-evidence-2026-12-20.json",
        "2d0ec58aa60983096b3f24f91416d94d9c3680dbae855addf202bafab2563c7f",
    )
    served_equality_evidence: tuple[tuple[str, str], ...] = (
        (
            "docs/plans/2026-12-21/evidence/served-parity-gate-v2-2026-12-21.json",
            "0d753a823f19defac9fe61ba8f235c888c9e0287f61cf0a8f28b8ef99dfc34c0",
        ),
        (
            "docs/plans/2026-12-21/evidence/week14-parity-audit-2026-12-21.json",
            "bd4aa1b90ca031eed7e4b0694101e0b2e80d7646a05e629356a4cc766c6db5d2",
        ),
    )
    lineage_audit_path: str = "docs/plans/2026-12-26/v6-feasibility-audit.md"
    training_seasons: tuple[int, ...] = fits.STACK_TRAIN_SEASONS
    final_close_manifest: str = "w16_v1"
    prior_looks: int = EXPECTED_LOOK - 1
    command_module: str = "scripts.research.phase_f_cli"
    #: The checkout repository code must load from; None means the declaration's own.
    code_root: Path | None = None


REGISTERED = Registration(
    POPULATION_WEEKS_2026, POPULATION_GAMES_PER_WEEK_2026, EXCLUDED_GAME_IDS_2026
)


def require_registered_population(
    games: pd.DataFrame, registration: Registration
) -> None:
    """Refuse unless the scored (FBS-vs-FBS) rows are exactly the registered counts."""
    scored = games.loc[games.population.eq("fbs_fbs")]
    excluded = sorted(set(scored.game_id) & set(registration.excluded_game_ids))
    if excluded:
        raise PhaseFError(f"excluded games {excluded} are among the scored games")
    if (scored.season != registration.spec.season).any():
        raise PhaseFError(
            f"scored games are not all from season {registration.spec.season}"
        )
    if (scored.week % 1 != 0).any():
        raise PhaseFError("scored games hold a week that is not a whole number")
    observed = {int(w): int(n) for w, n in scored.week.value_counts().items()}
    expected = dict(zip(registration.weeks, registration.games_per_week, strict=True))
    if observed != expected or len(scored) != sum(registration.games_per_week):
        raise PhaseFError(
            f"{len(scored)} scored games by week {dict(sorted(observed.items()))} "
            f"differ from the registered population {expected}"
        )


# ------------------------------------------------------------------ forecasts
def _validate_team_rows(spec: PhaseFSpec, rows: pd.DataFrame) -> pd.DataFrame:
    missing = set(TEAM_COLUMNS) - set(rows.columns)
    if missing:
        raise PhaseFError(f"team rows lack columns {sorted(missing)}")
    if (rows.season != spec.season).any():
        raise PhaseFError(f"team rows must all be season {spec.season}")
    if not set(rows.week) <= set(spec.verified_weeks):
        raise PhaseFError("team rows include a week outside the verified set")
    if set(rows.week) != set(spec.verified_weeks):
        raise PhaseFError("a verified week has no team rows")
    if any(c in rows.columns for c in ("home_points", "away_points", "points")):
        raise PhaseFError("forecast inputs must not carry outcome columns")
    counts = rows.groupby(["season", "game_id"]).is_home.agg(["size", "sum"])
    if not ((counts["size"] == 2) & (counts["sum"] == 1)).all():
        raise PhaseFError("every game needs exactly one home and one away row")
    if spec.games_per_week is not None:
        per_week = rows.groupby("week").game_id.nunique()
        expected = dict(
            zip(sorted(spec.verified_weeks), spec.games_per_week, strict=True)
        )
        if {int(w): int(n) for w, n in per_week.items()} != expected:
            raise PhaseFError(
                f"games per week {per_week.to_dict()} differ from the declared {expected}"
            )
    if not np.isfinite(
        rows[["v5", "f3a", "p_a", "g", "v5_sigma"]].to_numpy(float)
    ).all():
        raise PhaseFError("team rows hold a non-finite forecast input")
    return rows.sort_values(["week", "game_id", "is_home"], ignore_index=True)


def forecast(
    spec: PhaseFSpec, frozen: Mapping, team_rows: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Blend, stack and B per game from pregame inputs and the frozen fits only."""
    rows = _validate_team_rows(spec, team_rows)
    stack_fit = fits.fit_from_record(frozen["stack"]["fit"])
    scale = fits.scale_model_from_record(frozen["b_scale"])
    blend = fits.apply_blend(rows.f3a, rows.v5)
    control = controls.blend_pa_v5(rows.p_a.to_numpy(float), rows.v5.to_numpy(float))
    inputs = rows[list(e2_layer.INPUTS)].to_numpy(float)
    stack = e2_layer.predict(stack_fit, blend, inputs)
    team = rows[["season", "week", "game_id", "is_home", "population"]].assign(
        v5=rows.v5.to_numpy(float), blend=blend, stack=stack, blend_pa_v5=control
    )
    home = rows.loc[rows.is_home].reset_index(drop=True)
    away = rows.loc[~rows.is_home].reset_index(drop=True)
    if not (home.game_id.to_numpy() == away.game_id.to_numpy()).all():
        raise PhaseFError("home and away rows do not align by game")
    t_home = team.loc[team.is_home].reset_index(drop=True)
    t_away = team.loc[~team.is_home].reset_index(drop=True)
    games = home[["season", "week", "game_id", "population", "g", "v5_sigma"]].copy()
    for name in ("v5", "blend", "stack", CONTROL):
        games[f"{name}_margin"] = t_home[name] - t_away[name]
        games[f"{name}_total"] = t_home[name] + t_away[name]
    games["sigma_b"] = scale.sigma(
        games.blend_margin.to_numpy(float), games.g.to_numpy(float)
    )
    games["win_prob_b"] = pl.gaussian_home_win_probability(
        games.blend_margin.to_numpy(float), games.sigma_b.to_numpy(float)
    )
    games["win_prob_v5"] = pl.gaussian_home_win_probability(
        games.v5_margin.to_numpy(float), games.v5_sigma.to_numpy(float)
    )
    return team, games


def with_control_points(
    rows: pd.DataFrame, placebo_rows: pd.DataFrame, control_fits: Mapping
) -> pd.DataFrame:
    """Add `p_a`: the frozen control fit applied to the placebo-shuffled term rows.

    `rows` already carries `f3a` (`phase_f_inputs.to_forecast_rows`); `placebo_rows` is
    the same games with the placebo term columns. Keys must align row for row.
    """
    keys = [
        c
        for c in ("season", "week", "game_id", "is_home", "team")
        if c in rows.columns and c in placebo_rows.columns
    ]
    key_rows, key_placebo = rows[keys].reset_index(drop=True), placebo_rows[keys]
    if not key_rows.equals(key_placebo.reset_index(drop=True)):
        raise PhaseFError("placebo rows do not align with the input rows")
    out = rows.copy()
    out["p_a"] = np.asarray(
        fits.apply_f3a(placebo_rows.reset_index(drop=True), control_fits["p_a"]), float
    )
    return out


def forecast_file_hashes(team: pd.DataFrame, games: pd.DataFrame) -> dict:
    """SHA-256 of each forecast table's parquet bytes, keyed by `FORECAST_FILES`."""
    return {
        name: sha256(e2.parquet_bytes(frame))
        for name, frame in zip(FORECAST_FILES, (team, games), strict=True)
    }


def forecast_sha256(team: pd.DataFrame, games: pd.DataFrame) -> str:
    return sha256(e2.parquet_bytes(team) + e2.parquet_bytes(games))


# ------------------------------------------------------------------ evaluation
def _holm_pass(gains: Mapping[str, dict], alpha: float) -> dict[str, dict]:
    adjusted = pl.holm_adjust({k: v["p"] for k, v in gains.items()})
    return {
        k: {
            **v,
            "p_holm": adjusted[k],
            "passes": bool(adjusted[k] <= alpha and v["ci95"][0] > 0),
        }
        for k, v in gains.items()
    }


def _gain(diff: np.ndarray, blocks, index) -> dict:
    boot = scoring.block_bootstrap(diff, blocks, index)
    gain = float(diff.mean())
    return {
        "gain": gain,
        "ci95": boot["ci95"],
        "se": boot["se"],
        "p": pl.bootstrap_pvalue(gain, boot["replicates"]),
    }


def declared_teams(declaration: Mapping) -> pd.DataFrame:
    """The declared identity frame, one row per game; the only source of team identity."""
    records = declaration.get("teams_frame")
    if not isinstance(records, list) or not records:
        raise PhaseFError("the declaration holds no teams frame")
    frame = pd.DataFrame(records)
    if set(teams_frame.TEAM_FRAME_COLUMNS) - set(frame.columns):
        raise PhaseFError(f"teams frame needs columns {teams_frame.TEAM_FRAME_COLUMNS}")
    if frame.duplicated("game_id").any():
        raise PhaseFError("the declared teams frame repeats a game")
    return frame


@dataclass(frozen=True)
class ScoredSample:
    """The scored arrays that the non-deciding reports read."""

    frame: pd.DataFrame
    err: Mapping
    diffs: Mapping
    blocks: np.ndarray
    index: scoring.BlockIndex


def evaluate(
    spec: PhaseFSpec,
    games: pd.DataFrame,
    outcomes: pd.DataFrame,
    declaration: Mapping,
    swapped_game_ids: tuple[int, ...] = (),
    *,
    registration: Registration = REGISTERED,
) -> dict:
    """The decisions of `decide` plus the non-deciding `report`."""
    decisions, sample = decide(
        spec,
        games,
        outcomes,
        declaration,
        swapped_game_ids,
        registration=registration,
    )
    return {**decisions, "sensitivity": report(sample)}


def decide(
    spec: PhaseFSpec,
    games: pd.DataFrame,
    outcomes: pd.DataFrame,
    declaration: Mapping,
    swapped_game_ids: tuple[int, ...] = (),
    *,
    registration: Registration = REGISTERED,
) -> tuple[dict, ScoredSample]:
    """Gates, hypotheses, probability results, label and eligibility; a pure function.

    It runs no report, so the decisions can be persisted before `report` can fail.
    `outcomes` are already in the declared orientation (`align_outcomes`). Team identity
    comes only from the declaration's `teams_frame`; it feeds the team-clustered
    report for totals. `swapped_game_ids` are recorded in the result.
    """
    if not set(OUTCOME_COLUMNS) <= set(outcomes.columns):
        raise PhaseFError(f"outcomes need columns {OUTCOME_COLUMNS}")
    teams = declared_teams(declaration)
    if outcomes.duplicated(["season", "game_id"]).any():
        raise PhaseFError("outcomes hold a duplicated game")
    frame = games.merge(
        outcomes[["season", "game_id", "home_points", "away_points"]],
        on=["season", "game_id"],
        how="left",
        validate="1:1",
    ).merge(teams[list(TEAM_ID_COLUMNS)], on="game_id", how="left", validate="1:1")
    if frame[["home_points", "away_points"]].isna().any().any():
        raise PhaseFError("a forecast game has no outcome")
    if frame[["home_team", "away_team"]].isna().any().any():
        raise PhaseFError("a forecast game has no team ids")
    if len(outcomes) != len(games):
        raise PhaseFError("outcomes hold games that were not forecast")
    if spec.games_per_week is not None:
        per_week = games.groupby("week").game_id.nunique()
        expected = dict(
            zip(sorted(spec.verified_weeks), spec.games_per_week, strict=True)
        )
        if {int(w): int(n) for w, n in per_week.items()} != expected:
            raise PhaseFError(
                "forecast games per week differ from the declared population"
            )
    require_registered_population(frame, registration)
    fcs = int((frame.population != "fbs_fbs").sum())
    frame = frame.loc[frame.population.eq("fbs_fbs")].reset_index(drop=True)
    actual = {
        "margin": (frame.home_points - frame.away_points).to_numpy(float),
        "total": (frame.home_points + frame.away_points).to_numpy(float),
    }
    err = {
        (m, t): np.abs(frame[f"{m}_{t}"].to_numpy(float) - actual[t])
        for m in ("v5", *CANDIDATES, CONTROL)
        for t in POINT_TARGETS
    }
    blocks = (frame.season * 100 + frame.week).to_numpy()
    index = scoring.block_index_matrix(blocks, spec.replicates, spec.seed)
    early = (
        (frame.week <= spec.early_week_max).to_numpy()
        if spec.early_week_max is not None
        else None
    )
    raw, gates, diffs = {}, {}, {}
    for cand in (*CANDIDATES, CONTROL):
        for t in POINT_TARGETS:
            diff = diffs[f"{cand}_{t}"] = err["v5", t] - err[cand, t]
            raw[f"{cand}_{t}"] = _gain(diff, blocks, index)
            gates[f"{cand}_{t}"] = {
                "not_worse_than_tolerance": bool(diff.mean() >= -spec.worse_tolerance),
                "early_weeks_not_worse": None
                if early is None
                else bool(diff[early].mean() >= 0),
                "pooled_mae": {
                    "v5": float(err["v5", t].mean()),
                    cand: float(err[cand, t].mean()),
                },
            }
    # the candidate Holm family: stack and blend, each on margin and total
    candidate_keys = [f"{c}_{t}" for c in CANDIDATES for t in POINT_TARGETS]
    hypotheses = _holm_pass({k: raw[k] for k in candidate_keys}, spec.alpha)
    # amendment 23: the control is substituted for the blend in the same family
    control_family = [
        *(f"stack_{t}" for t in POINT_TARGETS),
        *(f"{CONTROL}_{t}" for t in POINT_TARGETS),
    ]
    control_holm = _holm_pass({k: raw[k] for k in control_family}, spec.alpha)
    hypotheses.update({k: control_holm[k] for k in control_family if CONTROL in k})
    for cand in (*CANDIDATES, CONTROL):
        # candidate-level 0.10 gate: neither target's pooled MAE may be worse than V5
        # by more than the tolerance, or the candidate passes on no target
        both_ok = all(
            gates[f"{cand}_{t}"]["not_worse_than_tolerance"] for t in POINT_TARGETS
        )
        for t in POINT_TARGETS:
            g = gates[f"{cand}_{t}"]
            g["identities"] = True  # margin = h - a, total = h + a: by construction
            g["not_worse_on_both_targets"] = both_ok
            g["hypothesis"] = hypotheses[f"{cand}_{t}"]["passes"]
            g["passes"] = bool(
                g["hypothesis"] and both_ok and g["early_weeks_not_worse"] is not False
            )
    # stack against the blend on team-score MAE (per game, mean of its two team rows)
    team_gain = _gain(_team_score_gain(frame, "blend", "stack"), blocks, index)
    confirmation = classify(
        {
            c: {t: gates[f"{c}_{t}"]["passes"] for t in POINT_TARGETS}
            for c in CANDIDATES
        },
        team_gain["ci95"][0] > 0,
    )
    probability = _probability(
        spec, frame, actual["margin"], blocks, index, confirmation["label"], err
    )
    decisions = {
        "population": {
            "fbs_vs_fbs_games": int(len(frame)),
            "fbs_vs_fcs_games_reported_separately": fcs,
            "verified_weeks": sorted(int(w) for w in spec.verified_weeks),
        },
        "hypotheses": hypotheses,
        "gates": gates,
        "stack_over_blend_team_score": team_gain,
        "probability": probability,
        "scientific_confirmation": confirmation,
        "adoption_eligibility": adoption_eligibility(
            confirmation["label"],
            {t: gates[f"{CONTROL}_{t}"]["passes"] for t in POINT_TARGETS},
        ),
        "operational_status": dict(OPERATIONAL_STATUS),
        "outcome_alignment": {
            "swapped_game_ids": sorted(int(g) for g in swapped_game_ids),
            "note": "published finals reoriented to the declared home team; margin "
            "signs follow the declared home team",
        },
    }
    return decisions, ScoredSample(frame, err, diffs, blocks, index)


def report(sample: ScoredSample) -> dict:
    """Reports that decide nothing: game-level intervals (amendment 2), team-clustered
    intervals for totals (amendment 15), and SPA and MCS on the shared block index."""
    frame, err, diffs = sample.frame, sample.err, sample.diffs
    blocks, index = sample.blocks, sample.index
    intervals = {}
    for key, diff in diffs.items():
        mean = float(diff.mean())
        half = scoring.Z_95 * float(diff.std(ddof=1)) / np.sqrt(len(diff))
        intervals[key] = {
            "mean_gain": mean,
            "game_level_ci95": [mean - half, mean + half],
        }
        if key.endswith("_total"):
            clustered = scoring.dyadic_team_se(
                diff, frame.home_team.to_numpy(), frame.away_team.to_numpy()
            )
            intervals[key]["team_clustered"] = clustered
    arms = (*CANDIDATES, CONTROL)
    spa, mcs = {}, {}
    for t in POINT_TARGETS:
        family = {a: err[a, t] for a in arms}
        spa[t] = multiple_comparisons.spa(err["v5", t], family, blocks, index)
        mcs[t] = multiple_comparisons.mcs({"v5": err["v5", t], **family}, blocks, index)
    blocks_n = int(len(index.blocks))
    return {
        "decides_nothing": True,
        "block_bootstrap_blocks": blocks_n,
        "block_disclosure": f"the season-week block bootstrap has {blocks_n} blocks; "
        "its intervals, Holm p-values, SPA and MCS are coarse at that block count",
        "intervals": intervals,
        "spa_benchmark_v5": spa,
        "mcs_over_v5_and_arms": mcs,
    }


def adoption_eligibility(label: str, control_clears: Mapping[str, bool]) -> dict:
    """Amendment 23: only a confirmed blend whose control `blend_pa_v5` clears on no
    target is eligible; the stack and B have no eligible control and are never adoptable."""
    cleared = sorted(t for t, v in control_clears.items() if v)
    if label != "confirmed_blend":
        blend = f"not confirmed (scientific label {label})"
    elif cleared:
        blend = f"blocked: control {CONTROL} clears on {', '.join(cleared)}"
    else:
        blend = "confirmed and the control clears no target"
    no_control = f"{NO_CONTROL_LABEL}: no eligible control is registered (amendment 23)"
    return {
        "stack": {"eligible": False, "reason": no_control},
        "blend": {"eligible": blend.startswith("confirmed and"), "reason": blend},
        "b": {"eligible": False, "reason": no_control},
        "control": CONTROL,
        "controls": CONTROLLED_CANDIDATE,
        "control_clears_by_target": {t: bool(v) for t, v in control_clears.items()},
        "amendment_16_blocks_adoption": bool(cleared),
        "note": "confirmation is not production adoption; a future control needs a "
        "new prospective amendment and an unseen population",
    }


def _team_score_gain(
    frame: pd.DataFrame, reference: str, challenger: str
) -> np.ndarray:
    """Per-game mean over its two team rows of |ref error| - |challenger error|."""

    # team points are recovered from margin and total: home = (t + m)/2, away = (t - m)/2
    def points(name):
        m, t = (
            frame[f"{name}_margin"].to_numpy(float),
            frame[f"{name}_total"].to_numpy(float),
        )
        return (t + m) / 2, (t - m) / 2

    ah, aa = frame.home_points.to_numpy(float), frame.away_points.to_numpy(float)
    out = []
    for name in (reference, challenger):
        ph, pa = points(name)
        out.append((np.abs(ph - ah) + np.abs(pa - aa)) / 2)
    return out[0] - out[1]


def classify(passes: Mapping[str, Mapping[str, bool]], stack_beats_blend: bool) -> dict:
    """Amendment 19 label, literal precedence: confirmed_stack > confirmed_blend >
    v5_retained_stack_descriptive > partial_confirmation > unsuccessful."""
    full = {c: all(passes[c].values()) for c in CANDIDATES}
    any_pass = {c: any(passes[c].values()) for c in CANDIDATES}
    if full["stack"] and stack_beats_blend:
        label = "confirmed_stack"
    elif full["blend"]:
        label = "confirmed_blend"
    elif full["stack"]:
        # the stack passes both targets without beating the blend and the blend fails:
        # V5 is retained and the stack result is descriptive
        label = "v5_retained_stack_descriptive"
    elif any(any_pass.values()):
        label = "partial_confirmation"
    else:
        label = "unsuccessful"
    return {
        "label": label,
        "candidate_passes": {c: dict(passes[c]) for c in CANDIDATES},
        "stack_beats_blend_team_score": bool(stack_beats_blend),
    }


def _mae_non_regression(frame: pd.DataFrame, err: Mapping) -> dict:
    """Amendment 18 MAE non-regression of the blend mean (B's mean) against V5, with the
    registered semantics of `phase_e_distributions.mae_gates`: not worse overall by more
    than TOL and not worse in any season by more than SEASON_LIMIT + TOL. 2026 is one
    season; the weeks 0 to 4 component cannot be evaluated here (amendment 22)."""
    out = {}
    for t in POINT_TARGETS:
        worse = pd.Series(err["blend", t] - err["v5", t])
        seasons = worse.groupby(frame.season.to_numpy()).mean()
        overall = float(worse.mean())
        out[t] = {
            "worse_overall": overall,
            "worse_by_season": {str(s): float(v) for s, v in seasons.items()},
            "weeks_le_4": "not evaluable on 2026 (amendment 22)",
            "ok": bool(
                overall <= MAE_TOL and (seasons <= SEASON_LIMIT + MAE_TOL).all()
            ),
        }
    return out


def _probability(spec, frame, margin, blocks, index, label, err) -> dict:
    """B on the blend mean against V5's stored-sigma Gaussian (separate Holm family)."""
    home_win = (margin > 0).astype(float)
    mu_b, s_b = frame.blend_margin.to_numpy(float), frame.sigma_b.to_numpy(float)
    mu_v, s_v = frame.v5_margin.to_numpy(float), frame.v5_sigma.to_numpy(float)
    ll_v = scoring.log_loss(frame.win_prob_v5.to_numpy(float), home_win)
    ll_b = scoring.log_loss(frame.win_prob_b.to_numpy(float), home_win)
    crps_v = scoring.gaussian_crps(mu_v, s_v, margin)
    crps_b = scoring.gaussian_crps(mu_b, s_b, margin)
    raw = {
        "log_loss": _gain(ll_v - ll_b, blocks, index),
        "crps": _gain(crps_v - crps_b, blocks, index),
    }
    floors = {"log_loss": pl.FLOOR_LOGLOSS, "crps": pl.FLOOR_CRPS}
    holm = _holm_pass(raw, spec.alpha)
    for k, v in holm.items():
        v["floor"] = floors[k]
        v["passes"] = bool(v["passes"] and v["gain"] >= floors[k])
    lower, upper = scoring.equal_tail_interval(mu_b, s_b, 0.9)
    calib = pl.score_rows(
        frame.win_prob_b.to_numpy(float), home_win, lower, upper, margin
    )
    slope_ok = bool(0.85 <= calib["recalibration_slope"] <= 1.15)
    cov_ok = bool(0.87 <= calib["coverage"] <= 0.93)
    mae = _mae_non_regression(frame, err)
    return {
        "family": holm,
        "calibration": {k: float(v) for k, v in calib.items()},
        "slope_ok": slope_ok,
        "coverage_ok": cov_ok,
        "mae_non_regression": mae,
        "b_passes": bool(
            all(v["passes"] for v in holm.values())
            and slope_ok
            and cov_ok
            and all(v["ok"] for v in mae.values())
        ),
        "informational_only": label == "confirmed_stack",
        "note": "B is confirmable only for the blend mean; informational if the stack is selected",
    }


# ------------------------------------------------------------------ declaration
def decision_rules(spec: PhaseFSpec) -> dict:
    """The registered decision rules, bound into the declaration as text. The lists
    quote the amendment 25 clause sentence for sentence."""
    per_week = ", ".join(str(n) for n in POPULATION_GAMES_PER_WEEK_2026)
    return {
        "governing_clause": {
            "amendment": 25,
            "sha256": EQUAL_INFORMATION_CLAUSE_SHA256,
            "note": "the registered amendment 25 clause governs; this text restates "
            "it and the clause prevails. Amendment 24's comparator rule, tiers and "
            "gate do not govern this evaluation",
        },
        "comparator": "Operational V5 computed from the inputs pinned for the game's "
        "week at that week's registered pre-week cutoff, in the pre-cutoff "
        "schedule's home and away orientation: the V5 column of the frozen forecast "
        "set, with the Gaussian of its forecast margin and stored sigma as its "
        "home-win probability. No served release, publication evidence or "
        "served-parity gate is required; served-row equality is a descriptive audit",
        "population": f"{sum(POPULATION_GAMES_PER_WEEK_2026)} FBS-vs-FBS games, 2026 "
        f"Weeks 7 to 15, per week {per_week}; game 401874049 stays excluded; no game "
        "is added or removed and there is no reduced-population fallback",
        "input_timing": [
            "Missing football-input timing evidence for any included week or input "
            "blocks confirmation.",
            "A reduced population needs a separate prospective amendment on "
            "amendment 19's terms.",
        ],
        "outcomes": "official final scores as published, from one hash-pinned "
        "final-close finals object and its same-revision schedule, both named in the "
        "committed declaration before any scoring; the score-reconciliation "
        "exceptions file is not read; games align by stable team id to the declared "
        "pre-cutoff orientation, a swapped pair is reoriented and listed and any "
        "other difference refuses; neutral-site games keep the pre-cutoff "
        "orientation; later corrections are appended as notes and never rescored",
        "point_rules": [
            "Gain is the V5 absolute error minus the candidate's, averaged over games, "
            "for margin and total separately. Intervals are two-sided 95% paired "
            "season-week block bootstrap (2,000 replicates, seed 20260928).",
            "One Holm family, alpha 0.05: stack and blend, each on margin and total. "
            "For the control decision, the control replaces the blend in a family with "
            "the stack.",
            "A hypothesis passes when its Holm-adjusted p is at most 0.05 and its 95% "
            "lower bound is above 0.",
            "A candidate, or the control, passes a target only if that hypothesis "
            "passes and neither target's pooled MAE is worse than V5's by more than "
            "0.10. No Weeks 0 to 4 gate is evaluated on 2026.",
            "The stack beats the blend when the 95% lower bound of the "
            "blend-minus-stack team-score MAE (per game, mean of the two team rows) "
            "is above 0.",
            "Label, in this order of precedence: `confirmed_stack` (stack passes both "
            "targets and beats the blend); `confirmed_blend` (blend passes both "
            "targets); `v5_retained_stack_descriptive` (stack passes both targets "
            "without beating the blend and the blend fails); `partial_confirmation` (a "
            "candidate passes one target only); `unsuccessful`.",
        ],
        "probability_rules": [
            "B against V5 on home-win log loss and on margin CRPS, a separate Holm "
            "family of exactly those two hypotheses, alpha 0.05, each with a 95% "
            "block lower bound above 0 and a mean gain of at least 0.0025 log loss "
            "and 0.025 CRPS points.",
            "B passes only if both pass, the recalibration slope is within 0.85 to "
            "1.15, 90% interval coverage is within 0.87 to 0.93, and the blend mean "
            "is not worse than V5 on margin or total MAE by more than 1e-9 overall "
            "or by more than 0.10 (plus 1e-9) in any season.",
            "B is informational only if the label is `confirmed_stack`.",
        ],
        "recovery": [
            "Phase F produces one result. A refusal before the started marker spends "
            "nothing.",
            "A failure after the started marker spends the evaluation unless the "
            "owner approves a recovery under rules 4 to 8.",
            "A computed result is final, whether it was stored, displayed, used or "
            "lost, and even if partial. A disappointing, unexpected or disputed "
            "result, a lost result, or a later score correction never permits a "
            "rerun. A stored result with a missing receipt is reported from the "
            "stored bytes without re-evaluating.",
            "A recovery requires affirmative evidence that no evaluation statistic, "
            "forecast-versus-outcome comparison, gain, interval, p-value, "
            "classification or other decision-relevant result was computed, exposed, "
            "persisted, transmitted or used, and that no population score was "
            "displayed, saved, transmitted or inspected. A missing result file is not "
            "that evidence. The evidence includes the complete captured process "
            "output, the storage listing and the point in the code where execution "
            "stopped. Uncertainty consumes the attempt.",
            "Forecasts, fits, inputs, population, hypotheses, thresholds, outcome "
            "pins, alignment and decision rules are unchanged. A failure that cannot "
            "be corrected without changing one of them is not recoverable.",
            "A recovery needs a separate written owner authorization naming the "
            "failed attempt, an independent review by someone who wrote neither the "
            "failed code nor the fix, and a committed code change limited to the "
            "defect. The earlier scoring authorization does not carry over.",
            "Every attempt marker, ledger entry, receipt and log is preserved. None "
            "is deleted, replaced or renumbered; a recovery writes new records beside "
            "them.",
            "At most one recovery is permitted, and it is a scoring run under "
            "amendment 17 that takes the next cumulative look count and refers to the "
            "failed attempt. If the failure came before the original ledger append, "
            "the failed attempt has a marker and no entry, none is added for it "
            "afterwards, and the recovery takes the count the attempt would have "
            "taken. If the failure came after the append, the original entry stays "
            "and the recovery takes the following count. The report states the count "
            "and the failed attempt. A failed recovery spends the evaluation.",
            'This amendment grants no retry authority. "A failed 2026 score ends that '
            'candidate" (amendment 19) refers to a computed result, not to an '
            "execution that produced none. With no result there is no label and V5 "
            "stays operational.",
        ],
        "readouts": "amendment 20 descriptive tables only, produced after the "
        "registered look from hash-verified inputs that first reproduce the "
        "registered statistics, deciding nothing: V5 verified as served (189 games), "
        "without games 401871053, 401871054, 401871067 and 401871068 (441), without "
        "neutral-site games (436), neutral-site games only (9) and each week separately",
        "outcome_table": [
            {
                "label": "confirmed_stack",
                "condition": "stack passes every gate on both targets and beats the "
                "blend on team-score MAE with a lower bound above 0",
            },
            {
                "label": "confirmed_blend",
                "condition": "blend passes every gate on both targets and the "
                "confirmed-stack condition is not met",
            },
            {
                "label": "v5_retained_stack_descriptive",
                "condition": "stack passes both targets without beating the blend "
                "and the blend fails; V5 retained, stack result descriptive",
            },
            {
                "label": "partial_confirmation",
                "condition": "a candidate passes on one target only; recorded",
            },
            {"label": "unsuccessful", "condition": "neither candidate confirms"},
        ],
        "precedence": "confirmed_stack > confirmed_blend > "
        "v5_retained_stack_descriptive > partial_confirmation > unsuccessful",
        "adoption": f"the stack and B have no eligible control and are "
        f"{NO_CONTROL_LABEL}; the blend is eligible only if confirmed_blend and "
        f"{CONTROL}, under the same candidate-level gate, clears no target",
        "control_disclosure": "under the candidate-level gate the control can clear "
        "less often than under a per-target gate; it shares half its mean with the blend",
        "operational_status": OPERATIONAL_STATUS["note"],
        "sensitivity": "game-level intervals, team-clustered intervals for totals, "
        "SPA and MCS are reported and decide nothing; SPA and MCS use the season-week "
        "block bootstrap",
    }


def comparator_clause_text(
    markdown: str, start_marker: str | None = None, end_marker: str | None = None
) -> str:
    """A canonical clause: the text between the markers (amendment 24's unless given),
    trailing whitespace stripped per line, LF endings, surrounding blank lines removed."""
    start_marker = start_marker or CLAUSE_START
    end_marker = end_marker or CLAUSE_END
    if markdown.count(start_marker) != 1 or markdown.count(end_marker) != 1:
        raise DeclarationError(f"clause markers {start_marker} are not unique")
    start = markdown.index(start_marker) + len(start_marker)
    end = markdown.index(end_marker)
    if end < start:
        raise DeclarationError(f"clause markers {start_marker} are misordered")
    lines = markdown[start:end].replace("\r\n", "\n").strip().split("\n")
    return "\n".join(line.rstrip() for line in lines)


def _protocol_documents(repo_root: Path) -> tuple[bytes, dict]:
    """The Markdown protocol bytes and the parsed yaml mirror."""
    root = Path(repo_root)
    try:
        markdown_bytes = (root / PROTOCOL_MD_PATH).read_bytes()
        yaml_bytes = (root / PROTOCOL_YAML_PATH).read_bytes()
    except FileNotFoundError as error:
        raise DeclarationError(f"{error.filename} is missing") from error
    return markdown_bytes, yaml.safe_load(yaml_bytes) or {}


def comparator_binding(repo_root: Path) -> dict:
    """Hash the Markdown protocol and its amendment 24 clause, and require the yaml
    mirror to carry the same clause hash; any difference refuses."""
    markdown_bytes, mirror = _protocol_documents(repo_root)
    clause = sha256(comparator_clause_text(markdown_bytes.decode()).encode())
    block = mirror.get("phase_f_comparator")
    if not isinstance(block, dict) or block.get("clause_sha256") != clause:
        raise DeclarationError(
            "protocol.yaml phase_f_comparator differs from the Markdown clause"
        )
    return {
        "protocol_md_sha256": sha256(markdown_bytes),
        "comparator_clause_sha256": clause,
    }


def equal_information_binding(repo_root: Path) -> dict:
    """Bind the governing amendment 25 clause, its yaml mirror and the frozen file
    hashes it names; the amendment 24 binding is recorded beside it, unchanged."""
    markdown_bytes, mirror = _protocol_documents(repo_root)
    text = comparator_clause_text(
        markdown_bytes.decode(),
        EQUAL_INFORMATION_CLAUSE_START,
        EQUAL_INFORMATION_CLAUSE_END,
    )
    clause = sha256(text.encode())
    if clause != EQUAL_INFORMATION_CLAUSE_SHA256:
        raise DeclarationError("the amendment 25 clause differs from its registration")
    block = mirror.get("phase_f_equal_information")
    if not isinstance(block, dict) or block.get("clause_sha256") != clause:
        raise DeclarationError(
            "protocol.yaml phase_f_equal_information differs from the Markdown clause"
        )
    for key, value in REGISTERED_INPUT_SHA256.items():
        if value not in text or (
            key in MIRRORED_INPUT_KEYS and block.get(key) != value
        ):
            raise DeclarationError(f"{key} differs from the amendment 25 registration")
    return {
        **comparator_binding(repo_root),
        "equal_information_clause_sha256": clause,
    }


def frame_records(frame: pd.DataFrame) -> list[dict]:
    """The frame as canonical JSON-able records, ordered by game id."""
    return [
        {
            "game_id": int(r.game_id),
            "week": int(r.week),
            "home_id": int(r.home_id),
            "away_id": int(r.away_id),
            "home_team": str(r.home_team),
            "away_team": str(r.away_team),
            "neutral_site": bool(r.neutral_site),
        }
        for r in frame[list(teams_frame.TEAM_FRAME_COLUMNS)]
        .sort_values("game_id")
        .itertuples()
    ]


def comparator_release_table(rows, game_ids) -> list[dict] | None:
    """Per-game comparator release and tier, from the served parity gate's game rows.

    Every declared game needs exactly one row in tier 1 to 3 with a real release; the
    served-parity gate must have passed. None (no table supplied) is carried as None."""
    if rows is None:
        return None
    from scripts.research.phase_f_served_parity import PASSING_TIERS, UNCOVERED

    table = [
        {
            "game_id": int(r["game_id"]),
            "comparator_release": str(r["comparator_release"]),
            "tier": str(r["tier"]),
        }
        for r in rows
    ]
    ids = [r["game_id"] for r in table]
    if len(set(ids)) != len(ids) or set(ids) != {int(g) for g in game_ids}:
        raise DeclarationError("comparator releases do not cover the declared games")
    bad = sorted(
        r["game_id"]
        for r in table
        if r["tier"] not in PASSING_TIERS or r["comparator_release"] == UNCOVERED
    )
    if bad:
        raise DeclarationError(
            f"games {bad[:10]} are uncovered or not tier 1 to 3: the gate must pass"
        )
    return sorted(table, key=lambda r: r["game_id"])


# ------------------------------------------------------------------ declaration, schema 2
@dataclass(frozen=True)
class DeclarationSources:
    """Where one declaration is derived from: the checkout (protocol, evidence, revision
    manifests, code), the lab (frozen fits and ledger), and the forecast and inputs
    directories. Nothing here is a registered value."""

    repo_root: Path
    storage: ResearchStorage
    frozen_prefix: str
    controls_prefix: str
    forecast_dir: Path
    inputs_dir: Path


def _read(path: Path) -> bytes:
    try:
        return Path(path).read_bytes()
    except OSError as error:
        raise DeclarationError(f"{path} is unreadable: {error}") from error


def _registered_file(root: Path, path: str, expected: str) -> bytes:
    raw = _read(root / path)
    if sha256(raw) != expected:
        raise DeclarationError(f"{path} differs from its registered SHA-256")
    return raw


def _require_equal(name: str, got, expected) -> None:
    if got != expected:
        raise DeclarationError(f"{name} differs from the registration")


def _load_forecasts(forecast_dir: Path, registration: Registration):
    """(team, games, manifest, hashes) from forecast bytes equal to the registered ones."""
    raw = {
        key: _read(Path(forecast_dir) / name)
        for key, name in (
            ("team_forecasts_sha256", FORECAST_FILES[0]),
            ("game_forecasts_sha256", FORECAST_FILES[1]),
            ("forecast_manifest_sha256", "manifest.json"),
        )
    }
    hashes = {key: sha256(data) for key, data in raw.items()}
    for key, value in hashes.items():
        _require_equal(key, value, registration.input_sha256[key])
    manifest = json.loads(raw["forecast_manifest_sha256"])
    listed = {
        FORECAST_FILES[0]: hashes["team_forecasts_sha256"],
        FORECAST_FILES[1]: hashes["game_forecasts_sha256"],
    }
    if manifest.get("files") != listed:
        raise DeclarationError(
            "forecast manifest file hashes differ from the forecasts"
        )
    team_raw, games_raw = raw["team_forecasts_sha256"], raw["game_forecasts_sha256"]
    hashes["forecast_sha256"] = sha256(team_raw + games_raw)
    team = pd.read_parquet(pd.io.common.BytesIO(team_raw))
    games = pd.read_parquet(pd.io.common.BytesIO(games_raw))
    return team, games, manifest, hashes


def _protocol_fields(root: Path) -> dict:
    fields = equal_information_binding(root)
    fields["protocol_yaml_sha256"] = sha256(_read(root / PROTOCOL_YAML_PATH))
    for key, expected in (
        ("protocol_md_sha256", EXPECTED_PROTOCOL_MD_SHA256),
        ("protocol_yaml_sha256", EXPECTED_PROTOCOL_YAML_SHA256),
        ("comparator_clause_sha256", EXPECTED_COMPARATOR_CLAUSE_SHA256),
    ):
        _require_equal(key, fields[key], expected)
    return fields


def _evidence_fields(root: Path, registration: Registration) -> dict:
    path, expected = registration.timing_evidence
    evidence = json.loads(_registered_file(root, path, expected))
    weeks = {int(w["week"]): w for w in evidence["weeks"]}
    for week in registration.weeks:
        entry = weeks.get(week, {})
        if entry.get("determination") != "verified" or entry.get("unproven_inputs"):
            raise DeclarationError(f"Week {week} input timing is not verified")
    served = []
    for served_path, served_sha in registration.served_equality_evidence:
        _registered_file(root, served_path, served_sha)
        served.append({"path": served_path, "sha256": served_sha})
    return {
        "timing_evidence": {
            "path": path,
            "sha256": expected,
            "verified_weeks": list(registration.weeks),
        },
        "served_equality_evidence": served,
    }


def _shared_components(markdown: str) -> list[dict]:
    """The rows of the feasibility audit's "Shared components" table."""
    _, found, rest = markdown.partition("\n## Shared components\n")
    cells = [
        [c.strip() for c in line.strip().strip("|").split("|")]
        for line in rest.split("\n## ")[0].splitlines()
        if line.startswith("|")
    ]
    rows = cells[2:]  # after the header and separator
    if not found or not rows or any(len(r) != 2 for r in rows):
        raise DeclarationError("the audit holds no shared-component table")
    return [{"component": c, "appears_in": where} for c, where in rows]


def _lineage_audit(
    root: Path, registration: Registration, frozen: Mapping, control_fits: Mapping
) -> dict:
    """Amendment 19: shared components, with each used fit's training seasons and the
    modules each fit manifest recorded checked against this checkout."""
    seasons = list(registration.training_seasons)
    for name, record in (
        ("stack", frozen["stack"]),
        ("f3a", frozen["f3a"]),
        ("b_scale", frozen["b_scale"]),
        ("p_a", control_fits["p_a"]),
    ):
        _require_equal(f"{name} training seasons", record["training_seasons"], seasons)
    modules = {}
    for name, loaded in (("candidate", frozen), ("control", control_fits)):
        recorded = loaded["manifest"].get("module_sha256")
        if not recorded:
            raise DeclarationError(f"{name} fit manifest records no module hashes")
        for path, digest in recorded.items():
            if sha256(_read(root / path)) != digest:
                raise DeclarationError(f"{path} differs from the {name} fit manifest")
        modules[name] = dict(recorded)
    audit = _read(root / registration.lineage_audit_path).decode()
    return {
        "source": registration.lineage_audit_path,
        "shared_components": _shared_components(audit),
        "training_seasons": seasons,
        "fit_module_sha256": modules,
    }


def _population(games: pd.DataFrame, registration: Registration) -> dict:
    require_registered_population(games, registration)
    scored = games.loc[games.population.eq("fbs_fbs")]
    ids = sorted(int(g) for g in scored.game_id)
    if len(set(ids)) != len(ids):
        raise DeclarationError("a scored game is repeated")
    return {
        "games": len(ids),
        "game_ids_sha256": sha256(fits.canonical_bytes(ids)),
        "games_per_week": {
            str(w): n
            for w, n in zip(
                registration.weeks, registration.games_per_week, strict=True
            )
        },
        "excluded_game_ids": list(registration.excluded_game_ids),
    }


def _outcome_source(root: Path, registration: Registration) -> dict:
    """The finals and schedule pins of the final-close manifest; nothing is typed."""
    name = registration.final_close_manifest
    raw = _read(root / teams_frame.REVISION_DIR_PATH / f"revision_manifest_{name}.json")
    source = outcome_loader.OutcomeSource.from_manifest(json.loads(raw), name)
    return {**source.to_dict(), "manifest_sha256": sha256(raw)}


def _ledger(
    storage: ResearchStorage, protocol_id: str, registration: Registration
) -> dict:
    looks = ledger.read_all(storage, protocol_id)
    if any(e["family"] == FAMILY for e in looks):
        raise DeclarationError(f"{FAMILY} already has a ledger look")
    _require_equal("the ledger look count", len(looks), registration.prior_looks)
    return {
        "protocol_id": protocol_id,
        "prior_looks": len(looks),
        "last_look_sha256": sha256(fits.canonical_bytes(looks[-1])),
    }


def _derive(sources: DeclarationSources, registration: Registration):
    """Every declaration field except the team frame, with the forecast tables. Reads no
    pin, finals or schedule object."""
    root, spec = Path(sources.repo_root), registration.spec
    for name, value in REGISTERED_SPEC_VALUES.items():
        _require_equal(f"spec {name}", getattr(spec, name), value)
    thresholds = {
        "gain_floor_log_loss": pl.FLOOR_LOGLOSS,
        "gain_floor_crps": pl.FLOOR_CRPS,
        "mae_tolerance": MAE_TOL,
        "season_limit": SEASON_LIMIT,
        "recalibration_slope": [0.85, 1.15],
        "coverage": [0.87, 0.93],
    }
    _require_equal("the thresholds", thresholds, REGISTERED_THRESHOLDS)
    protocol = _protocol_fields(root)
    frozen = fits.load_frozen(sources.storage, sources.frozen_prefix)
    control_fits = controls.load_controls(sources.storage, sources.controls_prefix)
    team, games, manifest, hashes = _load_forecasts(sources.forecast_dir, registration)
    inputs_raw = _read(Path(sources.inputs_dir) / "manifest.json")
    inputs = {
        **{k: v for k, v in hashes.items() if k != "forecast_sha256"},
        "inputs_manifest_sha256": sha256(inputs_raw),
        "frozen_fits_manifest_sha256": frozen["manifest_sha256"],
        "control_fits_manifest_sha256": control_fits["manifest_sha256"],
    }
    for key, expected in registration.input_sha256.items():
        _require_equal(key, inputs[key], expected)
    _require_equal(
        "the forecast's inputs manifest",
        manifest.get("inputs_manifest_sha256"),
        inputs["inputs_manifest_sha256"],
    )
    pins = teams_frame.schedule_pin_refs(
        json.loads(inputs_raw), root / teams_frame.REVISION_DIR_PATH
    )
    source = _outcome_source(root, registration)
    restricted = {source["finals_uri"], source["schedule_uri"]}
    if restricted & {p["uri"] for p in pins.values()}:
        raise DeclarationError("a weekly pin is a final-close object")
    closure = binding.import_closure(registration.command_module, root)
    mirror = _protocol_documents(root)[1]
    fields = {
        "schema": DECLARATION_SCHEMA,
        "family": FAMILY,
        "arm": ARM,
        "expected_look": EXPECTED_LOOK,
        "spec": spec.to_dict(),
        "thresholds": thresholds,
        "decision_rules": decision_rules(spec),
        "readouts": list(READOUT_DEFINITIONS),
        **protocol,
        "input_sha256": inputs,
        "forecast_sha256": hashes["forecast_sha256"],
        "control": CONTROL,
        "families_without_control": {"stack": NO_CONTROL_LABEL, "b": NO_CONTROL_LABEL},
        **_evidence_fields(root, registration),
        "population": _population(games, registration),
        "alias_table": dict(teams_frame.ALIASES),
        "schedule_pins": pins,
        "outcome_source": source,
        "lineage_audit": _lineage_audit(root, registration, frozen, control_fits),
        "ledger": _ledger(sources.storage, mirror["protocol_id"], registration),
        **closure,
        "numeric_self_check_sha256": binding.numeric_self_check(),
        "authorization_text_required": AUTHORIZATION_TEXT,
    }
    return json.loads(json.dumps(fields, allow_nan=False)), team, games


def _require_same_games(frame: pd.DataFrame, games: pd.DataFrame) -> None:
    if set(frame.game_id) != set(games.game_id) or len(frame) != len(games):
        raise DeclarationError("teams frame games differ from the forecast games")


def build_declaration(
    sources: DeclarationSources,
    reader: teams_frame.PinReader,
    *,
    authorization: str,
    registration: Registration = REGISTERED,
) -> dict:
    """The declaration. `reader.read_bytes(uri)` is called once per weekly schedule pin,
    after every check that needs no pin (bound items, a clean tree, loaded modules,
    inputs structure and games); it is the only retrieval."""
    if authorization != DECLARE_AUTHORIZATION_TEXT:
        raise AuthorizationError(
            f'declaring needs the exact text "{DECLARE_AUTHORIZATION_TEXT}"'
        )
    fields, _, games = _derive(sources, registration)
    require_clean_tree(sources.repo_root)
    binding.require_loaded_in_closure(
        fields["code"]["files"], sources.repo_root, registration.code_root
    )
    frame = teams_frame.build_teams_frame(
        sources.inputs_dir,
        reader=reader,
        revision_dir=Path(sources.repo_root) / teams_frame.REVISION_DIR_PATH,
        game_ids=games.game_id,
    )
    return {
        **fields,
        "teams_frame": frame_records(frame),
        "teams_frame_sha256": teams_frame.frame_sha256(frame),
    }


def declaration_bytes(declaration: Mapping) -> bytes:
    """The bytes of the declaration file that gets committed."""
    return json.dumps(declaration, sort_keys=True, indent=1).encode() + b"\n"


def check_declaration(
    declaration: Mapping,
    sources: DeclarationSources,
    *,
    registration: Registration = REGISTERED,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Re-derive every field and refuse any difference; returns the verified (team, games)
    forecasts. It takes no reader, so it cannot retrieve anything."""
    fields, team, games = _derive(sources, registration)
    for key, value in fields.items():
        # canonical bytes, so 2.0 is not accepted where 2 was derived
        if fits.canonical_bytes(declaration.get(key)) != fits.canonical_bytes(value):
            raise DeclarationError(f"{key} differs from the declaration")
    if set(declaration) != {*fields, "teams_frame", "teams_frame_sha256"}:
        raise DeclarationError("the declaration's fields are not the expected ones")
    frame = declared_teams(declaration)
    teams_frame.check_frame(
        frame, declaration["teams_frame_sha256"], sources.inputs_dir
    )
    _require_same_games(frame, games)
    return team, games


def _git(repo_root: Path, *args: str) -> bytes:
    run = subprocess.run(["git", *args], cwd=repo_root, capture_output=True)
    if run.returncode:
        raise DeclarationError(f"git {args[0]} failed: {run.stderr.decode().strip()}")
    return run.stdout


def require_clean_tree(repo_root: Path) -> None:
    if _git(repo_root, "status", "--porcelain", "--untracked-files=all").strip():
        raise DeclarationError("the working tree is not clean")


def require_committed(repo_root: Path, path: Path) -> bytes:
    """The declaration file's bytes, if the tree is clean and HEAD holds the same bytes."""
    root = Path(repo_root).resolve()
    require_clean_tree(root)
    raw = _read(Path(path))
    resolved = Path(path).resolve()
    if not resolved.is_relative_to(root):
        raise DeclarationError("the declaration file is outside the repository")
    if _git(root, "show", f"HEAD:{resolved.relative_to(root).as_posix()}") != raw:
        raise DeclarationError("the declaration file differs from HEAD")
    return raw


def verify_declaration(
    path: Path,
    sources: DeclarationSources,
    *,
    registration: Registration = REGISTERED,
) -> tuple[dict, pd.DataFrame, pd.DataFrame]:
    """Every check a scoring run makes on its declaration, all before any retrieval."""
    declaration = json.loads(require_committed(sources.repo_root, path))
    team, games = check_declaration(declaration, sources, registration=registration)
    binding.require_loaded_in_closure(
        declaration["code"]["files"], sources.repo_root, registration.code_root
    )
    return declaration, team, games


def run_id(declaration: Mapping) -> str:
    return f"phase-f-{declaration['forecast_sha256'][:12]}"
