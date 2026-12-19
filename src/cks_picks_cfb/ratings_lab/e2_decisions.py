"""E2 feasibility decision rules (contract sections 4 and 9). Pure, no I/O.

REAL_STAGE_FORBIDDEN: this module computes errors, gains and losses from outcomes.
It must NEVER be called on real 2022+ outcomes under the feasibility contract; it
is used by the synthetic study (and by tests) only.

Public API
----------
gains(reference_abs_err, challenger_abs_err, game_weights) -> float
    Game-weighted mean of reference loss minus challenger loss (positive favors
    the challenger). `game_weights` is per row; `row_game_weights` gives 1 / (rows
    in the row's game) so every game counts once.
classify(lower, upper, delta) -> "Above" | "Below" | "Unresolved"
    Above: L > delta. Below: R < delta. Unresolved otherwise (a partition).
interaction_disposition(s_int, cls, u, failed) -> str        (section 9 grid)
additive_label(s_add, cls) -> str                            (section 9 additive grid)
evaluate(table, predictions, placebos, *, index=None, blocks=None, delta=0.03,
         integrity=None, v5=None, resamples=2000, seed=DEFAULT_SEED,
         with_spa_mcs=False) -> Evaluation

evaluate inputs
    table: DataFrame with season, week, game_id, is_home, actual (outcome array is
        an input; optional home_team/away_team enable the dyadic interval).
    predictions: arm -> per-row prediction for "blend", "add", "int"
        (an arm named in `integrity` may be omitted).
    placebos: {"int_plc": (m, rows), "add_plc": (m, rows)} predictions.
    index: ONE shared scoring.BlockIndex used for every comparison; built from
        `blocks` (per-game labels in sorted game_id order; default season*100+week)
        when None.
    integrity: names of failed integrity items (Mapping or iterable): any of
        INVALID_ITEMS (invalid evaluation, no disposition) or "add", "int",
        "int_plc", "add_plc", "v5".
    v5: optional per-row V5 prediction, used only for the also-reported MCS.
    with_spa_mcs: also report SPA (benchmark blend; add, int) and MCS (0.10).

Evaluation.to_dict() is JSON-serialisable. p-values come from
`predictive_distributions.bootstrap_pvalue` (null-centred, add-one, doubled) over
the block-bootstrap replicates; Holm (`holm_adjust`) is over the FIXED family
{H_int, H_add}, an unavailable statistic entering with p = 1.
Game-level and dyadic intervals are reported, never decisive.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab.multiple_comparisons import mcs, spa
from cks_picks_cfb.ratings_lab.predictive_distributions import (
    bootstrap_pvalue,
    holm_adjust,
)
from cks_picks_cfb.ratings_lab.scoring import (
    DEFAULT_SEED,
    Z_95,
    BlockIndex,
    block_bootstrap,
    block_index_matrix,
    dyadic_team_se,
)

REAL_STAGE_FORBIDDEN = True
DELTA = 0.03
ALPHA = 0.05
SEASON_TOLERANCE = 0.10
EARLY_WEEK_MAX = 4
FAMILY = ("H_int", "H_add")
STABILITY_METRICS = ("team", "margin", "total")
INVALID_ITEMS = frozenset(
    {
        "blend_rows",
        "outcomes",
        "earlier_residuals",
        "measurement_inputs",
        "expected_pass_models",
        "adjuster",
        "fold_verification",
        "leakage_test",
        "index_matrix",
        "reproduction",
    }
)
ARM_FAILURES = frozenset({"add", "int", "int_plc", "add_plc", "v5"})


# ------------------------------------------------------------ pure rules
def row_game_weights(game_id) -> np.ndarray:
    """Per-row weight 1 / (rows in the game): each game counts once."""
    _, inv, counts = np.unique(
        np.asarray(game_id), return_inverse=True, return_counts=True
    )
    return 1.0 / counts[inv]


def gains(reference_abs_err, challenger_abs_err, game_weights) -> float:
    """Game-weighted mean of reference loss - challenger loss (positive = better)."""
    diff = np.asarray(reference_abs_err, float) - np.asarray(challenger_abs_err, float)
    return float(np.average(diff, weights=np.asarray(game_weights, float)))


def classify(lower: float, upper: float, delta: float = DELTA) -> str:
    if lower > delta:
        return "Above"
    if upper < delta:
        return "Below"
    return "Unresolved"


def interaction_disposition(
    s_int: bool, cls: str, u: bool, failed: Iterable[str] = ()
) -> str:
    """Section 9 grid. `cls` may be 'unavailable' (only reachable when S_int is false)."""
    if s_int:
        if cls == "Above":
            return (
                "Interaction supported above delta and useful over the blend (research-only)"
                if u
                else "Incremental interaction evidence above delta. "
                "Not a forecasting improvement over the blend"
            )
        if cls == "Unresolved":
            return (
                "Supported above zero, magnitude unresolved; improves the blend"
                if u
                else "Supported above zero, magnitude unresolved; does not improve the blend"
            )
        if cls == "Below":
            return "Detected but below delta: practically negligible"
        raise ValueError(f"S_int true with class {cls!r}")
    if cls == "Below":
        return "Close: a practically meaningful interaction is ruled out this cycle"
    return f"Inconclusive: defer (failed: {', '.join(failed)})"


def additive_label(s_add: bool, cls: str) -> str:
    if s_add:
        return {
            "Above": "supported above delta",
            "Unresolved": "supported, unresolved",
            "Below": "supported, below delta",
        }[cls]
    return "ruled out" if cls == "Below" else "inconclusive"


# ------------------------------------------------------------ game structure
@dataclass(frozen=True)
class _Games:
    inv: np.ndarray  # row -> game position (sorted game_id order)
    home: np.ndarray  # row index of each game's home row
    away: np.ndarray
    season: np.ndarray
    week: np.ndarray
    weights: np.ndarray  # per-row 1 / rows-in-game
    ids: np.ndarray

    @property
    def n(self) -> int:
        return len(self.ids)


def _games(table: pd.DataFrame) -> _Games:
    ids, inv, counts = np.unique(
        table["game_id"].to_numpy(), return_inverse=True, return_counts=True
    )
    is_home = table["is_home"].to_numpy(bool)
    if (
        not (counts == 2).all()
        or not (np.bincount(inv, weights=is_home, minlength=len(ids)) == 1).all()
    ):
        raise ValueError("table needs exactly one home and one away row per game")
    rows = np.arange(len(table))
    home = np.empty(len(ids), int)
    away = np.empty(len(ids), int)
    home[inv[is_home]] = rows[is_home]
    away[inv[~is_home]] = rows[~is_home]
    season = table["season"].to_numpy()[home]
    week = table["week"].to_numpy()[home]
    if not (
        (season == table["season"].to_numpy()[away])
        & (week == table["week"].to_numpy()[away])
    ).all():
        raise ValueError("both rows of a game need the same season and week")
    return _Games(
        inv, home, away, season, week, row_game_weights(table["game_id"]), ids
    )


def _game_mean(games: _Games, per_row: np.ndarray) -> np.ndarray:
    return np.bincount(games.inv, weights=per_row) / 2.0


def _metrics(games: _Games, actual: np.ndarray, pred: np.ndarray) -> dict:
    h, a = games.home, games.away
    return {
        "team": _game_mean(games, np.abs(actual - pred)),
        "margin": np.abs((actual[h] - actual[a]) - (pred[h] - pred[a])),
        "total": np.abs((actual[h] + actual[a]) - (pred[h] + pred[a])),
    }


def _placebo_metrics(games: _Games, actual: np.ndarray, plc) -> dict:
    plc = np.asarray(plc, float)
    if plc.ndim != 2 or plc.shape[1] != len(actual):
        raise ValueError("placebo predictions must be (m, rows)")
    return {"team": _game_mean(games, np.abs(actual - plc).mean(axis=0))}


# ------------------------------------------------------------ comparison
def _unavailable() -> dict:
    return {"available": False, "reason": "unavailable", "p": 1.0}


def _stability(games: _Games, ref: dict, chal: dict) -> dict:
    """No season worse than 0.10 and pooled weeks <= 4 not worse, per metric."""
    per_metric = {}
    for name in STABILITY_METRICS:
        d = ref[name] - chal[name]
        season_gain = {
            int(s): float(d[games.season == s].mean()) for s in np.unique(games.season)
        }
        early = games.week <= EARLY_WEEK_MAX
        early_gain = float(d[early].mean()) if early.any() else float("nan")
        per_metric[name] = {
            "season_gain": season_gain,
            "early_weeks_gain": early_gain,
            "passed": bool(
                all(g >= -SEASON_TOLERANCE for g in season_gain.values())
                and early_gain >= 0
            ),
        }
    return {
        "metrics": per_metric,
        "passed": all(m["passed"] for m in per_metric.values()),
    }


def _compare(
    games: _Games,
    blocks,
    index: BlockIndex,
    ref: dict,
    chal: dict,
    *,
    stability: bool,
    teams,
) -> dict:
    d = ref["team"] - chal["team"]
    boot = block_bootstrap(d, blocks, index)
    g = float(d.mean())
    n = len(d)
    se = float(d.std(ddof=1) / np.sqrt(n))
    out = {
        "available": True,
        "gain": g,
        "ci95": boot["ci95"],
        "p": bootstrap_pvalue(g, boot["replicates"]),
        "game_level_ci95": [g - Z_95 * se, g + Z_95 * se],
    }
    if teams is not None:
        out["dyadic_ci95"] = dyadic_team_se(d, *teams)["ci95"]
    if stability:
        out["stability"] = _stability(games, ref, chal)
    return out


# ------------------------------------------------------------ evaluation
@dataclass(frozen=True)
class Evaluation:
    status: str  # "ok" | "invalid_evaluation"
    integrity_failures: list[str]
    comparisons: dict = field(default_factory=dict)
    holm: dict = field(default_factory=dict)
    support: dict = field(default_factory=dict)
    classes: dict = field(default_factory=dict)
    interaction_disposition: str | None = None
    additive_label: str | None = None
    record: str | None = None
    also_reported: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def _failures(integrity) -> set[str]:
    failed = set(integrity or ())
    unknown = failed - INVALID_ITEMS - ARM_FAILURES
    if unknown:
        raise ValueError(f"unknown integrity items: {sorted(unknown)}")
    return failed


def evaluate(
    table: pd.DataFrame,
    predictions: Mapping[str, np.ndarray],
    placebos: Mapping[str, np.ndarray],
    *,
    index: BlockIndex | None = None,
    blocks=None,
    delta: float = DELTA,
    integrity=None,
    v5=None,
    resamples: int = 2000,
    seed: int = DEFAULT_SEED,
    with_spa_mcs: bool = False,
) -> Evaluation:
    failed = _failures(integrity)
    invalid = sorted(failed & INVALID_ITEMS)
    if invalid:
        return Evaluation(
            status="invalid_evaluation", integrity_failures=sorted(failed)
        )

    games = _games(table)
    actual = table["actual"].to_numpy(float)
    if blocks is None:
        blocks = games.season * 100 + games.week
    blocks = np.asarray(blocks)
    if index is None:
        index = block_index_matrix(blocks, resamples, seed)
    teams = (
        (
            table["home_team"].to_numpy()[games.home],
            table["away_team"].to_numpy()[games.home],
        )
        if {"home_team", "away_team"} <= set(table.columns)
        else None
    )

    m = {}
    for arm in ("blend", "add", "int"):
        if arm not in failed or arm == "blend":
            m[arm] = _metrics(games, actual, np.asarray(predictions[arm], float))
    plc = {}
    for key in ("int_plc", "add_plc"):
        if key not in failed:
            plc[key] = _placebo_metrics(games, actual, placebos[key])

    def compare(ref, chal, stability=True):
        return _compare(
            games, blocks, index, ref, chal, stability=stability, teams=teams
        )

    cmp_ = {
        "H_int": compare(m["add"], m["int"])
        if "add" in m and "int" in m
        else _unavailable(),
        "H_add": compare(m["blend"], m["add"]) if "add" in m else _unavailable(),
        "U": compare(m["blend"], m["int"]) if "int" in m else _unavailable(),
        "int_placebo": (
            compare(plc["int_plc"], m["int"], stability=False)
            if "int_plc" in plc and "int" in m
            else _unavailable()
        ),
        "add_placebo": (
            compare(plc["add_plc"], m["add"], stability=False)
            if "add_plc" in plc and "add" in m
            else _unavailable()
        ),
    }

    holm = holm_adjust({k: cmp_[k]["p"] for k in FAMILY})

    def conditions(main: str, placebo: str) -> dict:
        """Per-condition True | False | None (unavailable) for a support claim."""
        c, pc = cmp_[main], cmp_[placebo]
        return {
            "lower_bound": None if not c["available"] else c["ci95"][0] > 0,
            "holm": None if not c["available"] else holm[main] < ALPHA,
            "placebo": None if not pc["available"] else pc["ci95"][0] > 0,
            "stability": None if not c["available"] else c["stability"]["passed"],
        }

    def supported(cond: dict) -> bool:
        return all(v is True for v in cond.values())

    def failed_names(cond: dict) -> list[str]:
        names = ["unavailable"] if any(v is None for v in cond.values()) else []
        return names + [k for k, v in cond.items() if v is False]

    def klass(name: str) -> str:
        c = cmp_[name]
        return classify(*c["ci95"], delta) if c["available"] else "unavailable"

    c_int, c_add = (
        conditions("H_int", "int_placebo"),
        conditions("H_add", "add_placebo"),
    )
    s_int, s_add = supported(c_int), supported(c_add)
    # S_int also requires the reference (add) to exist; H_int unavailability covers it.
    u = bool(
        cmp_["U"]["available"]
        and cmp_["U"]["ci95"][0] > 0
        and cmp_["U"]["stability"]["passed"]
    )
    cls_int, cls_add = klass("H_int"), klass("H_add")

    disposition = interaction_disposition(s_int, cls_int, u, failed_names(c_int))
    label = (
        additive_label(s_add, cls_add) if cmp_["H_add"]["available"] else "unavailable"
    )
    record = (
        "additive-only improvement; no interaction claim"
        if s_add and not s_int
        else None
    )

    also = {}
    if with_spa_mcs:
        loss = {k: v["team"] for k, v in m.items()}
        if "blend" in loss and len(loss) > 1:
            also["spa"] = spa(
                loss["blend"],
                {k: loss[k] for k in ("add", "int") if k in loss},
                blocks,
                index,
            )
        mcs_losses = dict(loss)
        if v5 is not None and "v5" not in failed:
            mcs_losses = {
                "v5": _metrics(games, actual, np.asarray(v5, float))["team"],
                **mcs_losses,
            }
        if len(mcs_losses) > 1:
            also["mcs"] = mcs(mcs_losses, blocks, index, alpha=0.10)

    return Evaluation(
        status="ok",
        integrity_failures=sorted(failed),
        comparisons=cmp_,
        holm=holm,
        support={
            "S_int": s_int,
            "S_add": s_add,
            "U": u,
            "S_int_conditions": c_int,
            "S_add_conditions": c_add,
        },
        classes={"H_int": cls_int, "H_add": cls_add, "U": klass("U")},
        interaction_disposition=disposition,
        additive_label=label,
        record=record,
        also_reported=also,
    )
