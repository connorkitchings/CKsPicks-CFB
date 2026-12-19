"""E2 feasibility `history` command: earlier-fold verification and leakage receipts.

Contract: docs/plans/2026-12-19/e2-feasibility-contract.md, section 2 (loader
boundary), section 5, section 12 items 10-11, sections 13 and 14.

Part 1, outcome-isolated recomputation. The stored Phase D history forecasts (F3-A and
the F3-A/V5 blend of the 2018, 2019 and 2021 folds) are rebuilt from pinned inputs
that never contain a 2022+ score, and compared with the stored values to <= 1e-9.
Training targets (2015-2019, 2021 points) enter only through `load_training_targets`;
the stored forecasts are read only through the selective stage reader. Every scored
frame is asserted free of any season >= 2022 (`max_season_seen_in_scored_frames`).

Part 2, outcome-free leakage receipts on the `e2_measurements` and `e2_layer`
modules: poisoning of target-game plays, scores and later games or seasons, the 2020
exclusion, and the temporal integrity of `M_u`, `k_S`, `lambda_S` and the fold
parameters. Receipts take already-built clean results as arguments and rebuild only
the poisoned side (see `profile_poison_receipt` for why that is sufficient).

Reused functions and how each handles scores (the table of the audit)
---------------------------------------------------------------------
| Function                                  | Score handling                | Use here          |
|-------------------------------------------|-------------------------------|-------------------|
| `success_rate_ridge.load_games`           | reads 2015-2025 points, asserts| replaced by       |
|                                           | 2022-2025 counts              | `history_games`   |
| `simple_benchmarks.load_inputs`           | reads 2015-2025 points        | local equivalent  |
|                                           | (`read_frame`, all seasons)   | inside            |
|                                           |                               | `history_games`   |
| `f3_possession.assemble`                  | `ridge.load_games` + plays of | replaced by       |
|                                           | 2015-2025                     | `history_values`  |
| `repeatable_signals.silver_refs`          | metadata only, 2022+ skipped  | used              |
| `repeatable_signals.read_mirrored`        | play scores of ONE season;    | used, seasons     |
|                                           | called for 2015-2021 only     | <= 2021 only      |
| `repeatable_signals.read_screen_rows`     | pyarrow filter season<=2021   | used              |
|                                           | before conversion             |                   |
| `repeatable_signals.season_team_games`,   | in-memory, only the games and | used on filtered  |
| `unit_values`                             | plays handed in               | frames            |
| `phase_e_distributions.historical_`       | in-memory R0 replay (walk-    | used on filtered  |
| `generator` (= `replay_history_r0`,       | forward over seasons <= 2021),| frames            |
| `weekly_terms`, `term_rows`,              | F3-A folds, blend             |                   |
| `fit_fold`, `forecast_fold`)              |                               |                   |
| `phase_d_selection._read(early)`          | whole early file (2018, 2019, | replaced by       |
|                                           | 2021 only) with scores        | column projection |
| `e2_feasibility.load_training_targets`    | pyarrow filter on 2015-2019,  | the ONLY source   |
|                                           | 2021 before Python            | of points         |
| `e2_feasibility.load_history`             | no scores; selective reader   | used              |

Receipt keys avoid the Phase E and E2 metric tokens (see `assert_e2_guard`).
"""

from __future__ import annotations

import io
import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from cks_picks_cfb.preseason_features import canonical_team
from cks_picks_cfb.ratings_lab import e2_layer as layer
from cks_picks_cfb.ratings_lab import e2_measurements as e2m
from cks_picks_cfb.ratings_lab.artifacts import sha256
from scripts.research import e2_feasibility as e2f
from scripts.research import phase_d_selection as d
from scripts.research import phase_e_distributions as pe
from scripts.research import repeatable_signals as signals
from scripts.research import simple_benchmark_models as models
from scripts.research import simple_benchmarks as benchmarks
from scripts.research.pooled_team_score_totals import population as population_of
from scripts.research.replay_frozen_p3 import REFERENCE, _tier, _verified_file

