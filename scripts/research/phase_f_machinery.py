"""Phase F forecast, scoring and one-time receipt machinery (amendment 19).

Pure, outcome-blind forecast construction from the frozen fits, then a scoring path that
can run exactly once. Nothing here reads a 2026 value on its own: the verified-week set
and the gate options arrive as a `PhaseFSpec` (amendment 22 and the verified-weeks
evidence fill it in Task 5b), 2026 inputs arrive as frames, and 2026 outcomes arrive only
through `PhaseFEnvironment.outcome_loader`, which `real()` sets to a loader that refuses.

    forecast(spec, frozen, team_rows) -> (team forecasts, game forecasts)   outcome-blind
    build_declaration(...)  /  check_declaration(...)                        outcome-blind
    score(env, declaration, team_forecasts, game_forecasts, text=...)        one time
    verify_receipt(env, ...)                                                 reads the receipt

`score` refuses unless the authorization text is exactly "Authorized: score Phase F.",
verifies the declaration against the frozen-fit manifest and the forecast hashes, refuses
if any receipt for this run already exists, writes a create-once started marker, appends
the ledger look, and only then calls the outcome loader. A crash after the outcome
loader therefore still blocks a second evaluation.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab import e2_layer, ledger, scoring
from cks_picks_cfb.ratings_lab import predictive_distributions as pl
from cks_picks_cfb.ratings_lab.artifacts import ResearchStorage, sha256
from scripts.research import e2_feasibility as e2
from scripts.research import phase_f_controls as controls
from scripts.research import phase_f_fits as fits

AUTHORIZATION_TEXT = "Authorized: score Phase F."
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
OUTCOME_COLUMNS = ("season", "week", "game_id", "home_points", "away_points")
MODULES = (
    "scripts/research/phase_f_machinery.py",
    "scripts/research/phase_f_fits.py",
    "scripts/research/phase_f_anchors.py",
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


def evaluate(spec: PhaseFSpec, games: pd.DataFrame, outcomes: pd.DataFrame) -> dict:
    """Score the declared forecasts against outcomes; a pure function."""
    if not set(OUTCOME_COLUMNS) <= set(outcomes.columns):
        raise PhaseFError(f"outcomes need columns {OUTCOME_COLUMNS}")
    if outcomes.duplicated(["season", "game_id"]).any():
        raise PhaseFError("outcomes hold a duplicated game")
    frame = games.merge(
        outcomes[["season", "game_id", "home_points", "away_points"]],
        on=["season", "game_id"],
        how="left",
        validate="1:1",
    )
    if frame[["home_points", "away_points"]].isna().any().any():
        raise PhaseFError("a forecast game has no outcome")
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
    fcs = int((frame.population != "fbs_fbs").sum())
    frame = frame.loc[frame.population.eq("fbs_fbs")].reset_index(drop=True)
    if frame.empty:
        raise PhaseFError("no FBS-vs-FBS game to score")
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
    raw, gates = {}, {}
    for cand in (*CANDIDATES, CONTROL):
        for t in POINT_TARGETS:
            diff = err["v5", t] - err[cand, t]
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
    for key, g in gates.items():
        g["identities"] = True  # margin = h - a and total = h + a hold by construction
        g["hypothesis"] = hypotheses[key]["passes"]
        g["passes"] = bool(
            g["hypothesis"]
            and g["not_worse_than_tolerance"]
            and g["early_weeks_not_worse"] is not False
        )
    # stack against the blend on team-score MAE (per game, mean of its two team rows)
    stack_team = _team_score_gain(frame, "blend", "stack")
    team_gain = _gain(stack_team, blocks, index)
    outcome = classify(
        {
            c: {t: gates[f"{c}_{t}"]["passes"] for t in POINT_TARGETS}
            for c in CANDIDATES
        },
        team_gain["ci95"][0] > 0,
    )
    adoption = adoption_decision(
        outcome,
        {t: gates[f"{CONTROL}_{t}"]["passes"] for t in POINT_TARGETS},
    )
    return {
        "population": {
            "fbs_vs_fbs_games": int(len(frame)),
            "fbs_vs_fcs_games_reported_separately": fcs,
            "verified_weeks": sorted(int(w) for w in spec.verified_weeks),
        },
        "hypotheses": hypotheses,
        "gates": gates,
        "stack_over_blend_team_score": team_gain,
        "probability": _probability(
            spec, frame, actual["margin"], blocks, index, outcome
        ),
        "outcome": outcome,
        "adoption": adoption,
    }


def adoption_decision(outcome: Mapping, control_clears: Mapping[str, bool]) -> dict:
    """Amendment 23: the blend is adoptable only if it is confirmed and its control
    `blend_pa_v5` clears on no target; the stack and B have no eligible control, so
    their results are reported and are never adoptable."""
    cleared = bool(any(control_clears.values()))
    return {
        "amendment_16_blocks_adoption": cleared,
        "control": CONTROL,
        "controls": CONTROLLED_CANDIDATE,
        "control_clears_by_target": {t: bool(v) for t, v in control_clears.items()},
        "blend_adoptable": bool(outcome["label"] == "confirmed_blend" and not cleared),
        "stack": NO_CONTROL_LABEL,
        "b": NO_CONTROL_LABEL,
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
    """Amendment 19 outcome table from per-candidate per-target gate results."""
    full = {c: all(passes[c].values()) for c in CANDIDATES}
    any_pass = {c: any(passes[c].values()) for c in CANDIDATES}
    if full["stack"] and stack_beats_blend:
        label = "confirmed_stack"
    elif full["blend"]:
        label = "confirmed_blend"
    elif full["stack"]:
        # literal amendment 19: the stack passes both targets without beating the blend
        # and the blend fails: V5 is retained and the stack result is descriptive
        label = "v5_retained_stack_descriptive"
    elif any(any_pass.values()):
        label = "partial_confirmation"
    else:
        label = "unsuccessful"
    return {
        "label": label,
        "candidate_passes": {c: dict(passes[c]) for c in CANDIDATES},
        "stack_beats_blend_team_score": bool(stack_beats_blend),
        "v5_stays_operational": label not in ("confirmed_stack", "confirmed_blend"),
    }


def _probability(spec, frame, margin, blocks, index, outcome) -> dict:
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
    return {
        "family": holm,
        "calibration": {k: float(v) for k, v in calib.items()},
        "slope_ok": slope_ok,
        "coverage_ok": cov_ok,
        "b_passes": bool(
            all(v["passes"] for v in holm.values()) and slope_ok and cov_ok
        ),
        "informational_only": outcome["label"] == "confirmed_stack",
        "note": "B is confirmable only for the blend mean; informational if the stack is selected",
    }


# ------------------------------------------------------------------ environment
def _refusing_outcome_loader(spec: PhaseFSpec) -> pd.DataFrame:
    raise PermissionError(
        "no real outcome loader exists in Task 5a; Task 6 wires one and only after "
        f'the exact text "{AUTHORIZATION_TEXT}"'
    )


@dataclass(frozen=True)
class PhaseFEnvironment:
    """Everything `score` reads from the outside world, injected explicitly."""

    storage: ResearchStorage
    commit: Callable[[], str]
    protocol_reader: Callable[[str], bytes]
    protocol_id: Callable[[], str]
    frozen_prefix: str
    controls_prefix: str
    outcome_loader: Callable[[PhaseFSpec], pd.DataFrame] = field(
        default=_refusing_outcome_loader
    )

    @classmethod
    def real(cls, frozen_prefix: str, controls_prefix: str) -> PhaseFEnvironment:
        import yaml

        from scripts.research import simple_benchmarks as benchmarks

        return cls(
            storage=benchmarks._local_storage(),
            commit=benchmarks._require_clean,
            protocol_reader=ledger.git_protocol_reader,
            protocol_id=lambda: yaml.safe_load(
                (ledger.REPO_ROOT / ledger.PROTOCOL_PATH).read_bytes()
            )["protocol_id"],
            frozen_prefix=frozen_prefix,
            controls_prefix=controls_prefix,
        )


# ------------------------------------------------------------------ declaration
def build_declaration(
    spec: PhaseFSpec,
    frozen: Mapping,
    control_fits: Mapping,
    team: pd.DataFrame,
    games: pd.DataFrame,
) -> dict:
    if len(games) != (sum(spec.games_per_week) if spec.games_per_week else len(games)):
        raise DeclarationError(
            "forecast game count differs from the declared population"
        )
    return {
        "family": FAMILY,
        "arm": ARM,
        "expected_look": EXPECTED_LOOK,
        "spec": spec.to_dict(),
        "frozen_fits_manifest_sha256": frozen["manifest_sha256"],
        "frozen_fit_files": frozen["manifest"]["files"],
        "control": CONTROL,
        "control_fits_manifest_sha256": control_fits["manifest_sha256"],
        "control_fit_files": control_fits["manifest"]["files"],
        "families_without_control": {"stack": NO_CONTROL_LABEL, "b": NO_CONTROL_LABEL},
        "forecast_sha256": forecast_sha256(team, games),
        "forecast_games": int(len(games)),
        "authorization_text_required": AUTHORIZATION_TEXT,
    }


def check_declaration(
    declaration: Mapping,
    spec: PhaseFSpec,
    frozen: Mapping,
    control_fits: Mapping,
    team: pd.DataFrame,
    games: pd.DataFrame,
) -> None:
    if declaration["spec"] != spec.to_dict():
        raise DeclarationError("spec differs from the declaration")
    if declaration["frozen_fits_manifest_sha256"] != frozen["manifest_sha256"]:
        raise DeclarationError("frozen-fit manifest differs from the declaration")
    if declaration["control_fits_manifest_sha256"] != control_fits["manifest_sha256"]:
        raise DeclarationError("control-fit manifest differs from the declaration")
    if declaration["control"] != CONTROL:
        raise DeclarationError("the declared control is not the registered control")
    if declaration["forecast_sha256"] != forecast_sha256(team, games):
        raise DeclarationError("forecasts differ from the declared hash")


# ------------------------------------------------------------------ the one scoring
def run_id(declaration: Mapping) -> str:
    return f"phase-f-{declaration['forecast_sha256'][:12]}"


def _exists(storage: ResearchStorage, key: str) -> bool:
    try:
        storage.output.read(key)
    except FileNotFoundError:
        return False
    return True


def _json(value) -> bytes:
    return fits.canonical_bytes(json.loads(json.dumps(value, default=float)))


def score(
    env: PhaseFEnvironment,
    declaration: Mapping,
    spec: PhaseFSpec,
    team: pd.DataFrame,
    games: pd.DataFrame,
    *,
    text: str,
) -> dict:
    """Score once. Refuses a repeat, a bad authorization and any declaration mismatch."""
    if text != AUTHORIZATION_TEXT:
        raise AuthorizationError(f'score needs the exact text "{AUTHORIZATION_TEXT}"')
    frozen = fits.load_frozen(env.storage, env.frozen_prefix)
    control_fits = controls.load_controls(env.storage, env.controls_prefix)
    check_declaration(declaration, spec, frozen, control_fits, team, games)
    rid = run_id(declaration)
    started, done = (f"{PHASE_F_ROOT}/{rid}/{n}.json" for n in ("started", "scoring"))
    if _exists(env.storage, started) or _exists(env.storage, done):
        raise RepeatEvaluationError(f"{rid} already started or completed its scoring")
    pid = env.protocol_id()
    looks = ledger.read_all(env.storage, pid)
    if any(e["family"] == FAMILY for e in looks):
        raise RepeatEvaluationError(f"{FAMILY} already has a ledger look")
    if len(looks) != EXPECTED_LOOK - 1:
        raise PhaseFError(
            f"expected {EXPECTED_LOOK - 1} earlier looks, found {len(looks)}"
        )
    commit = env.commit()
    env.storage.write(
        key=started,
        data=_json({"run_id": rid, "commit": commit, "declaration": declaration}),
    )  # create-once marker, before the ledger look and before any outcome
    ledger.append(
        env.storage,
        ledger.LedgerEntry(
            run_id=rid,
            commit=commit,
            protocol_hash=sha256(env.protocol_reader(commit)),
            family=FAMILY,
            arm=ARM,
            look_count=EXPECTED_LOOK,
            protocol_id=pid,
            metadata={"declaration_sha256": sha256(_json(declaration))},
        ),
        protocol_reader=env.protocol_reader,
    )
    outcomes = env.outcome_loader(spec)  # first and only outcome access
    result = evaluate(spec, games, outcomes)
    receipt = {
        "run_id": rid,
        "commit": commit,
        "look_count": EXPECTED_LOOK,
        "declaration_sha256": sha256(_json(declaration)),
        "result_sha256": sha256(_json(result)),
        "outcome": result["outcome"]["label"],
    }
    env.storage.write(key=f"{PHASE_F_ROOT}/{rid}/result.json", data=_json(result))
    env.storage.write(key=done, data=_json(receipt))
    return {**receipt, "result": result}


def verify_receipt(env: PhaseFEnvironment, declaration: Mapping) -> dict:
    """Read the completed receipt and its result and check their hashes; no outcome access."""
    rid = run_id(declaration)
    receipt = json.loads(env.storage.output.read(f"{PHASE_F_ROOT}/{rid}/scoring.json"))
    result = env.storage.output.read(f"{PHASE_F_ROOT}/{rid}/result.json")
    if sha256(result) != receipt["result_sha256"]:
        raise PhaseFError("stored result does not match its receipt")
    return receipt
