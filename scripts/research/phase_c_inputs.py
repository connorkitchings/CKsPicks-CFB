"""Frozen Phase C inputs. Load only verified, local development artifacts."""

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab.scoring import block_bootstrap, mde
from scripts.research import f3_possession as f3
from scripts.research import repeatable_signals as signals
from scripts.research import simple_benchmarks as bench
from scripts.research import success_rate_ridge as ridge
from scripts.research.replay_frozen_p3 import _verified_file

F3 = "f3-possession-4d61a107d929"
SOURCE = {
    "team_rows.parquet": "1ecbd46cae14c33b6f3c00d12ce0928aaca4fbeefc7b67a87a4ad14e17a7ab0b",
    "components.parquet": "eeb981d19f84f2db7b6b4d099397e6dc11e168f9008d2fbffb94607bfa1a848b",
    "folds.json": "1f57f7f8ddfd163be60151087e5614ee88d63d04d4b768539de86f8d4340facc",
}
KEYS = ["season", "week", "game_id"]
SCORED = (2022, 2023, 2024, 2025)


def _base(root):
    return bench.load_inputs(root, ridge.load_neutral(bench._local_storage()))


def pins(root):
    refs = [
        *_base(root).refs,
        *ridge.R0_PINS.values(),
        ridge._stage_pin(signals.NEUTRAL_STAGE),
    ]
    refs.extend(ridge._run_pin(F3, key, digest) for key, digest in SOURCE.items())
    for pin in refs:
        _verified_file(root, pin)
    return {pin["path"]: pin["sha256"] for pin in refs}


def load(root):
    def read(key):
        return pd.read_parquet(
            _verified_file(root, ridge._run_pin(F3, key, SOURCE[key]))
        )

    games = _base(root).frame
    forecasts = ridge.read_predictions(root)
    games = games.merge(
        forecasts.drop(columns=list((set(games) & set(forecasts)) - set(KEYS))),
        on=KEYS,
        how="left",
        validate="one_to_one",
    )
    rows = read("team_rows.parquet")
    components = read("components.parquet")
    if not set(rows.season) <= set(ridge.SEASONS) or set(components.season) != set(
        SCORED
    ):
        raise ValueError("Unexpected F3 seasons")
    components = components[components.arm.isin(["a", "r0"])].copy()
    for side in ("home", "away"):
        own = rows[rows.role.eq(side)][KEYS + ["a", "p_a", "r0", "actual", "team"]]
        games = games.merge(
            own.rename(columns={"a": f"a_{side}", "p_a": f"p_a_{side}"}),
            on=KEYS,
            how="left",
            validate="one_to_one",
        )
        matched = games.loc[games.season.ge(2018)]
        if not (
            matched.team.eq(matched[f"{side}_team"]).all()
            and matched.actual.eq(matched[f"{side}_points"]).all()
            and np.allclose(matched.r0, matched[f"ridge_{side}"], atol=1e-9, rtol=0)
        ):
            raise ValueError("F3 and simple benchmark rows differ")
        games = games.drop(columns=["team", "actual", "r0"])
    games.attrs["training_rows"] = rows
    return games, components


def validate(games, components):
    """Reproduce locked look 8 references. No new candidate comparisons."""
    checks = f3.check_components(components, games.attrs["training_rows"])
    scored = games[games.season.isin(SCORED) & games.population.eq("fbs_fbs")].copy()
    scored.attrs.clear()
    if len(scored) != 2998 or len(games) != 8520 or set(checks) != {"r0", "a"}:
        raise ValueError("Phase C population or arms changed")
    if (
        not np.isfinite(
            scored[
                [
                    "ridge_margin",
                    "control_margin",
                    "a_home",
                    "a_away",
                    "p_a_home",
                    "p_a_away",
                    "v5_margin",
                    "p3_margin",
                    "elo_margin",
                ]
            ]
        )
        .all()
        .all()
    ):
        raise ValueError("Incomplete matched benchmark predictions")
    actual = scored.home_points - scored.away_points
    diff = (actual - scored.ridge_margin).abs() - (
        actual - scored.a_home + scored.a_away
    ).abs()
    blocks, index = f3.shared_index(scored)
    se = block_bootstrap(diff.to_numpy(), blocks, index)["se"]
    return {
        "games": len(scored),
        "identities": checks,
        "power": {
            "proxy": "frozen F3-A versus R0 margin MAE",
            "sigma": float(diff.std()),
            "block_se": se,
            "mde": mde(se, len(scored)),
        },
    }


def intervals(games, snapshots):
    """90% predictive half-width from earlier absolute pregame margin residuals.

    R0 is the common historical warm-up. These are outcome intervals, distinct
    from the resampled component uncertainty in snapshots.
    """
    out = games[games.season.isin(SCORED)].copy()
    out.attrs.clear()
    actual = games.home_points - games.away_points
    for arm in ("r0", "a"):
        pred = games.ridge_margin
        if arm == "a":
            pred = pred.where(games.season.lt(2022), games.a_home - games.a_away)
        errors = (actual - pred).abs()
        for year in SCORED:
            prior = errors[
                games.season.ge(2018)
                & games.season.lt(year)
                & games.population.eq("fbs_fbs")
            ]
            if prior.empty or not np.isfinite(prior).all():
                raise ValueError("Missing earlier calibration evidence")
            out.loc[out.season.eq(year), f"margin_halfwidth_{arm}"] = float(
                np.quantile(prior, 0.90, method="higher")
            )
    return out