# ------------------------------------------------------------------ constants
EARLY_SEASONS = e2f.SEASONS_TARGET_ALLOWED  # 2015-2019, 2021
FOLD_SEASONS = e2f.SEASONS_TRAIN  # 2018, 2019, 2021
FIRST_REFUSED_SEASON = e2f.FIRST_HEADLINE  # 2022
TOLERANCE = pe.TOL  # 1e-9
KEYS = list(d.KEYS)  # season, week, game_id
STORED_COLUMNS = (
    "f3a_home",
    "f3a_away",
    "v5_home",
    "v5_away",
    "blend_f3a_v5_home",
    "blend_f3a_v5_away",
)
VERIFY_RECEIPT_SHA256 = e2f.VERIFY_HISTORY_PIN.child_sha256["receipt.json"]
EARLY_COLUMNS = [*KEYS, "v5_home", "v5_away", "ridge_home", "ridge_away"]
POISON_SEED = 20261219
LEAKAGE_TARGETS = (*pe.SMOKE_WEEKS, (2022, 8), (2022, 1))  # (season, week)
EXPECTED_PASS_SEASONS = (2018, 2019, 2021, 2022)
FUTURE_SEASONS = 1  # later seasons kept (poisoned) in each rebuilt frame
AVAILABILITY = e2m.AVAILABILITY_DELAY
SCRAMBLED_COLUMNS = (
    "quarter",
    "down",
    "distance",
    "yards_to_goal",
    "yards_gained",
    "dropback",
    "rush_attempt",
    "play_type",
    "sack_text",
    "scramble_text",
    "neutral",
    "diff_clip",
    "is_pass",
    "is_rush",
    "ambiguous",
    "success",
    "x20",
)


class OutcomeIsolationError(ValueError):
    """A frame holds a season (>= 2022) whose outcomes may never be read."""


class OutOfFoldError(ValueError):
    """A stored forecast row was fitted on its own or a later season."""


class HistoryMismatchError(ValueError):
    """The stored history and the recomputation do not describe the same rows."""


# ------------------------------------------------------------------ guards
def assert_no_later_seasons(frame: pd.DataFrame, label: str) -> int:
    """The newest season in `frame`; refuses any season >= 2022 and empty frames."""
    if frame.empty:
        raise OutcomeIsolationError(f"{label}: empty frame")
    seasons = {int(s) for s in frame["season"].unique()}
    if later := sorted(s for s in seasons if s >= FIRST_REFUSED_SEASON):
        raise OutcomeIsolationError(f"{label}: seasons {later} are not readable")
    return max(seasons)


def check_out_of_fold(stored: pd.DataFrame) -> dict:
    """Every stored forecast row was fitted on strictly earlier seasons only.

    Raises `OutOfFoldError` on any violation (a stop condition, never a flag).
    """
    training = stored["training_seasons"].map(
        lambda text: tuple(int(s) for s in str(text).split(","))
    )
    season = stored["season"].astype(int)
    trained_later = training.map(max) >= season
    fit_through = stored["fit_through_season"].astype(int) >= season
    wrong_fold = stored["fold"].astype(int) != season
    if (bad := trained_later | fit_through | wrong_fold).any():
        raise OutOfFoldError(
            f"{int(bad.sum())} stored forecast rows are not out of fold "
            f"(seasons {sorted(set(season[bad]))})"
        )
    schedule = {
        int(s): tuple(sorted(set(training[season == s])))[0]
        for s in sorted(set(season))
    }
    frozen = all(schedule[s] == d.HISTORY_FOLDS[s] for s in schedule)
    return {
        "rows": len(stored),
        "rows_trained_on_later_seasons": 0,
        "training_seasons_by_fold": {str(s): list(t) for s, t in schedule.items()},
        "matches_frozen_fold_schedule": frozen,
        "passed": frozen,
    }


# ------------------------------------------------------------------ outcome-isolated inputs
def _neutral_table(reader: e2f.SelectiveStageReader) -> pd.DataFrame:
    table = pq.read_table(
        io.BytesIO(reader.child(e2f.NEUTRAL_PIN, benchmarks.NEUTRAL_FILE)),
        columns=["season", "game_id", "status"],
        filters=[("season", "in", list(EARLY_SEASONS))],
    ).to_pandas()
    if not table.status.isin(["neutral", "non_neutral"]).all():
        raise ValueError("Neutral-site status unknown or conflicting")
    return table


