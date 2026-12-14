"""Verify the Step 4C Operational V5 total baseline on the pinned offline mirror."""

from __future__ import annotations

import hashlib
import json
import os
import platform
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from cks_picks_cfb.forecast.heads import FEATURES, _fit_one
from cks_picks_cfb.preseason_features import canonical_team
from scripts.research.replay_frozen_p3 import REFERENCE, SEASONS, _tier, _verified_file

HEADLINE = (2022, 2023, 2024, 2025)
KEYS = ["season", "week", "game_id"]
C4 = {
    "path": "scripts/step4-2026-11-15/c4.py",
    "sha256": "42231e6364c849a39d6bdc0af74e902d379ff6804d9f333c975561be077279ba",
}


def read_frame(
    path: Path, columns: list[str], seasons: tuple[int, ...]
) -> pd.DataFrame:
    """Refuse unsafe season bounds before decoding rows, then verify the full set."""
    source = pq.ParquetFile(path)
    column = source.schema.names.index("season")
    for i in range(source.num_row_groups):
        stats = source.metadata.row_group(i).column(column).statistics
        if (
            stats is None
            or not stats.has_min_max
            or stats.null_count != 0
            or stats.min < min(seasons)
            or stats.max > max(seasons)
        ):
            raise ValueError(f"Unsafe or missing season bounds in {path.name}")
    # The first read projects only the season column. Reject any interior gap
    # (especially 2020) before decoding labels, features or historical forecasts.
    if set(
        source.read(columns=["season"]).column("season").unique().to_pylist()
    ) != set(seasons):
        raise ValueError(f"Season partition mismatch in {path.name}")
    frame = source.read(columns=columns).to_pandas()
    if set(frame.season) != set(seasons) or frame[columns].isna().any().any():
        raise ValueError(
            f"Unexpected seasons or missing required values in {path.name}"
        )
    return frame


@dataclass(frozen=True)
class Baseline:
    """The verified fitting frame, the pinned refs and the stored V5 forecasts."""

    frame: pd.DataFrame
    refs: list[dict]
    predictions: Path


def load_baseline_frame(root: Path) -> Baseline:
    manifest = json.loads(REFERENCE.read_text())
    inputs = manifest["inputs"]
    refs = [
        inputs["features"],
        inputs["ratings"],
        inputs["postseason"],
        *inputs["teams"].values(),
        manifest["independent_baseline"],
        C4,
        *(
            s
            for s in manifest["original_script_bundle"]
            if Path(s["path"]).name in {"b5.py", "b4.py"}
        ),
    ]
    paths = {ref["path"]: _verified_file(root, ref) for ref in refs}
    frame = read_frame(
        paths[inputs["features"]["path"]],
        KEYS
        + [
            "home_team",
            "away_team",
            "actual_total",
            "actual_margin",
            "home_points",
            "away_points",
            "offset_total",
            "offset_margin",
            "home_host",
            "venue_unknown",
        ],
        SEASONS,
    )
    postseason = json.loads(paths[inputs["postseason"]["path"]].read_text())
    if any(season not in SEASONS for season, _ in postseason):
        raise ValueError("Unexpected season in postseason exclusion list")
    frame = frame.loc[
        ~pd.MultiIndex.from_frame(frame[["season", "game_id"]]).isin(
            [tuple(key) for key in postseason]
        )
    ].copy()
    states = read_frame(
        paths[inputs["ratings"]["path"]],
        KEYS + ["candidate_id", "team", "role", "mean"],
        SEASONS,
    )
    if set(states.candidate_id) != {"v5_game_adjusted_at_cutoff_v1"}:
        raise ValueError("Unexpected rating-state identity")

    tiers = {}
    for season in SEASONS:
        records = json.loads(paths[inputs["teams"][str(season)]["path"]].read_text())
        for record in records:
            team = canonical_team(record["school"])
            tiers.setdefault((season, team), _tier(team, record, season))
    for side in ("home", "away"):
        side_team = f"{side}_team"
        for role in ("offense", "defense"):
            selected = states.loc[states.role.eq(role), KEYS + ["team", "mean"]]
            frame = frame.merge(
                selected.rename(columns={"team": side_team, "mean": f"{side}_{role}"}),
                on=KEYS + [side_team],
                how="left",
                validate="one_to_one",
            )
        frame[f"{side}_fbs"] = [
            tiers.get((s, t), "FCS/other") != "FCS/other"
            for s, t in zip(frame.season, frame[side_team])
        ]
    if frame[list(FEATURES)].isna().any().any() or len(frame) != 8520:
        raise ValueError("Incomplete baseline frame")
    if not (
        frame.home_points.add(frame.away_points).eq(frame.actual_total).all()
        and frame.home_points.sub(frame.away_points).eq(frame.actual_margin).all()
    ):
        raise ValueError("Team points disagree with the game total or margin")
    return Baseline(frame, refs, paths[manifest["independent_baseline"]["path"]])


def verify(root: Path) -> dict:
    baseline = load_baseline_frame(root)
    frame, refs = baseline.frame, baseline.refs
    forecasts = []
    for season in HEADLINE:
        train = frame.loc[frame.season.lt(season)]
        test = frame.loc[frame.season.eq(season)]
        signal, _ = _fit_one(
            train, test, target="total", alpha=10.0, floor=1e-6, features=FEATURES
        )
        forecasts.append(
            test[KEYS].assign(
                replay=signal + test.offset_total.to_numpy(float),
                fbs_fbs=test.home_fbs & test.away_fbs,
            )
        )
    stored = read_frame(
        baseline.predictions,
        KEYS + ["target", "prediction"],
        HEADLINE,
    )
    paired = pd.concat(forecasts).merge(
        stored.loc[stored.target.eq("total")],
        on=KEYS,
        how="outer",
        validate="one_to_one",
        indicator=True,
    )
    if (
        not paired._merge.eq("both").all()
        or len(paired) != 3483
        or paired.fbs_fbs.sum() != 2998
    ):
        raise ValueError("Baseline game-key or population mismatch")
    differences = (paired.replay - paired.prediction).abs().to_numpy(float)
    if not np.isfinite(differences).all():
        raise ValueError("Nonfinite replay or stored total")
    maximum = float(differences.max())
    return {
        "passed": maximum <= 1e-9,
        "max_absolute_difference": maximum,
        "exact_zero": maximum == 0.0,
        "games": len(paired),
        "fbs_fbs": int(paired.fbs_fbs.sum()),
        "reference_sha256": hashlib.sha256(REFERENCE.read_bytes()).hexdigest(),
        "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "input_and_recipe_sha256": {ref["path"]: ref["sha256"] for ref in refs},
        "feature_and_state_seasons": SEASONS,
        "reference_seasons": HEADLINE,
        "python": platform.python_version(),
        "libraries": {
            pkg: version(pkg)
            for pkg in ("numpy", "pandas", "pyarrow", "scipy", "scikit-learn")
        },
    }


if __name__ == "__main__":
    result = verify(Path(os.environ["CFB_LAB_LOCAL_ROOT"]).expanduser())
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["passed"] else 1)
