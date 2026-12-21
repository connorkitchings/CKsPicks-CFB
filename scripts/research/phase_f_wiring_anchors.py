"""Phase F wiring anchors: do the 2026 input builders reproduce registered 2025 values?

    uv run python -m scripts.research.phase_f_wiring_anchors \\
        --lab-root ~/cfb_ratings_lab_v6 --output PATH

`phase_f_inputs` builds the 2026 R0 team points and the five E2 profile inputs, but was
only exercised on synthetic fixtures for 2026. This module re-runs the same code on 2025,
a season whose values were registered, and requires a zero gap. Only 2015-2025 outcomes
and inputs are read for the anchors; the 2026 sanity check reads pregame input files only
and refuses any outcome column.

R0 anchor. `phase_f_inputs.ridge_state` on 2015-2024 development games, then
`phase_f_inputs.r0_week` for every 2025 week that has registered values, with the 2025
points of Week W and later masked to NaN (exactly what the 2026 path feeds it). The
registered values are `ridge_home/ridge_away` and `r0_home/r0_away` of the arm `r0` rows
of stage `phase-c-abb85afddcc8` (look 10). The stage's `scoring.json` lists every child
with its SHA-256; each child is hashed and compared before any value is read.
Tolerance: `TOL = 1e-9`, the tolerance the registered Phase C check itself uses
(`phase_c_inputs`: `np.allclose(..., atol=1e-9, rtol=0)` between the ridge forecast and
the pinned R0 predictions). The same solver on the same inputs is deterministic, so a
healthy wiring shows exactly 0.0; the report states whether the gap is exact.

E2 anchor. `phase_f_inputs.e2_inputs_for_rows` is hard-wired to 2026 (`HOLDOUT_SEASON`
selects its games, appends 2026 plays after the history seasons and projects raw provider
plays), so it cannot be called for 2025 without double counting 2025 plays. The anchor
therefore reproduces its join through the same registered components, in the same order:
`e2.team_rows` on one week of games, `e2_measurements.build_profiles` at each game's own
kickoff (one week at a time, as the 2026 path does, with the memoized expected-pass fit),
then `e2_measurements.game_row_inputs`. As the 2026 path does for 2026, the 2025 points
are masked to NaN so only play-level scores can enter. The registered values are the
five inputs of `input_frame.parquet` of the measurements stage that look 13 pins
(`e2_synthetic.MEASUREMENTS_PIN`), read through `e2.SelectiveStageReader`, which verifies
the stage manifest and the child against their pins. If a registered artifact is missing
the status is UNRESOLVED with the reason; a hash mismatch is a refusal, never a pass.

2026 sanity check. Per week, over the pregame input files of the Task 5b rebuild
(`phase-f-task5b-inputs-2026-12-20/rebuild-a`, hash-checked against its manifest):
correlation of R0 and of each E2 input with V5 team points, and home/away orientation
checks. Numbers only; nothing is decided here.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import warnings
from collections.abc import Callable, Mapping
from pathlib import Path

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab import e2_layer
from scripts.research import phase_f_inputs as pi

SCHEMA = "phase_f_wiring_anchors_v1"
TOL = 1e-9
SEASON = 2025
RUNS = "output/ratings-lab/v1/runs"
PHASE_C_STAGE = "phase-c-abb85afddcc8"
PHASE_C_RECEIPT = "scoring.json"
INPUTS_2026 = "output/phase-f-task5b-inputs-2026-12-20/rebuild-a"
PASS, FAIL, UNRESOLVED = "PASS", "FAIL", "UNRESOLVED"
R0_COLUMNS = ("ridge_home", "ridge_away", "r0_home", "r0_away")
E2_INPUTS = tuple(e2_layer.INPUTS)


class AnchorRefusalError(RuntimeError):
    """A registered artifact failed hash verification: nothing may be read from it."""


class ArtifactMissingError(RuntimeError):
    """A registered artifact is absent, so the anchor cannot be evaluated."""


# ------------------------------------------------------------------ verified reading
def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_stage(stage_dir: Path, receipt: str = PHASE_C_RECEIPT) -> dict[str, str]:
    """Hash every child a stage receipt lists; return `{file name: sha256}`.

    Raises `ArtifactMissingError` when the receipt or a child is absent and
    `AnchorRefusalError` when a child's SHA-256 differs from the receipt.
    """
    receipt_path = stage_dir / receipt
    if not receipt_path.is_file():
        raise ArtifactMissingError(f"stage receipt missing: {receipt_path}")
    listed = json.loads(receipt_path.read_bytes())["children"]
    out = {receipt: _sha256_file(receipt_path)}
    for child in listed:
        name = str(child["key"]).rsplit("/", 1)[-1]
        path = stage_dir / name
        if not path.is_file():
            raise ArtifactMissingError(f"stage child missing: {path}")
        digest = _sha256_file(path)
        if digest != child["sha256"]:
            raise AnchorRefusalError(f"{path.name} does not match its receipt SHA-256")
        out[name] = digest
    return out


def resolved(build: Callable[[], dict]) -> dict:
    """Run an anchor; a missing registered artifact becomes status UNRESOLVED."""
    try:
        return build()
    except ArtifactMissingError as exc:
        return {"status": UNRESOLVED, "missing": str(exc)}
    except FileNotFoundError as exc:
        return {"status": UNRESOLVED, "missing": f"file not found: {exc.filename}"}


# ------------------------------------------------------------------ gap arithmetic
def gap_report(
    mine: pd.DataFrame,
    registered: pd.DataFrame,
    keys: list[str],
    columns: list[str],
    tol: float = TOL,
) -> dict:
    """Max absolute gap per column over the joined rows; PASS needs full finite coverage.

    Every row of `mine` must find its registered row and both sides must hold the same
    number of rows, otherwise the status is FAIL (a partial join cannot pass).
    """
    joined = mine.merge(
        registered[[*keys, *columns]],
        on=keys,
        how="inner",
        suffixes=("", "__registered"),
        validate="one_to_one",
    )
    gaps: dict[str, float | None] = {}
    finite = True
    for column in columns:
        diff = np.abs(
            joined[column].to_numpy(float)
            - joined[f"{column}__registered"].to_numpy(float)
        )
        finite &= bool(len(diff) and np.isfinite(diff).all())
        gaps[column] = (
            float(np.max(diff)) if len(diff) and np.isfinite(diff).all() else None
        )
    covered = len(joined) == len(mine) == len(registered)
    worst = max((g for g in gaps.values() if g is not None), default=None)
    ok = bool(covered and finite and worst is not None and worst <= tol)
    return {
        "status": PASS if ok else FAIL,
        "rows_mine": int(len(mine)),
        "rows_registered": int(len(registered)),
        "rows_joined": int(len(joined)),
        "max_abs_gap": worst,
        "max_abs_gap_by_column": gaps,
        "exact": bool(ok and worst == 0.0),
        "tolerance": tol,
    }


# ------------------------------------------------------------------ R0 anchor
def r0_gap(
    history: pd.DataFrame,
    registered: pd.DataFrame,
    *,
    season: int = SEASON,
    tol: float = TOL,
) -> dict:
    """R0 for `season` from `phi.ridge_state` (earlier seasons) and `phi.r0_week`.

    `history` holds every development game through `season` (ridge input columns plus
    nothing else is read); `registered` holds one row per registered game with `week`,
    `game_id` and `R0_COLUMNS`.
    """
    state = pi.ridge_state(history[history.season < season].reset_index(drop=True))
    games = history[history.season == season]
    pieces = []
    for week in sorted(registered.week.unique()):
        visible = games.copy()
        visible.loc[visible.week >= week, ["home_points", "away_points"]] = np.nan
        with np.errstate(all="ignore"):
            piece = pi.r0_week(state, visible, int(week), season)
        pieces.append(piece[piece.game_id.isin(registered.game_id)])
    mine = pd.concat(pieces, ignore_index=True)
    mine = mine.assign(
        ridge_home=mine.r0_home, ridge_away=mine.r0_away
    )  # the same R0 against both registered spellings
    report = gap_report(mine, registered, ["season", "game_id"], list(R0_COLUMNS), tol)
    report["weeks"] = [int(w) for w in sorted(registered.week.unique())]
    report["games_per_week"] = {
        str(int(w)): int(n) for w, n in registered.groupby("week").size().items()
    }
    return report


def r0_anchor(lab_root: Path) -> dict:
    from scripts.research import simple_benchmarks as benchmarks
    from scripts.research import success_rate_ridge as ridge

    stage = lab_root / RUNS / PHASE_C_STAGE
    hashes = verify_stage(stage)
    registered = pd.read_parquet(stage / "games.parquet")
    registered = registered[
        (registered.season == SEASON) & (registered.arm == "r0")
    ].reset_index(drop=True)
    storage = benchmarks._local_storage()
    history = benchmarks.load_inputs(lab_root, ridge.load_neutral(storage)).frame
    report = r0_gap(history, registered)
    report.update(
        registered_stage=PHASE_C_STAGE,
        registered_children_sha256=hashes,
        registered_columns=list(R0_COLUMNS),
    )
    return report


# ------------------------------------------------------------------ E2 anchor
def e2_gap(
    registered: pd.DataFrame,
    compute_week: Callable[[int], pd.DataFrame],
    weeks: list[int],
    *,
    season: int = SEASON,
    tol: float = TOL,
) -> dict:
    """Five E2 inputs for `season` by week (`compute_week`) against the registered frame."""
    pieces = [compute_week(week) for week in weeks]
    mine = pd.concat(pieces, ignore_index=True)
    keys = ["season", "game_id", "team"]
    wanted = registered[registered.season == season].reset_index(drop=True)
    report = gap_report(mine, wanted, keys, list(E2_INPUTS), tol)
    report["weeks"] = [int(w) for w in weeks]
    return report


def _e2_week_computer(root: Path) -> tuple[Callable[[int], pd.DataFrame], list[int]]:
    """The 2026 join of `phi.e2_inputs_for_rows`, pointed at registered 2025 data."""
    from cks_picks_cfb.ratings_lab import e2_measurements as e2m
    from scripts.research import e2_feasibility as e2

    env = e2.Environment.real(root)
    games = env.schedule_loader(root, env.reader())
    games = games[games.season.isin(e2.SEASONS_ALL)].copy()
    games["kickoff_utc"] = pd.to_datetime(games.kickoff_utc, utc=True)
    games[["home_points", "away_points"]] = np.nan  # the 2026 path passes NaN points
    plays = pd.concat(
        [env.play_loader(root, s)[0] for s in e2.SEASONS_ALL], ignore_index=True
    )
    weeks = sorted(int(w) for w in games[games.season == SEASON].week.unique())

    def compute(week: int) -> pd.DataFrame:
        team_rows = e2.team_rows(games[(games.season == SEASON) & (games.week == week)])
        cutoffs = team_rows[["season", "week", "kickoff_utc"]].drop_duplicates()
        with np.errstate(all="ignore"), pi._memoized_expected_pass():
            result = e2m.build_profiles(
                plays,
                games,
                cutoffs=cutoffs,
                seasons=e2.SEASONS_ALL,
                **e2.BUILD_MINIMUMS,
            )
        x = e2m.game_row_inputs(result.profiles, team_rows)
        return x[["season", "game_id", "team", *E2_INPUTS]]

    return compute, weeks


def e2_anchor(lab_root: Path) -> dict:
    from scripts.research import e2_feasibility as e2
    from scripts.research import e2_synthetic as syn

    pin = syn.MEASUREMENTS_PIN
    try:
        raw = e2.Environment.real(lab_root).reader().child(pin, "input_frame.parquet")
    except FileNotFoundError as exc:
        raise ArtifactMissingError(f"{pin.key}: {exc}") from exc
    registered = pd.read_parquet(io.BytesIO(raw))
    compute, weeks = _e2_week_computer(lab_root)
    weeks = sorted(set(weeks) & set(_registered_weeks(lab_root, registered)))
    report = e2_gap(registered, compute, weeks)
    report.update(
        registered_stage=pin.key,
        registered_stage_sha256=pin.sha256,
        registered_child="input_frame.parquet",
        registered_child_sha256=hashlib.sha256(raw).hexdigest(),
        why_not_e2_inputs_for_rows=(
            "e2_inputs_for_rows selects HOLDOUT_SEASON=2026 games and appends 2026 plays "
            "after the history seasons; for 2025 that would double count 2025 plays. The "
            "same registered components are called in the same order."
        ),
    )
    return report


def _registered_weeks(lab_root: Path, registered: pd.DataFrame) -> list[int]:
    """Weeks of 2025 that hold registered rows (the frame itself carries no week)."""
    from scripts.research import e2_feasibility as e2

    env = e2.Environment.real(lab_root)
    games = env.schedule_loader(lab_root, env.reader())
    keys = registered.loc[registered.season == SEASON, ["season", "game_id"]]
    weeks = games.merge(keys, on=["season", "game_id"]).week
    return sorted(int(w) for w in weeks.unique())


# ------------------------------------------------------------------ 2026 sanity check
def _safe(value) -> float | None:
    value = float(value)
    return value if np.isfinite(value) else None


def _corr(a: pd.Series, b: pd.Series) -> dict:
    ok = a.notna() & b.notna()
    n = int(ok.sum())
    if n < 3 or a[ok].nunique() < 2 or b[ok].nunique() < 2:
        return {"n": n, "corr": None, "sign": None}
    r = float(np.corrcoef(a[ok], b[ok])[0, 1])
    return {"n": n, "corr": _safe(r), "sign": int(np.sign(r))}


def sanity_week(frame: pd.DataFrame) -> dict:
    """Correlation and orientation numbers for one week of 2026 pregame inputs."""
    pi.check_outcome_free(frame)
    out = {
        "team_rows": int(len(frame)),
        "games": int(frame.game_id.nunique()),
        "corr_with_v5": {
            name: _corr(frame[name], frame.v5) for name in ("r0", *E2_INPUTS)
        },
    }
    home = frame[frame.is_home.astype(bool)].set_index("game_id")
    away = frame[~frame.is_home.astype(bool)].set_index("game_id")
    both = home.index.intersection(away.index)
    home, away = home.loc[both], away.loc[both]
    v5_margin = home.v5 - away.v5
    r0_margin = home.r0 - away.r0
    agree = np.sign(v5_margin) == np.sign(r0_margin)
    out["orientation"] = {
        "games_with_one_home_and_one_away_row": int(len(both)),
        "games_with_other_row_counts": int(frame.game_id.nunique() - len(both)),
        "opponent_swapped": bool(
            (home.team == away.opponent).all() and (home.opponent == away.team).all()
        ),
        "mean_v5_margin_home_minus_away": _safe(v5_margin.mean()),
        "mean_r0_margin_home_minus_away": _safe(r0_margin.mean()),
        "share_home_v5_margin_positive": _safe((v5_margin > 0).mean()),
        "share_home_r0_margin_positive": _safe((r0_margin > 0).mean()),
        "margin_corr_r0_v5": _corr(r0_margin, v5_margin),
        "share_margin_sign_agrees_r0_v5": _safe(agree.mean()),
    }
    return out


def inputs_2026(lab_root: Path) -> dict:
    directory = lab_root / INPUTS_2026
    manifest_path = directory / "manifest.json"
    if not manifest_path.is_file():
        raise ArtifactMissingError(f"inputs manifest missing: {manifest_path}")
    manifest = json.loads(manifest_path.read_bytes())
    weeks: dict[str, dict] = {}
    for name, digest in sorted(manifest["files"].items()):
        if not name.startswith("inputs_week"):
            continue
        path = directory / name
        if not path.is_file():
            raise ArtifactMissingError(f"input file missing: {path}")
        if _sha256_file(path) != digest:
            raise AnchorRefusalError(f"{name} does not match the manifest SHA-256")
        weeks[str(int(name[len("inputs_week") : -len(".parquet")]))] = sanity_week(
            pd.read_parquet(path)
        )
    return {
        "source": INPUTS_2026,
        "manifest_sha256": _sha256_file(manifest_path),
        "outcome_columns_forbidden": sorted(pi.OUTCOME_COLUMN_NAMES),
        "weeks": weeks,
    }


# ------------------------------------------------------------------ CLI
def run(lab_root: Path) -> dict:
    os.environ["CFB_LAB_LOCAL_ROOT"] = str(lab_root)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return {
            "schema": SCHEMA,
            "season_anchored": SEASON,
            "r0_anchor": resolved(lambda: r0_anchor(lab_root)),
            "e2_anchor": resolved(lambda: e2_anchor(lab_root)),
            "sanity_2026": resolved(lambda: inputs_2026(lab_root)),
        }


def canonical(value: Mapping) -> bytes:
    return json.dumps(value, sort_keys=True, indent=1, allow_nan=False).encode() + b"\n"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--lab-root", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    data = canonical(run(Path(args.lab_root).expanduser()))
    Path(args.output).write_bytes(data)
    print(f"{args.output} sha256={hashlib.sha256(data).hexdigest()}")


if __name__ == "__main__":
    main()