def history_games(
    root: Path, reader: e2f.SelectiveStageReader, targets: pd.DataFrame
) -> pd.DataFrame:
    """Regular-season games of 2015-2019 and 2021 as `ridge.load_games` builds them.

    Equal in construction to `benchmarks.load_inputs` + `ridge.load_games`, but every
    file read is filtered to seasons <= 2021 before it reaches Python, and the final
    points come from `targets` (the training-target loader) alone: the feature file is
    projected WITHOUT its score columns.
    """
    e2f.assert_targets_allowed(targets)
    manifest = json.loads(REFERENCE.read_text())["inputs"]
    frame = signals.read_screen_rows(
        _verified_file(root, manifest["features"]),
        [*KEYS, "home_team", "away_team", "kickoff_utc", "outcome_valid"],
    )
    postseason = {
        tuple(key)
        for key in json.loads(_verified_file(root, manifest["postseason"]).read_text())
    }
    frame = frame.loc[
        [key not in postseason for key in zip(frame.season, frame.game_id)]
    ]
    if frame.duplicated(KEYS).any():
        raise ValueError("Duplicate regular-season game keys")
    if json.loads(_verified_file(root, benchmarks.QUARANTINE).read_text())["games"]:
        raise ValueError("Crosswalk quarantine is not empty")
    crosswalk = signals.read_screen_rows(
        _verified_file(root, benchmarks.GAME_POPULATION),
        [
            *KEYS,
            "home_id",
            "away_id",
            "home_classification",
            "away_classification",
            "population",
        ],
    )
    frame = frame.merge(
        crosswalk, on=KEYS, how="outer", validate="one_to_one", indicator=True
    )
    if not frame.pop("_merge").eq("both").all():
        raise ValueError("Crosswalk keys differ from the regular-season keys")
    tiers = {}
    for season in EARLY_SEASONS:
        for record in json.loads(
            _verified_file(root, manifest["teams"][str(season)]).read_text()
        ):
            tiers.setdefault(
                (season, canonical_team(record["school"])),
                _tier(canonical_team(record["school"]), record, season),
            )
    for side in ("home", "away"):
        by_name = pd.Series(
            [
                tiers.get(key, "FCS/other") != "FCS/other"
                for key in zip(frame.season, frame[f"{side}_team"])
            ],
            index=frame.index,
        )
        frame[f"{side}_fbs"] = frame[f"{side}_classification"].eq("fbs")
        if not by_name.equals(frame[f"{side}_fbs"]):
            raise ValueError(f"Name-based {side} tiers disagree with the crosswalk")
    if not population_of(frame).equals(frame.population):
        raise ValueError("Name-based populations disagree with the crosswalk")
    window = frame.season.isin(benchmarks.WINDOWS["early"])
    if (window & frame.population.eq("fbs_fbs")).sum() != (
        benchmarks.EXPECTED_GAMES["early"][1]
    ):
        raise ValueError("Early-window FBS-vs-FBS game count differs from the pin")
    frame = frame.merge(
        targets[["season", "game_id", "home_points", "away_points"]],
        on=["season", "game_id"],
        how="left",
        validate="one_to_one",
    )
    points = frame[["home_points", "away_points"]].to_numpy(float)
    if not np.isfinite(points).all() or (points < 0).any():
        raise ValueError("Final points must be finite and non-negative")
    neutral = _neutral_table(reader)
    frame = frame.merge(
        neutral,
        on=["season", "game_id"],
        how="outer",
        validate="one_to_one",
        indicator=True,
    )
    if not frame.pop("_merge").eq("both").all():
        raise ValueError("Neutral-site keys differ from the regular-season keys")
    frame["neutral"] = frame.pop("status").eq("neutral")
    frame["season_type"] = "regular"
    frame["home_conference"] = frame["away_conference"] = None
    columns = [
        *models.INPUT_COLUMNS,
        "home_team",
        "away_team",
        "population",
        "outcome_valid",
        "home_conference",
        "away_conference",
    ]
    games = frame[columns].sort_values(KEYS, ignore_index=True)
    assert_no_later_seasons(games, "games")
    return games


def history_values(root: Path, games: pd.DataFrame) -> pd.DataFrame:
    """Team-game unit values of the screen seasons (`f3.assemble` without 2022+)."""
    refs = signals.silver_refs(root)  # 2022+ partitions are never followed
    tables = []
    for season in EARLY_SEASONS:
        plays = signals.read_mirrored(root, refs[season]["byplay"], season)
        table, _ = signals.season_team_games(games.loc[games.season.eq(season)], plays)
        tables.append(table)
    return signals.unit_values(pd.concat(tables, ignore_index=True), games)


def history_early_inputs(root: Path) -> pd.DataFrame:
    """V5 and R0 forecasts of 2018, 2019 and 2021 (column projection, seasons <= 2021)."""
    early = signals.read_screen_rows(
        _verified_file(root, d.PINS["early"]), EARLY_COLUMNS
    )
    if sorted(set(map(int, early.season))) != list(FOLD_SEASONS):
        raise ValueError("The early forecast file must cover 2018, 2019 and 2021")
    return early


@dataclass(frozen=True)
class HistoryInputs:
    """Everything Part 1 compares: all frames already outcome-isolated."""

    games: pd.DataFrame
    targets: pd.DataFrame
    values: pd.DataFrame
    early: pd.DataFrame
    stored: pd.DataFrame
    receipt_bytes: bytes


def load_history_inputs(env: e2f.Environment) -> HistoryInputs:
    """Production wiring of Part 1's inputs through the E2 loaders and reader."""
    reader = env.reader()
    targets = env.target_loader(env.lab_root)
    e2f.assert_targets_allowed(targets)
    games = history_games(env.lab_root, reader, targets)
    return HistoryInputs(
        games=games,
        targets=targets,
        values=history_values(env.lab_root, games),
        early=history_early_inputs(env.lab_root),
        stored=e2f.load_history(reader)["forecasts"],
        receipt_bytes=reader.child(e2f.VERIFY_HISTORY_PIN, "receipt.json"),
    )


# ------------------------------------------------------------------ Part 1
def recompute_earlier_forecasts(
    games: pd.DataFrame, values: pd.DataFrame, early: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """F3-A and blend of the three earlier folds, plus the replayed R0, from games.

    Runs Phase E's `historical_generator` (R0 replay, weekly terms, F3-A fold fits)
    on frames that hold seasons <= 2021 only, and returns (forecasts, r0) keyed by
    season, week, game_id.
    """
    produced = pe.historical_generator(early)(games, values)
    margin, total = produced["blend"].blend_margin, produced["blend"].blend_total
    forecasts = produced["f3a"].join(
        pd.DataFrame(
            {
                "blend_f3a_v5_home": (total + margin) / 2,
                "blend_f3a_v5_away": (total - margin) / 2,
            }
        )
    )
    forecasts = forecasts.join(early.set_index(KEYS)[["v5_home", "v5_away"]])
    return forecasts.reset_index(), produced["r0"].reset_index()


def compare_with_stored(
    recomputed: pd.DataFrame, stored: pd.DataFrame, tolerance: float = TOLERANCE
) -> dict:
    """Maximum absolute difference per season and column; keys must match exactly."""
    pair = stored[[*KEYS, *STORED_COLUMNS]].merge(
        recomputed[[*KEYS, *STORED_COLUMNS]],
        on=KEYS,
        how="outer",
        validate="one_to_one",
        indicator=True,
        suffixes=("_stored", "_recomputed"),
    )
    if not pair["_merge"].eq("both").all():
        raise HistoryMismatchError(
            f"{int(pair['_merge'].ne('both').sum())} game keys differ between the "
            "stored history and the recomputation"
        )
    by_season: dict[str, dict] = {}
    for season, block in pair.groupby("season"):
        columns = {}
        for name in STORED_COLUMNS:
            gap = (block[f"{name}_stored"] - block[f"{name}_recomputed"]).abs()
            worst = float(gap.max()) if np.isfinite(gap).all() else float("inf")
            columns[name] = {"max_abs_difference": worst}
        by_season[str(int(season))] = {"n_rows": len(block), "columns": columns}
    worst_overall = max(
        c["max_abs_difference"]
        for s in by_season.values()
        for c in s["columns"].values()
    )
    return {
        "tolerance": tolerance,
        "n_rows": len(pair),
        "by_season": by_season,
        "max_abs_difference": worst_overall,
        "passed": bool(worst_overall <= tolerance),
    }


def check_r0_replay(r0: pd.DataFrame, early: pd.DataFrame) -> dict:
    """The replayed R0 equals the pinned early file's R0 (what `verify-history` checks)."""
    pair = r0.merge(early[[*KEYS, "ridge_home", "ridge_away"]], on=KEYS, validate="1:1")
    if len(pair) != len(early):
        raise HistoryMismatchError("R0 replay and the early file differ in games")
    home = float((pair.r0_home - pair.ridge_home).abs().max())
    away = float((pair.r0_away - pair.ridge_away).abs().max())
    return {
        "games": len(pair),
        "home_max_abs_difference": home,
        "away_max_abs_difference": away,
        "passed": bool(max(home, away) <= TOLERANCE),
    }


def check_verify_receipt(
    receipt_bytes: bytes, stored: pd.DataFrame, r0_check: dict
) -> dict:
    """The recomputation matches what the pinned Phase E `verify-history` receipt asserts."""
    receipt = json.loads(receipt_bytes)
    history_pin = pe.PHASE_D_STAGES["history"]
    annual_receipt = receipt["leakage_annual_coefficient_fitting"]
    annual = annual_receipt["historical_folds"]
    stored_training = {
        str(s): sorted({int(x) for x in str(t).split(",")})
        for s, t in stored.drop_duplicates("season")
        .set_index("season")["training_seasons"]
        .items()
    }
    checks = {
        "receipt_sha256_matches_pin": sha256(receipt_bytes) == VERIFY_RECEIPT_SHA256,
        "receipt_passed": receipt["passed"] is True,
        "history_stage_is_the_one_phase_e_verified": (
            e2f.HISTORY_PIN.key == history_pin["key"]
            and e2f.HISTORY_PIN.sha256 == history_pin["sha256"]
        ),
        "receipt_forecast_seasons_equal_stored": annual_receipt["origin_extension"][
            "seasons_with_new_f3a_forecasts"
        ]
        == sorted(set(map(int, stored.season))),
        "receipt_fold_training_seasons_equal_stored": all(
            annual[s]["training_seasons"] == stored_training[s] for s in stored_training
        ),
        "receipt_r0_games_equal_recomputed": receipt["r0_replay"]["games"]
        == r0_check["games"],
        "receipt_r0_difference_within_tolerance": max(
            receipt["r0_replay"]["home_max_absolute_difference"],
            receipt["r0_replay"]["away_max_absolute_difference"],
        )
        <= TOLERANCE,
    }
    return {
        "receipt_sha256": sha256(receipt_bytes),
        "pinned_receipt_sha256": VERIFY_RECEIPT_SHA256,
        "checks": checks,
        "passed": all(checks.values()),
    }


def verify_earlier_folds(inputs: HistoryInputs) -> dict:
    """Contract section 12 item 10: the 2018, 2019 and 2021 forecasts reproduce."""
    frames = {
        "games": inputs.games,
        "training_targets": inputs.targets,
        "unit_values": inputs.values,
        "early_forecasts": inputs.early,
        "stored_history": inputs.stored,
    }
    seen = {name: assert_no_later_seasons(f, name) for name, f in frames.items()}
    out_of_fold = check_out_of_fold(inputs.stored)
    recomputed, r0 = recompute_earlier_forecasts(
        inputs.games, inputs.values, inputs.early
    )
    seen["recomputed_forecasts"] = assert_no_later_seasons(
        recomputed, "recomputed_forecasts"
    )
    comparison = compare_with_stored(recomputed, inputs.stored)
    r0_replay = check_r0_replay(r0, inputs.early)
    receipt = check_verify_receipt(inputs.receipt_bytes, inputs.stored, r0_replay)
    return {
        "max_season_seen_in_scored_frames": max(seen.values()),
        "max_season_by_frame": seen,
        "out_of_fold": out_of_fold,
        "forecast_comparison": comparison,
        "r0_replay": r0_replay,
        "verify_history_receipt": receipt,
        "passed": bool(
            max(seen.values()) < FIRST_REFUSED_SEASON
            and out_of_fold["passed"]
            and comparison["passed"]
            and r0_replay["passed"]
            and receipt["passed"]
        ),
    }


# ------------------------------------------------------------------ Part 2: poisoning
def poison_plays(plays: pd.DataFrame, mask: np.ndarray, seed: int = POISON_SEED):
    """Copy of `plays` whose masked rows carry scrambled, then perturbed, play content.

    Identity columns (season, game, teams) are kept, so the structure a schedule
    reveals stays; the content (down, distance, yards, pass/rush flags, neutrality)
    is permuted across the masked rows and then pushed off its donor value, so a
    reader of any masked row sees different numbers than the clean frame holds.
    """
    out = plays.copy()
    rows = np.flatnonzero(np.asarray(mask, dtype=bool))
    if rows.size == 0:
        return out
    rng = np.random.default_rng(seed)
    donors = rng.permutation(rows)
    for name in (c for c in SCRAMBLED_COLUMNS if c in out.columns):
        column = out.columns.get_loc(name)
        out.iloc[rows, column] = plays[name].to_numpy()[donors]
    for name in ("dropback", "rush_attempt"):
        if name in out.columns:
            column = out.columns.get_loc(name)
            out.iloc[rows, column] = 1 - plays[name].to_numpy()[rows].astype(int)
    for name in ("is_pass", "is_rush"):
        if name in out.columns:
            column = out.columns.get_loc(name)
            out.iloc[rows, column] = ~plays[name].to_numpy()[rows].astype(bool)
    column = out.columns.get_loc("yards_gained")
    out.iloc[rows, column] = out["yards_gained"].to_numpy()[rows] + rng.uniform(
        7.0, 41.0, rows.size
    )
    return out


def poison_scores(games: pd.DataFrame, seed: int = POISON_SEED) -> pd.DataFrame:
    """Copy of `games` with random points in every row (real frames hold NaN)."""
    rng = np.random.default_rng(seed + 1)
    out = games.copy()
    for column in ("home_points", "away_points"):
        out[column] = rng.integers(0, 60, len(out)).astype(float)
    return out


def _exactly_equal(
    a: pd.DataFrame, b: pd.DataFrame, keys: Sequence[str]
) -> tuple[bool, int]:
    """Same keys, columns and every value equal (NaN equals NaN); and the value count."""
    a = a.sort_values(list(keys), ignore_index=True)
    b = b.sort_values(list(keys), ignore_index=True)
    if a.shape != b.shape or list(a.columns) != list(b.columns):
        return False, 0
    same = all(a[c].equals(b[c]) for c in a.columns)
    return same, int(a.shape[0] * a.shape[1])


def _records_equal(a: Iterable[Mapping], b: Iterable[Mapping]) -> bool:
    def text(rows):
        return [json.dumps(r, sort_keys=True, default=str) for r in rows]

    return text(a) == text(b)


@dataclass
class LeakageInputs:
    """Clean measurement inputs and results, passed in so they are never rebuilt.

    `clean` is the `build_profiles` result for `cutoffs` (season, week, cutoff_utc);
    `build_kwargs` are the construction minimums it used. `layer_inputs` and
    `layer_seasons` (optional) are the (n, 5) raw input matrix and row seasons of the
    fold-2022 layer receipt.
    """

    plays: pd.DataFrame
    games: pd.DataFrame
    cutoffs: pd.DataFrame
    clean: e2m.MeasurementResult
    build_kwargs: Mapping = field(default_factory=dict)
    layer_inputs: np.ndarray | None = None
    layer_seasons: np.ndarray | None = None


def _build_seasons(plays: pd.DataFrame, season: int, future: int) -> list[int]:
    present = sorted(
        int(s) for s in plays["season"].unique() if s != e2m.EXCLUDED_SEASON
    )
    later = [s for s in present if s > season][:future]
    return [s for s in present if s <= season] + later


def profile_poison_receipt(
    inputs: LeakageInputs,
    season: int,
    week: int,
    *,
    build: Callable = e2m.build_profiles,
    future_seasons: int = FUTURE_SEASONS,
    seed: int = POISON_SEED,
) -> dict:
    """Poisoned target-week rebuild: every cutoff up to `week` is unchanged.

    Poisoned: the plays of every game unavailable at the target cutoff (week >= the
    target week, or kickoff + 6 h after the cutoff), all plays of the later seasons
    that are kept, and every score. The profile of a cutoff reads only games of its
    own season available at that cutoff and strictly earlier seasons (the model
    trainers and `construct_component` read seasons < S), so rebuilding the
    cutoffs of weeks <= `week` of ONE season against the clean table is a valid and
    cheap check of every information path. The cutoffs of later weeks are not
    compared; the first later cutoff is a control that MUST differ (the poison
    reaches the aggregator).
    """
    cuts = inputs.cutoffs
    cuts = cuts.loc[cuts["season"].eq(season)].sort_values("week")
    cutoff = cuts.loc[cuts["week"].eq(week), "cutoff_utc"].iloc[0]
    control = cuts.loc[cuts["week"].gt(week)].head(1)
    seasons = _build_seasons(inputs.plays, season, future_seasons)
    games = inputs.games.loc[inputs.games["season"].isin(seasons)]
    plays = inputs.plays.loc[inputs.plays["season"].isin(seasons)]
    this = games.loc[games["season"].eq(season)]
    unavailable_games = this.loc[
        this["week"].ge(week) | (this["kickoff_utc"] + AVAILABILITY > cutoff), "game_id"
    ]
    mask = (
        plays["game_id"].isin(unavailable_games) & plays["season"].eq(season)
    ) | plays["season"].gt(season)
    poisoned_plays = poison_plays(plays, mask.to_numpy(), seed)
    compared = cuts.loc[cuts["week"].le(week), ["season", "week", "cutoff_utc"]]
    wanted = pd.concat([compared, control[["season", "week", "cutoff_utc"]]])
    result = build(
        poisoned_plays,
        poison_scores(games, seed),
        cutoffs=wanted,
        seasons=seasons,
        **inputs.build_kwargs,
    )
    key = ["season", "week", "cutoff_utc", "team"]
    clean = inputs.clean.profiles
    clean = clean.loc[clean["season"].eq(season)]
    in_compared = lambda f: f.merge(  # noqa: E731
        compared, on=["season", "week", "cutoff_utc"]
    )
    same, n_values = _exactly_equal(
        in_compared(result.profiles), in_compared(clean), key
    )
    control_moved = True
    if len(control):
        later_new = result.profiles.loc[result.profiles["week"].eq(control.week.iat[0])]
        later_old = clean.loc[clean["week"].eq(control.week.iat[0])]
        control_moved = not _exactly_equal(later_new, later_old, key)[0]
    old_construction = [c for c in inputs.clean.construction if c["season"] == season]
    new_construction = [c for c in result.construction if c["season"] == season]

    def model_rows(reports):
        return [
            {k: v for k, v in r.items() if k != "calibration_offset"}
            for r in reports
            if r["season"] <= season
        ]

    models_same = _records_equal(
        model_rows(inputs.clean.models), model_rows(result.models)
    )
    construction_same = _records_equal(old_construction, new_construction)
    return {
        "season": season,
        "week": week,
        "poisoned_play_rows": int(mask.sum()),
        "poisoned_score_rows": len(games),
        "kept_later_seasons": [s for s in seasons if s > season],
        "compared_cutoffs": len(compared),
        "values_compared": n_values,
        "profiles_unchanged": same and n_values > 0,
        "construction_records_compared": len(old_construction),
        "construction_unchanged": construction_same and len(old_construction) > 0,
        "model_reports_compared": len(model_rows(inputs.clean.models)),
        "expected_pass_models_unchanged": models_same,
        "control_cutoff_moves": control_moved,
        "passed": bool(
            same
            and n_values > 0
            and construction_same
            and len(old_construction) > 0
            and models_same
            and control_moved
        ),
    }


def exclusion_2020_receipt(
    inputs: LeakageInputs,
    season: int = 2021,
    *,
    build: Callable = e2m.build_profiles,
    seed: int = POISON_SEED,
) -> dict:
    """Junk 2020 plays and games change nothing in the cutoffs of `season` (>= 2021).

    When the clean frames hold 2020 rows they are poisoned in place; otherwise 2019
    rows are copied under season 2020 (new game ids) and poisoned.
    """
    plays, games = inputs.plays, inputs.games
    junk_plays = plays.loc[plays["season"].eq(e2m.EXCLUDED_SEASON)]
    if junk_plays.empty:
        source = plays["season"].eq(plays.loc[plays["season"].lt(2020), "season"].max())
        offset = int(games["game_id"].max()) + 1
        junk_plays = plays.loc[source].assign(
            season=e2m.EXCLUDED_SEASON, game_id=lambda f: f["game_id"] + offset
        )
        junk_games = games.loc[games["season"].eq(plays.loc[source, "season"].iat[0])]
        junk_games = junk_games.assign(
            season=e2m.EXCLUDED_SEASON, game_id=lambda f: f["game_id"] + offset
        )
        plays = pd.concat([plays, junk_plays], ignore_index=True)
        games = pd.concat([games, junk_games], ignore_index=True)
    in_2020 = plays["season"].eq(e2m.EXCLUDED_SEASON).to_numpy()
    poisoned_plays = poison_plays(plays, in_2020, seed)
    poisoned_games = games.copy()
    on_2020 = poisoned_games["season"].eq(e2m.EXCLUDED_SEASON)
    poisoned_games.loc[on_2020, ["home_points", "away_points"]] = 99.0
    seasons = [s for s in range(e2m.FIRST_SEASON, season + 1)]
    keep = poisoned_plays["season"].le(season)
    cuts = inputs.cutoffs.loc[inputs.cutoffs["season"].eq(season)]
    result = build(
        poisoned_plays.loc[keep],
        poisoned_games.loc[poisoned_games["season"].le(season)],
        cutoffs=cuts[["season", "week", "cutoff_utc"]],
        seasons=seasons,
        **inputs.build_kwargs,
    )
    key = ["season", "week", "cutoff_utc", "team"]
    clean = inputs.clean.profiles
    same, n_values = _exactly_equal(
        result.profiles, clean.loc[clean["season"].eq(season)], key
    )
    trained = [m["train_seasons"] for m in result.models]
    construction_same = _records_equal(
        [c for c in inputs.clean.construction if c["season"] == season],
        [c for c in result.construction if c["season"] == season],
    )
    return {
        "season": season,
        "poisoned_2020_play_rows": int(in_2020.sum()),
        "values_compared": n_values,
        "profiles_unchanged": same and n_values > 0,
        "construction_unchanged": construction_same,
        "no_model_trains_on_2020": all(e2m.EXCLUDED_SEASON not in t for t in trained),
        "passed": bool(
            same
            and n_values > 0
            and construction_same
            and all(e2m.EXCLUDED_SEASON not in t for t in trained)
        ),
    }


def expected_pass_temporal_receipt(
    eligible: pd.DataFrame,
    seasons: Sequence[int] = EXPECTED_PASS_SEASONS,
    *,
    fit: Callable = e2m.fit_expected_pass,
    seed: int = POISON_SEED,
) -> dict:
    """`M_u` is unchanged when every play of seasons >= u is poisoned.

    `eligible` is the `eligible_plays` frame. The poisoned and clean models both score
    the CLEAN season-u model-domain plays, so unchanged coefficients mean bitwise-equal predictions.
    """
    out: dict[str, dict] = {}
    for u in seasons:
        poisoned = poison_plays(eligible, eligible["season"].ge(u).to_numpy(), seed)
        clean_model, new_model = fit(eligible, u), fit(poisoned, u)
        in_season = eligible.loc[eligible["season"].eq(u)]
        target = in_season.loc[
            in_season["neutral"].astype(bool)
            & ~in_season["ambiguous"]
            & in_season["down"].isin(e2m.MODEL_DOWNS)
            & in_season["quarter"].isin(e2m.MODEL_QUARTERS)
        ]
        before, after = clean_model.predict(target), new_model.predict(target)
        same = bool(
            np.array_equal(clean_model.coef, new_model.coef)
            and np.array_equal(
                clean_model.estimator.intercept_, new_model.estimator.intercept_
            )
            and np.array_equal(before, after)
        )
        out[str(u)] = {
            "poisoned_play_rows": int(eligible["season"].ge(u).sum()),
            "predictions_compared": len(before),
            "coefficients_and_predictions_unchanged": same and len(before) > 0,
            "trained_through": max(clean_model.train_seasons),
        }
    return {
        "by_season": out,
        "passed": all(
            v["coefficients_and_predictions_unchanged"] for v in out.values()
        ),
    }


def default_fold_parameters(
    inputs: np.ndarray, seasons: np.ndarray, train_seasons: Iterable[int]
) -> layer.FoldParams:
    """The fold's frozen parameters from its training rows only."""
    return layer.fit_params(inputs[np.isin(seasons, list(train_seasons))])


def _param_bytes(params: layer.FoldParams) -> list[bytes]:
    return [
        np.ascontiguousarray(getattr(params, name)).tobytes()
        for name in (
            "means",
            "sds",
            "interaction_means",
            "n_available",
            "n_imputed",
            "n_interaction_zeroed",
        )
    ]


def layer_temporal_receipt(
    inputs: np.ndarray,
    seasons: np.ndarray,
    folds: Mapping[int, Sequence[int]] | None = None,
    *,
    fit_parameters: Callable = default_fold_parameters,
    seed: int = POISON_SEED,
) -> dict:
    """Fold parameters (mean, SD, `m_k`, counts) ignore every row outside the fold.

    Rows of seasons outside the training seasons are replaced by random draws; the
    parameters must be byte-identical. `fit_parameters(inputs, seasons,
    train_seasons)` is the code under test.
    """
    folds = folds or {2022: FOLD_SEASONS}
    inputs, seasons = np.asarray(inputs, dtype=float), np.asarray(seasons)
    rng = np.random.default_rng(seed)
    out: dict[str, dict] = {}
    for fold, train in folds.items():
        outside = ~np.isin(seasons, list(train))
        changed = inputs.copy()
        changed[outside] = rng.normal(5.0, 3.0, (int(outside.sum()), inputs.shape[1]))
        before = fit_parameters(inputs, seasons, train)
        after = fit_parameters(changed, seasons, train)
        same = _param_bytes(before) == _param_bytes(after)
        out[str(fold)] = {
            "training_seasons": list(map(int, train)),
            "poisoned_rows_outside_fold": int(outside.sum()),
            "values_compared": int(sum(len(b) // 8 for b in _param_bytes(before))),
            "fold_parameters_unchanged": same and int(outside.sum()) > 0,
        }
    return {
        "by_fold": out,
        "passed": all(v["fold_parameters_unchanged"] for v in out.values()),
    }


def leakage_receipts(
    inputs: LeakageInputs,
    targets: Sequence[tuple[int, int]] = LEAKAGE_TARGETS,
    *,
    expected_pass_seasons: Sequence[int] = EXPECTED_PASS_SEASONS,
    build: Callable = e2m.build_profiles,
    fit: Callable = e2m.fit_expected_pass,
    fit_parameters: Callable = default_fold_parameters,
) -> dict:
    """Contract section 12 item 11: every leakage, 2020 and temporal receipt."""
    eligible, _ = e2m.eligible_plays(inputs.plays, inputs.games)
    receipt = {
        "profile_poison": {
            f"{s}-week-{w}": profile_poison_receipt(inputs, s, w, build=build)
            for s, w in targets
        },
        "expected_pass_by_season": expected_pass_temporal_receipt(
            eligible, expected_pass_seasons, fit=fit
        ),
        "exclusion_2020": exclusion_2020_receipt(inputs, build=build),
    }
    if inputs.layer_inputs is not None:
        receipt["layer_fold_parameters"] = layer_temporal_receipt(
            inputs.layer_inputs, inputs.layer_seasons, fit_parameters=fit_parameters
        )
    receipt["passed"] = bool(
        all(v["passed"] for v in receipt["profile_poison"].values())
        and receipt["expected_pass_by_season"]["passed"]
        and receipt["exclusion_2020"]["passed"]
        and receipt.get("layer_fold_parameters", {"passed": True})["passed"]
    )
    return receipt


# ------------------------------------------------------------------ command
def run_history(
    env: e2f.Environment,
    *,
    leakage: LeakageInputs | None = None,
    load: Callable[[e2f.Environment], HistoryInputs] = load_history_inputs,
) -> dict[str, dict]:
    """Receipts of the `history` stage, keyed by their allowlisted child names.

    `history_reproduction.json` (allowlist A) is Part 1; `receipt.json` (allowlist C)
    carries the pass flags, and the leakage receipts when `leakage` is supplied (the
    orchestrator builds the clean measurements first). Raises on any out-of-fold row
    or any season >= 2022 in a scored frame.
    """
    reproduction = verify_earlier_folds(load(env))
    leak = None if leakage is None else leakage_receipts(leakage)
    receipt = {
        "earlier_folds_reproduce": reproduction["passed"],
        "max_season_seen_in_scored_frames": reproduction[
            "max_season_seen_in_scored_frames"
        ],
        "leakage_receipts_run": leak is not None,
        "leakage": leak,
        "passed": bool(reproduction["passed"] and (leak is None or leak["passed"])),
    }
    return {"history_reproduction.json": reproduction, "receipt.json": receipt}
