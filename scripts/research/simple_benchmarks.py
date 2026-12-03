"""V6 simple benchmarks: prior-anchored ridge and margin-of-victory Elo.

Contract: docs/plans/2026-12-02/simple-benchmarks.md.

    zsh scripts/ops/with_preview_env.sh uv run python -m \
        scripts.research.simple_benchmarks build-neutral-site
    uv run python -m scripts.research.simple_benchmarks preflight \
        --neutral-stage <key> [--p3-source PATH]
    uv run python -m scripts.research.simple_benchmarks power [--preflight-stage <key>]
    uv run python -m scripts.research.simple_benchmarks score --window {early,headline}

`preflight` and `power` fit no benchmark model. `score` registers a ledger look
before any fit and writes create-once lab outputs. Local lab storage only.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from scipy import stats

from cks_picks_cfb.preseason_features import canonical_team
from cks_picks_cfb.ratings_lab import ledger
from cks_picks_cfb.ratings_lab.artifacts import (
    LocalLabStore,
    ResearchArtifact,
    ResearchStorage,
    canonical_json,
    open_research_storage,
    sha256,
)
from cks_picks_cfb.ratings_lab.evaluation import _calibration_variance
from cks_picks_cfb.ratings_lab.scoring import (
    DEFAULT_CLIP,
    DEFAULT_SEED,
    block_bootstrap,
    block_index_matrix,
    brier,
    log_loss,
    mde,
    paired_summary,
)
from scripts.research import simple_benchmark_models as models
from scripts.research.pooled_team_score_totals import comparators, population
from scripts.research.replay_frozen_p3 import (
    REFERENCE,
    SEASONS,
    _load_frame,
    _tier,
    _verified_file,
    replay,
)
from scripts.research.verify_v5_total_replay import (
    HEADLINE,
    KEYS,
    load_baseline_frame,
    read_frame,
)

WINDOWS = {"early": (2018, 2019, 2021), "headline": HEADLINE}
EXPECTED_GAMES = {"early": (2542, 2199), "headline": (3483, 2998)}
FAMILY = "v6_simple_benchmarks"
CONTRACT = "docs/plans/2026-12-02/simple-benchmarks.md#results"
CONFIG = ledger.REPO_ROOT / "conf/research/offseason_2027/simple_benchmarks.json"
MODULES = (
    "scripts/research/simple_benchmarks.py",
    "scripts/research/simple_benchmark_models.py",
)
RUNS = "ratings-lab/v1/runs"
NEUTRAL_PREFIX = "ratings-lab/v1/v6-foundation/simple-benchmarks/neutral-site"
NEUTRAL_FILE = "neutral_site.parquet"
EARLY_P3_FILE = "early_p3.parquet"
STATUSES = ("neutral", "non_neutral", "unknown", "conflict")
FCS_CLASSES = ("fcs", "ii", "iii")
TOLERANCE = 1e-9
P1_SEASONS = (2023, 2024, 2025)
P1_GAMES, P1_LOG_LOSS, P1_BRIER, P1_EPS = 2264, 0.5612, 0.1913, 1e-9
GAME_DATASET = "fbs_involved_games"
P3_FALLBACK = ".worktrees/model-head-start-evidence/p3/predictions.parquet"
V5_COLUMNS = KEYS + ["target", "actual", "prediction", "variance", "calibration_count"]


def _pin(path: str, digest: str) -> dict[str, str]:
    return {"path": path, "sha256": digest}


_CROSSWALK = "output/ratings-lab/v1/v6-foundation/classification/28b3be0320d512ca"
CLASSIFICATION = _pin(
    "output/ratings-lab/v1/runs/28b3be0320d512ca/classification.json",
    "499369b80e679f5eb3877d9f425950e8570a40b0de8b4fab6078d9654ed558b2",
)
GAME_POPULATION = _pin(
    f"{_CROSSWALK}/game_population.parquet",
    "6ec3c3ec53611f45e04fa822785297dc48f3ca656f6508800a8a401c2addeba8",
)
QUARANTINE = _pin(
    f"{_CROSSWALK}/quarantine.json",
    "855f7295d334368b2b568b66de36b71ac100be8e03667243c39ecb7bdc691ec1",
)
SITE_CONTEXT = _pin(
    "output/ratings-lab/v1/diagnostics/fb0baf90841f51d42958665c/game_site_context.parquet",
    "b7a96e58dc671626ab18766d9af79303672fb5f9ddd5ccdf65abc41aeb9f868d",
)
V5_PINS = {
    "headline": _pin(
        "output/regular-season-benchmark-2026-11-15/predictions_operational_v5.parquet",
        "5651b023a440838b0901863f7629a8ffc913945f9b1768ecb23ce12e82370da2",
    ),
    "early": _pin(
        "output/regular-season-benchmark-2026-11-15/early_predictions_operational_v5.parquet",
        "d4f5946403f2f12a752abbd246d34f481d4a97c8654ef32b7f03df1d3e918570",
    ),
}
P3_PIN = _pin(
    "source/model-head-start-evidence/p3/predictions.parquet",
    "4a60ff043e23e1e8acd52c949216c41477898751ef95899bf7e254c3c9ca0e25",
)
S1_PINS = {
    "early": _pin(
        f"output/{RUNS}/pooled-team-score-totals-selection-52fe2582e292/predictions.parquet",
        "119bd860f8b564b636ad0c6ecccd84407c4040968c4321a114d1e55c193e79da",
    ),
    "headline": _pin(
        f"output/{RUNS}/pooled-team-score-totals-headline-52fe2582e292/predictions.parquet",
        "78f148aa5f17a092f19ff031c63ece5888d8529e32d23dbcb662e0a2dc8628f2",
    ),
}


# ------------------------------------------------------------------ plumbing
def _git(*args: str) -> bytes:
    return subprocess.run(
        ["git", *args], cwd=ledger.REPO_ROOT, check=True, capture_output=True
    ).stdout


def _require_clean() -> str:
    if _git("status", "--porcelain", "--untracked-files=all").strip():
        raise RuntimeError("Working tree is not clean; commit before running")
    return _git("rev-parse", "HEAD").decode().strip()


def _local_storage() -> ResearchStorage:
    if set_r2 := sorted(
        n for n, v in os.environ.items() if n.startswith("CFB_R2_LAB_") and v
    ):
        raise RuntimeError(f"Local lab storage required; unset {set_r2}")
    storage = open_research_storage()
    if not isinstance(storage.output, LocalLabStore):
        raise RuntimeError("Local lab storage required")
    return storage


def _file_sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _module_sha256() -> dict[str, str]:
    return {path: _file_sha256(ledger.REPO_ROOT / path) for path in MODULES}


def _parquet(frame: pd.DataFrame) -> bytes:
    buffer = io.BytesIO()
    frame.to_parquet(buffer, index=False)
    return buffer.getvalue()


def load_stage(
    storage: ResearchStorage, key: str, expected_sha256: str | None = None
) -> tuple[ResearchArtifact, dict]:
    """Verified stage and children; optionally pinned to a stage SHA."""
    ref, payload = storage.stage_at(key)
    if expected_sha256 is not None and ref.sha256 != expected_sha256:
        raise ValueError(f"Stage {key} SHA {ref.sha256} != pinned {expected_sha256}")
    return ref, payload


def stage_child(storage: ResearchStorage, payload: dict, name: str) -> bytes:
    (child,) = [c for c in payload["children"] if c["key"].endswith(f"/{name}")]
    return storage.read_output(ResearchArtifact(**child))


def _no_2026(*frames: pd.DataFrame) -> None:
    if any(frame.season.eq(2026).any() for frame in frames):
        raise ValueError("2026 row present")


# ------------------------------------------------------------------ inputs
@dataclass(frozen=True)
class Inputs:
    """Benchmark game frame (INPUT_COLUMNS + names, population, FCS class) and refs."""

    frame: pd.DataFrame
    refs: list[dict]


def load_inputs(root: Path, neutral: pd.DataFrame | None = None) -> Inputs:
    manifest = json.loads(REFERENCE.read_text())["inputs"]
    teams = {season: manifest["teams"][str(season)] for season in SEASONS}
    refs = [
        manifest["features"],
        manifest["postseason"],
        *teams.values(),
        CLASSIFICATION,
        GAME_POPULATION,
        QUARANTINE,
    ]
    paths = {ref["path"]: _verified_file(root, ref) for ref in refs}
    frame = read_frame(
        paths[manifest["features"]["path"]],
        KEYS + ["home_team", "away_team", "kickoff_utc", "home_points", "away_points"],
        SEASONS,
    )
    postseason = json.loads(paths[manifest["postseason"]["path"]].read_text())
    frame = frame.loc[
        ~pd.MultiIndex.from_frame(frame[["season", "game_id"]]).isin(
            [tuple(key) for key in postseason]
        )
    ]
    if len(frame) != 8520 or frame.duplicated(KEYS).any():
        raise ValueError("Expected 8,520 unique regular-season game keys")
    if json.loads(paths[QUARANTINE["path"]].read_text())["games"]:
        raise ValueError("Crosswalk quarantine is not empty")

    crosswalk = pd.read_parquet(
        paths[GAME_POPULATION["path"]],
        columns=KEYS
        + ["home_id", "away_id", "home_classification", "away_classification"]
        + ["population"],
    )
    frame = frame.merge(
        crosswalk, on=KEYS, how="outer", validate="one_to_one", indicator=True
    )
    if not frame.pop("_merge").eq("both").all():
        raise ValueError("Crosswalk keys differ from the regular-season keys")

    tiers, classes = {}, {}
    for season, ref in teams.items():
        for record in json.loads(paths[ref["path"]].read_text()):
            team = canonical_team(record["school"])
            tiers.setdefault((season, team), _tier(team, record, season))
            classes.setdefault((season, team), record.get("classification"))
    for side in ("home", "away"):
        names = list(zip(frame.season, frame[f"{side}_team"]))
        name_fbs = pd.Series(
            [tiers.get(key, "FCS/other") != "FCS/other" for key in names],
            index=frame.index,
        )
        frame[f"{side}_fbs"] = frame[f"{side}_classification"].eq("fbs")
        if not name_fbs.equals(frame[f"{side}_fbs"]):
            raise ValueError(f"Name-based {side} tiers disagree with the crosswalk")
        frame[f"{side}_class"] = [classes.get(key) for key in names]
    if not population(frame).equals(frame.population):
        raise ValueError("Name-based populations disagree with the crosswalk")
    for window, (_, fbs_fbs) in EXPECTED_GAMES.items():
        in_window = frame.season.isin(WINDOWS[window])
        if (in_window & frame.population.eq("fbs_fbs")).sum() != fbs_fbs:
            raise ValueError(f"{window} FBS-vs-FBS count is not {fbs_fbs}")
    points = frame[["home_points", "away_points"]].to_numpy(float)
    if not np.isfinite(points).all() or (points < 0).any():
        raise ValueError("Final points must be finite and non-negative")
    if not isinstance(frame.kickoff_utc.dtype, pd.DatetimeTZDtype):
        raise ValueError("Kickoffs must be timezone-aware")

    fcs_side = frame.away_class.where(frame.home_fbs, frame.home_class)
    frame["fcs_opponent_class"] = fcs_side.where(
        fcs_side.isin(FCS_CLASSES), "unknown"
    ).where(frame.population.eq("fbs_fcs"), None)
    frame["season_type"] = "regular"
    frame["neutral"] = False
    if neutral is not None:
        frame = frame.merge(
            neutral[["season", "game_id", "status"]],
            on=["season", "game_id"],
            how="outer",
            validate="one_to_one",
            indicator=True,
        )
        if not frame.pop("_merge").eq("both").all():
            raise ValueError("Neutral-site keys differ from the regular-season keys")
        frame["neutral"] = frame.pop("status").eq("neutral")
    _no_2026(frame)
    columns = models.INPUT_COLUMNS + [
        "home_team",
        "away_team",
        "population",
        "fcs_opponent_class",
    ]
    return Inputs(frame[columns].sort_values(KEYS, ignore_index=True), refs)


# ------------------------------------------------------------------ neutral site
def unplayed_lake_keys(primary: pd.DataFrame) -> list[list[int]]:
    """Lake keys outside the crosswalk population (not regular or not completed)."""
    unplayed = primary.loc[
        primary.season_type.astype(str).str.casefold().ne("regular")
        | ~primary.completed.astype(bool),
        ["season", "game_id"],
    ]
    return sorted([int(s), int(g)] for s, g in unplayed.itertuples(index=False))


def join_neutral_sources(
    keys: pd.DataFrame, sources: dict[str, pd.DataFrame], excluded_keys: list
) -> pd.DataFrame:
    """One-to-one neutral status per regular-season key; never imputes non-neutral.

    `excluded_keys` are removed from every source before any key check: the
    pinned postseason exclusions plus games the primary lake itself marks as
    not regular or not completed (the crosswalk's own population rule).
    """
    excluded = {tuple(key) for key in excluded_keys}
    joined = keys[["season", "game_id"]].drop_duplicates()
    if len(joined) != len(keys):
        raise ValueError("Duplicate regular-season keys")
    for name, source in sources.items():
        source = source.loc[
            [key not in excluded for key in zip(source.season, source.game_id)],
            ["season", "game_id", "neutral_site"],
        ]
        if source.duplicated(["season", "game_id"]).any():
            raise ValueError(f"{name}: duplicate (season, game_id)")
        extra = source.merge(joined, how="left", indicator=True)._merge.eq("left_only")
        if extra.any():
            raise ValueError(f"{name}: {int(extra.sum())} keys outside the 8,520")
        joined = joined.merge(
            source.rename(columns={"neutral_site": name}),
            how="left",
            validate="one_to_one",
        )
        joined[name] = joined[name].astype("boolean")
    first, second = (joined[name] for name in sources)
    flag = first.fillna(second)
    conflict = (first.notna() & second.notna() & first.ne(second)).fillna(False)
    joined["status"] = np.select(
        [
            conflict.to_numpy(bool),
            flag.isna().to_numpy(bool),
            flag.fillna(False).to_numpy(bool),
        ],
        ["conflict", "unknown", "neutral"],
        "non_neutral",
    )
    return joined.sort_values(["season", "game_id"], ignore_index=True)


def neutral_counts(table: pd.DataFrame) -> dict:
    counts = table.groupby("season").status.value_counts().unstack(fill_value=0)
    return {
        str(season): {status: int(row.get(status, 0)) for status in STATUSES}
        for season, row in counts.iterrows()
    }


def build_neutral_site(root: Path) -> dict:
    from cks_picks_cfb.data.lake import read_dataset
    from cks_picks_cfb.ratings.possession_rating_materializer import (
        _core_eligibility_refs,
    )
    from cks_picks_cfb.ratings_lab.corpus import _load_manifest
    from scripts.research.build_classification_crosswalk import _lake_source

    storage = _local_storage()
    lake = _lake_source()
    refs = _core_eligibility_refs(
        lake, _load_manifest(ResearchStorage(lake, storage.output), "repair")
    )
    pinned = json.loads(_verified_file(root, CLASSIFICATION).read_text())
    input_refs = {}
    for season in SEASONS:
        ref = refs[season][GAME_DATASET]
        input_refs[str(season)] = {
            "content_sha": ref.content_sha,
            "version_id": ref.version_id,
        }
        if input_refs[str(season)] != pinned["metadata"]["input_refs"][str(season)]:
            raise ValueError(f"{season} lake ref differs from the crosswalk pin")
    primary = pd.concat(
        read_dataset(lake, refs[season][GAME_DATASET])[
            ["season", "game_id", "neutral_site", "season_type", "completed"]
        ]
        for season in SEASONS
    )
    second = pd.read_parquet(
        _verified_file(root, SITE_CONTEXT),
        columns=["season", "game_id", "neutral_site"],
    )
    if not set(second.season) <= set(range(2021, 2026)):
        raise ValueError("Second neutral source outside 2021-2025")
    _no_2026(primary, second)
    postseason_ref = json.loads(REFERENCE.read_text())["inputs"]["postseason"]
    postseason = json.loads(_verified_file(root, postseason_ref).read_text())
    unplayed = unplayed_lake_keys(primary)
    table = join_neutral_sources(
        load_inputs(root).frame,
        {"primary_neutral": primary, "second_neutral": second},
        postseason + unplayed,
    )
    inputs = {
        "primary_input_refs": input_refs,
        "second_source": SITE_CONTEXT,
        "postseason": postseason_ref,
        "crosswalk_stage": CLASSIFICATION,
    }
    code = _file_sha256(Path(__file__))
    identity = sha256(canonical_json({"inputs": inputs, "code_sha256": code}))[:16]
    counts = neutral_counts(table)
    receipt = {
        "schema_version": "simple_benchmarks_neutral_site_v1",
        "counts_by_season": counts,
        "conflicts_by_season": {s: c["conflict"] for s, c in counts.items()},
        "excluded_unplayed_lake_keys": [
            key for key in unplayed if key not in postseason
        ],
        "inputs": inputs,
        "code_sha256": code,
    }
    prefix = f"{NEUTRAL_PREFIX}/{identity}"
    children = [
        storage.write(key=f"{prefix}/{NEUTRAL_FILE}", data=_parquet(table)),
        storage.write(key=f"{prefix}/receipt.json", data=canonical_json(receipt)),
    ]
    stage = storage.publish_stage(
        stage="neutral-site",
        identity=f"simple-benchmarks-neutral-site-{identity}",
        children=children,
        metadata=receipt,
    )
    return {"stage_key": stage.key, "stage_sha256": stage.sha256, **receipt}


def load_neutral(storage: ResearchStorage, key: str, sha: str | None = None):
    ref, payload = load_stage(storage, key, sha)
    table = pd.read_parquet(io.BytesIO(stage_child(storage, payload, NEUTRAL_FILE)))
    if not set(table.status) <= set(STATUSES):
        raise ValueError("Unexpected neutral status")
    return ref, table


# ------------------------------------------------------------------ preflight seams
def check_cutoffs(games: pd.DataFrame) -> dict:
    """Every usable score is same-season, earlier-week and available by the cutoff."""
    cutoffs = models.week_cutoffs(games)
    expected = games.groupby(["season", "week"], as_index=False).kickoff_utc.min()
    paired = expected.merge(
        cutoffs, on=["season", "week"], how="outer", validate="one_to_one"
    )
    if not paired.kickoff_utc.eq(paired.cutoff_utc).all():
        raise ValueError("Week cutoffs differ from the earliest kickoff per week")
    buffer = pd.Timedelta(hours=models.AVAILABILITY_HOURS)
    counts = {}
    for row in cutoffs.itertuples(index=False):
        used = models.usable(games, row.season, row.week)
        if (
            used.season.ne(row.season).any()
            or used.week.ge(row.week).any()
            or (used.kickoff_utc + buffer > row.cutoff_utc).any()
        ):
            raise ValueError(f"Ineligible score at {row.season} week {row.week}")
        counts[f"{row.season}-{row.week}"] = len(used)
    return {"weeks": len(cutoffs), "usable_games_by_week": counts}


def check_variance_recipe(
    frame: pd.DataFrame, stored: pd.DataFrame, seasons: tuple[int, ...]
) -> dict:
    """The `_calibration_variance` recipe reproduces each stored variance and count."""
    out = {}
    for season in seasons:
        for target in ("margin", "total"):
            rows = stored.loc[stored.season.eq(season) & stored.target.eq(target)]
            if rows.variance.nunique() != 1 or rows.calibration_count.nunique() != 1:
                raise ValueError(f"{season} {target}: variance not constant")
            variance, count = _calibration_variance(frame, season=season, target=target)
            gap = abs(variance - float(rows.variance.iloc[0]))
            if gap > TOLERANCE or count != int(rows.calibration_count.iloc[0]):
                raise ValueError(
                    f"{season} {target}: variance recipe miss (gap {gap}, "
                    f"count {count} vs {int(rows.calibration_count.iloc[0])})"
                )
            out[f"{season}-{target}"] = {
                "variance": variance,
                "count": count,
                "gap": gap,
            }
    return out


def early_lineage(frame: pd.DataFrame, stored: pd.DataFrame) -> dict:
    """A miss confined to the early variance lineage only drops early P1."""
    try:
        return {
            "passed": True,
            **check_variance_recipe(frame, stored, WINDOWS["early"]),
        }
    except ValueError as error:
        return {"passed": False, "error": str(error)}


def check_early_v5(games: pd.DataFrame, stored: pd.DataFrame) -> dict:
    """Early V5 keys equal the replay keys; margin and total parity within 1e-9."""
    out = {"games": len(games)}
    if len(games) != EXPECTED_GAMES["early"][0]:
        raise ValueError("Early replay does not cover 2,542 games")
    for target in ("margin", "total"):
        paired = games[KEYS + [f"v5_{target}"]].merge(
            stored.loc[stored.target.eq(target), KEYS + ["prediction"]],
            on=KEYS,
            how="outer",
            validate="one_to_one",
            indicator=True,
        )
        if not paired._merge.eq("both").all():
            raise ValueError(f"Early V5 {target} game keys differ")
        gap = (paired[f"v5_{target}"] - paired.prediction).abs().to_numpy(float)
        if not np.isfinite(gap).all() or gap.max() > TOLERANCE:
            raise ValueError(f"Early V5 {target} parity failed: {gap.max()}")
        out[f"{target}_max_absolute_difference"] = float(gap.max())
    return out


def reproduce_p1(stored: pd.DataFrame, flags: pd.DataFrame) -> dict:
    """Published P1 on 2,264 decisive FBS-vs-FBS 2023-2025 games, probe clipping."""
    rows = stored.loc[stored.target.eq("margin") & stored.season.isin(P1_SEASONS)]
    rows = rows.merge(
        flags, on=["season", "game_id"], how="left", validate="one_to_one"
    )
    if rows.fbs.isna().any():
        raise ValueError("P1 games missing from the P3 FBS flags")
    rows = rows.loc[rows.fbs.astype(bool) & rows.actual.ne(0)]
    variance = rows.variance.to_numpy(float)
    if len(rows) != P1_GAMES or not (np.isfinite(variance) & (variance > 0)).all():
        raise ValueError(f"P1 needs {P1_GAMES} games with positive variance")
    p = stats.norm.cdf(rows.prediction.to_numpy(float) / np.sqrt(variance))
    y = rows.actual.gt(0).to_numpy(float)
    clipped = np.clip(p, P1_EPS, 1 - P1_EPS)
    loss = float(np.mean(-(y * np.log(clipped) + (1 - y) * np.log(1 - clipped))))
    score = float(np.mean((p - y) ** 2))
    if round(loss, 4) != P1_LOG_LOSS or round(score, 4) != P1_BRIER:
        raise ValueError(f"P1 reproduction failed: log loss {loss}, Brier {score}")
    return {"games": len(rows), "log_loss": loss, "brier": score}


def resolve_p3_source(argument: Path | None) -> Path:
    if argument is not None:
        return argument
    common = Path(
        _git("rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip()
    )
    return common.parent / P3_FALLBACK


def mirror_p3(root: Path, source: Path) -> Path:
    """Copy the frozen P3 file create-once into the mirror, SHA-checked both sides."""
    if _file_sha256(source) != P3_PIN["sha256"]:
        raise ValueError(f"P3 source SHA mismatch: {source}")
    destination = root / P3_PIN["path"]
    if not destination.exists():
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as stream:
            stream.write(source.read_bytes())
    return _verified_file(root, P3_PIN)


def check_p3_replay(replayed: pd.DataFrame, stored: pd.DataFrame) -> dict:
    paired = replayed.merge(
        stored,
        on=["season", "game_id"],
        how="outer",
        validate="one_to_one",
        indicator=True,
        suffixes=("", "_stored"),
    )
    if not paired._merge.eq("both").all() or len(paired) != 3483:
        raise ValueError("P3 replay keys differ from the frozen file")
    out = {"games": len(paired)}
    for arm in ("p3", "baseline"):
        gap = (paired[arm] - paired[f"{arm}_stored"]).abs().to_numpy(float)
        if not np.isfinite(gap).all() or gap.max() > TOLERANCE:
            raise ValueError(f"P3 replay {arm} parity failed: {gap.max()}")
        out[f"{arm}_max_absolute_difference"] = float(gap.max())
    return out


def _v5(root: Path, window: str) -> pd.DataFrame:
    return read_frame(
        _verified_file(root, V5_PINS[window]), V5_COLUMNS, WINDOWS[window]
    )


def preflight(root: Path, neutral_key: str, p3_source: Path | None = None) -> dict:
    commit = _require_clean()
    storage = _local_storage()
    early, headline = WINDOWS["early"], WINDOWS["headline"]

    # 1. Real-data checks without fitting any benchmark.
    neutral_ref, neutral = load_neutral(storage, neutral_key)
    inputs = load_inputs(root, neutral)
    games = models.validate_games(inputs.frame[models.INPUT_COLUMNS])
    cutoffs = check_cutoffs(games)
    synthetic = models.synthetic_invariance_check()
    baseline = load_baseline_frame(root)
    stored = {window: _v5(root, window) for window in WINDOWS}
    # 2-3. Variance recipe reference, then early V5 parity; any miss raises.
    recipe = check_variance_recipe(baseline.frame, stored["headline"], headline)
    early_v5 = check_early_v5(comparators(baseline.frame, early)[0], stored["early"])
    # 4. Early variance lineage, only after 2-3 pass.
    lineage = early_lineage(baseline.frame, stored["early"])
    # 5. P1 reproduction.
    flags = _load_frame(root, headline)
    p1 = reproduce_p1(
        stored["headline"],
        flags[["season", "game_id"]].assign(fbs=flags.FCS.eq(0)),
    )
    # 6. P3 mirror copy and replay parity, then the early replay.
    p3_path = mirror_p3(root, resolve_p3_source(p3_source))
    p3 = check_p3_replay(
        replay(root, list(headline))[["season", "game_id", "p3", "baseline"]],
        read_frame(p3_path, ["season", "game_id", "p3", "baseline"], headline),
    )
    early_p3 = replay(root, list(early))
    # 7. Input-hash receipt.
    for pin in S1_PINS.values():
        _verified_file(root, pin)
    input_sha256 = {
        ref["path"]: ref["sha256"]
        for ref in (
            *inputs.refs,
            *baseline.refs,
            *V5_PINS.values(),
            P3_PIN,
            *S1_PINS.values(),
        )
    }
    _no_2026(inputs.frame, baseline.frame, *stored.values(), early_p3)

    identity = f"simple-benchmarks-preflight-{commit[:12]}"
    prefix = f"{RUNS}/{identity}"
    receipts = {
        "cutoffs.json": {"eligibility": cutoffs, "synthetic_invariance": synthetic},
        "variance_recipe.json": recipe,
        "early_v5.json": early_v5,
        "early_variance_lineage.json": lineage,
        "p1.json": p1,
        "p3.json": p3,
        "input_hashes.json": input_sha256,
    }
    children = [
        storage.write(key=f"{prefix}/{name}", data=canonical_json(body))
        for name, body in receipts.items()
    ]
    children.append(
        storage.write(key=f"{prefix}/{EARLY_P3_FILE}", data=_parquet(early_p3))
    )
    metadata = {
        "commit": commit,
        "early_p1_available": lineage["passed"],
        "neutral_stage": {"key": neutral_ref.key, "sha256": neutral_ref.sha256},
        "module_sha256": _module_sha256(),
        "input_sha256": input_sha256,
    }
    stage = storage.publish_stage(
        stage="preflight", identity=identity, children=children, metadata=metadata
    )
    return {
        "stage_key": stage.key,
        "stage_sha256": stage.sha256,
        "early_p1_available": lineage["passed"],
    }


# ------------------------------------------------------------------ comparators
def training_means(history: pd.DataFrame, games: pd.DataFrame) -> pd.DataFrame:
    """Home/away means over all earlier regular-season games; total and margin."""
    out = []
    for season in sorted(games.season.unique()):
        train = history.loc[history.season.lt(season)]
        if train.empty:
            raise ValueError(f"No earlier games before {season}")
        home, away = float(train.home_points.mean()), float(train.away_points.mean())
        out.append(
            games.loc[games.season.eq(season), KEYS].assign(
                tm_home=home, tm_away=away, tm_total=home + away, tm_margin=home - away
            )
        )
    return pd.concat(out, ignore_index=True)


def base_rate(history: pd.DataFrame, seasons) -> dict[int, float]:
    """Home-win rate over strictly earlier seasons' decisive games."""
    out = {}
    for season in seasons:
        train = history.loc[
            history.season.lt(season) & history.home_points.ne(history.away_points)
        ]
        if train.empty:
            raise ValueError(f"No earlier decisive games before {season}")
        out[season] = float(train.home_points.gt(train.away_points).mean())
    return out


def p1_probability(games: pd.DataFrame, stored: pd.DataFrame) -> pd.Series:
    margin = stored.loc[stored.target.eq("margin"), KEYS + ["variance"]]
    rows = games[KEYS + ["v5_margin"]].merge(
        margin, on=KEYS, how="left", validate="one_to_one"
    )
    variance = rows.variance.to_numpy(float)
    if not (np.isfinite(variance) & (variance > 0)).all():
        raise ValueError("P1 needs finite, strictly positive variance on every game")
    return pd.Series(
        stats.norm.cdf(rows.v5_margin.to_numpy(float) / np.sqrt(variance)),
        index=games.index,
    )


# ------------------------------------------------------------------ metrics
TARGETS = ("team", "total", "margin")
POINT_COMPARISONS = {
    "ridge": {
        "team": ("v5", "tm", "control"),
        "total": ("v5", "tm", "s1", "control"),
        "margin": ("v5", "p3", "tm", "control"),
    },
    "elo": {"margin": ("v5", "p3", "ridge")},
    "control": {target: ("tm",) for target in TARGETS},
}
PROBABILITY_ARMS = {"elo": "elo_p", "p1": "p1", "base_rate": "base_rate"}
ROLE_ARMS = ("ridge", "control", "v5", "tm")


def team_error(rows: pd.DataFrame, arm: str) -> pd.Series:
    """Per-game mean of home and away absolute team-score errors."""
    home = (rows[f"{arm}_home"] - rows.home_points).abs()
    away = (rows[f"{arm}_away"] - rows.away_points).abs()
    return (home + away) / 2


def _point_errors(rows: pd.DataFrame) -> dict[str, dict[str, pd.Series]]:
    total = rows.home_points + rows.away_points
    margin = rows.home_points - rows.away_points
    arms = {arm for by in POINT_COMPARISONS.values() for c in by.values() for arm in c}
    arms |= set(POINT_COMPARISONS)
    errors: dict[str, dict[str, pd.Series]] = {target: {} for target in TARGETS}
    for arm in arms:
        if f"{arm}_home" in rows:
            errors["team"][arm] = team_error(rows, arm)
        if f"{arm}_total" in rows:
            errors["total"][arm] = (rows[f"{arm}_total"] - total).abs()
        if f"{arm}_margin" in rows:
            errors["margin"][arm] = (rows[f"{arm}_margin"] - margin).abs()
    return errors


def _value(x) -> float | None:
    return float(x) if np.isfinite(x) else None


def _blocks(rows: pd.DataFrame) -> np.ndarray:
    return (rows.season.astype(str) + "-" + rows.week.astype(str)).to_numpy()


def _compare(rows, benchmark, comparator, n_target, indices) -> dict:
    """Paired gain comparator loss minus benchmark loss on matched keys."""
    matched = benchmark.notna() & comparator.notna()
    out = {"n": int(matched.sum())}
    if out["n"] < 2:
        return out
    sub = rows.loc[matched]
    blocks = _blocks(sub)
    key = tuple(np.unique(blocks))
    if key not in indices:  # one matrix per key set, shared by every arm on it
        indices[key] = block_index_matrix(blocks, 2000, DEFAULT_SEED)
    gain = (comparator - benchmark).loc[matched]
    return {
        "benchmark_mean": float(benchmark.loc[matched].mean()),
        "comparator_mean": float(comparator.loc[matched].mean()),
        **paired_summary(
            gain, blocks, indices[key], sub.home_team, sub.away_team, n_target=n_target
        ),
    }


def population_metrics(rows: pd.DataFrame, n_targets: dict) -> dict:
    rows = rows.reset_index(drop=True)
    indices: dict = {}
    errors = _point_errors(rows)
    point = {
        benchmark: {
            target: {
                comparator: _compare(
                    rows,
                    errors[target][benchmark],
                    errors[target][comparator],
                    n_targets.get("points"),
                    indices,
                )
                for comparator in comparators_
            }
            for target, comparators_ in by_target.items()
        }
        for benchmark, by_target in POINT_COMPARISONS.items()
    }
    roles = {}
    for arm in ROLE_ARMS:
        roles[arm] = {}
        for side in ("home", "away"):
            error = (rows[f"{arm}_{side}"] - rows[f"{side}_points"]).dropna()
            roles[arm][side] = {
                "n": len(error),
                "mae": _value(error.abs().mean()) if len(error) else None,
                "signed_bias": _value(error.mean()) if len(error) else None,
            }
    decisive = rows.loc[rows.home_points.ne(rows.away_points)].reset_index(drop=True)
    y = decisive.home_points.gt(decisive.away_points).to_numpy(float)
    probability, prob_indices = {}, {}
    for name, score in (
        ("log_loss", lambda p: log_loss(p, y, DEFAULT_CLIP)),
        ("brier", lambda p: brier(p, y)),
    ):
        losses = {
            arm: pd.Series(score(decisive[column].to_numpy(float)))
            for arm, column in PROBABILITY_ARMS.items()
            if column in decisive
        }
        probability[name] = {
            comparator: _compare(
                decisive,
                losses["elo"],
                losses[comparator],
                n_targets.get("probability"),
                prob_indices,
            )
            for comparator in ("p1", "base_rate")
            if comparator in losses
        }
    return {
        "games": len(rows),
        "decisive_games": len(decisive),
        "ties_removed_from_probability": len(rows) - len(decisive),
        "games_by_season": {
            str(s): int(n) for s, n in rows.season.value_counts().sort_index().items()
        },
        "point_mae_gains": point,
        "roles": roles,
        "probability_gains": probability,
    }


def integrity_failure(populations: dict) -> dict:
    """Control beating the training mean with block CI lower bound above zero."""
    triggered = [
        f"{name}:{target}"
        for name, metrics_ in populations.items()
        for target in TARGETS
        if metrics_["point_mae_gains"]["control"][target]["tm"].get(
            "block_ci95", [0.0]
        )[0]
        > 0
    ]
    return {"integrity_failure": bool(triggered), "triggered_by": triggered}


def metrics(
    predictions: pd.DataFrame,
    window: str,
    n_targets: dict,
    early_p1_available: bool,
    neutral_status: dict,
) -> dict:
    populations = {
        name: population_metrics(rows, n_targets if name == "fbs_fbs" else {})
        for name, rows in predictions.groupby("population")
    }
    fcs = predictions.loc[predictions.population.eq("fbs_fcs")]
    return {
        "window": window,
        "seasons": list(WINDOWS[window]),
        "early_p1_available": early_p1_available,
        "p1_scored": "p1" in predictions,
        "n_targets": n_targets,
        "populations": populations,
        "fbs_fcs_by_opponent_class": {
            name: population_metrics(rows, {})
            for name, rows in fcs.groupby("fcs_opponent_class")
        },
        **integrity_failure(populations),
        "neutral_disclosure": {
            "status_counts": neutral_status,
            "note": "Benchmarks use verified neutral sites only (unknown and "
            "conflicting games keep the scheduled home role); V5 carries no venue "
            "information, so every benchmark-vs-V5 comparison is asymmetric.",
        },
    }


# ------------------------------------------------------------------ power
def _proxy(diff: pd.Series, rows: pd.DataFrame, n_target: int) -> dict:
    blocks = _blocks(rows)
    se = block_bootstrap(diff, blocks, block_index_matrix(blocks, 2000, DEFAULT_SEED))[
        "se"
    ]
    return {
        "n": len(diff),
        "mean_diff": float(diff.mean()),
        "per_game_sd": float(diff.std(ddof=1)),
        "season_week_block_se": se,
        "mde_at_observed_n": mde(se, len(diff)),
        "mde_projected": mde(se, len(diff), n_target),
        "n_target": n_target,
    }


def power(root: Path, preflight_key: str | None = None) -> dict:
    """Proxy power on early FBS-vs-FBS from V5 and simple references; fits nothing."""
    storage = _local_storage()
    if preflight_key is None:
        commit = _git("rev-parse", "HEAD").decode().strip()
        preflight_key = (
            f"{RUNS}/simple-benchmarks-preflight-{commit[:12]}/preflight.json"
        )
    _, payload = load_stage(storage, preflight_key)
    available = payload["metadata"]["early_p1_available"]
    baseline = load_baseline_frame(root)
    history = baseline.frame
    games, _ = comparators(history, WINDOWS["early"])
    games = games.loc[population(games).eq("fbs_fbs")].reset_index(drop=True)
    games = games.merge(training_means(history, games), on=KEYS, validate="one_to_one")
    n_points = EXPECTED_GAMES["headline"][1]
    out = {
        "basis": "proxy: V5 minus training-mean absolute error, early FBS-vs-FBS; "
        "no benchmark fitted",
        "early_p1_available": available,
        "team": _proxy(
            team_error(games, "v5") - team_error(games, "tm"), games, n_points
        ),
    }
    for target, actual in (
        ("total", games.home_points + games.away_points),
        ("margin", games.home_points - games.away_points),
    ):
        diff = (games[f"v5_{target}"] - actual).abs() - (
            games[f"tm_{target}"] - actual
        ).abs()
        out[target] = _proxy(diff, games, n_points)
    if available:
        decisive = games.loc[games.home_points.ne(games.away_points)].reset_index(
            drop=True
        )
        y = decisive.home_points.gt(decisive.away_points).to_numpy(float)
        p1 = p1_probability(decisive, _v5(root, "early"))
        rate = decisive.season.map(base_rate(history, WINDOWS["early"]))
        diff = pd.Series(
            log_loss(p1.to_numpy(), y, DEFAULT_CLIP)
            - log_loss(rate.to_numpy(float), y, DEFAULT_CLIP)
        )
        headline = history.loc[history.season.isin(HEADLINE)]
        n_decisive = int(
            (
                headline.home_fbs
                & headline.away_fbs
                & headline.home_points.ne(headline.away_points)
            ).sum()
        )
        out["log_loss_p1_vs_base_rate"] = _proxy(diff, decisive, n_decisive)
    return out


# ------------------------------------------------------------------ score
def _check_modules(config: dict, preflight_meta: dict) -> dict[str, str]:
    if set(config["modules"]) != set(MODULES):
        raise ValueError("CONFIG modules must name exactly the two benchmark modules")
    disk = _module_sha256()
    for path in MODULES:
        head = sha256(_git("show", f"HEAD:{path}"))
        if not (
            disk[path]
            == config["modules"][path]
            == preflight_meta["module_sha256"][path]
            == head
        ):
            raise ValueError(f"Module SHA mismatch for {path}")
    return disk


def _window_predictions(
    root: Path,
    storage: ResearchStorage,
    inputs: Inputs,
    window: str,
    preflight_payload: dict,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    seasons = WINDOWS[window]
    history = inputs.frame.loc[inputs.frame.season.le(max(seasons))].reset_index(
        drop=True
    )
    fit_input = history[models.INPUT_COLUMNS]
    ridge, ridge_fits = models.ridge_forecasts(fit_input)
    control, control_fits = models.ridge_forecasts(
        fit_input, permutation_seed=models.PERMUTATION_SEED
    )
    elo, elo_slopes = models.elo_forecasts(fit_input)

    games = history.loc[history.season.isin(seasons)].reset_index(drop=True)
    for arm, forecasts in (("ridge", ridge), ("control", control)):
        games = games.merge(
            forecasts[KEYS + ["home", "away"]].rename(
                columns={"home": f"{arm}_home", "away": f"{arm}_away"}
            ),
            on=KEYS,
            how="left",
            validate="one_to_one",
        )
        games[f"{arm}_total"] = games[f"{arm}_home"] + games[f"{arm}_away"]
        games[f"{arm}_margin"] = games[f"{arm}_home"] - games[f"{arm}_away"]
    games = games.merge(
        elo[KEYS + ["d", "p", "margin"]].rename(
            columns={"d": "elo_d", "p": "elo_p", "margin": "elo_margin"}
        ),
        on=KEYS,
        how="left",
        validate="one_to_one",
    )
    baseline = load_baseline_frame(root)
    v5, _ = comparators(baseline.frame, seasons)
    games = games.merge(
        v5[KEYS + ["v5_home", "v5_away", "v5_total", "v5_margin", "train_mean_total"]],
        on=KEYS,
        how="left",
        validate="one_to_one",
    )
    games = games.merge(training_means(history, games), on=KEYS, validate="one_to_one")
    if (games.tm_total - games.train_mean_total).abs().max() > TOLERANCE:
        raise ValueError("Training-mean total differs from the baseline fold")
    if window == "headline" or preflight_payload["metadata"]["early_p1_available"]:
        games["p1"] = p1_probability(games, _v5(root, window))
    games["base_rate"] = games.season.map(base_rate(history, seasons))
    if window == "headline":
        p3 = read_frame(
            _verified_file(root, P3_PIN), ["season", "game_id", "p3"], seasons
        )
    else:
        p3 = pd.read_parquet(
            io.BytesIO(stage_child(storage, preflight_payload, EARLY_P3_FILE)),
            columns=["season", "game_id", "p3"],
        )
    games = games.merge(
        p3.rename(columns={"p3": "p3_margin"}),
        on=["season", "game_id"],
        how="left",
        validate="one_to_one",
    )
    s1 = read_frame(_verified_file(root, S1_PINS[window]), KEYS + ["s1_total"], seasons)
    games = games.merge(s1, on=KEYS, how="left", validate="one_to_one")

    arms = [
        f"{arm}_{part}"
        for arm in ("ridge", "control", "v5", "tm")
        for part in ("home", "away", "total", "margin")
    ]
    arms += ["elo_d", "elo_p", "elo_margin", "p3_margin", "s1_total"]
    arms += [c for c in ("p1", "base_rate", "train_mean_total") if c in games]
    if not np.isfinite(games[arms].to_numpy(float)).all():
        raise ValueError("Nonfinite or missing prediction in the window")
    expected = EXPECTED_GAMES[window]
    if (len(games), int(games.population.eq("fbs_fbs").sum())) != expected:
        raise ValueError(f"{window} counts differ from {expected}")
    _no_2026(games)
    fits = pd.concat(
        [
            ridge_fits.assign(model="ridge"),
            control_fits.assign(model="ridge_permuted"),
            elo_slopes.assign(model="elo_slope"),
        ],
        ignore_index=True,
    )
    return games.sort_values(KEYS, ignore_index=True), fits


def score(window: str, root: Path) -> dict:
    if window not in WINDOWS:
        raise ValueError(f"Unknown window {window!r}")
    commit = _require_clean()
    storage = _local_storage()
    if not CONFIG.exists():
        raise RuntimeError(f"Missing {CONFIG}")
    config = json.loads(CONFIG.read_text())
    neutral_ref, neutral = load_neutral(
        storage, config["neutral_stage"]["key"], config["neutral_stage"]["sha256"]
    )
    preflight_ref, preflight_payload = load_stage(
        storage, config["preflight_stage"]["key"], config["preflight_stage"]["sha256"]
    )
    meta = preflight_payload["metadata"]
    if meta["neutral_stage"] != {"key": neutral_ref.key, "sha256": neutral_ref.sha256}:
        raise ValueError("Preflight used a different neutral stage")
    module_sha256 = _check_modules(config, meta)
    run_id = f"simple-benchmarks-{window}-{commit[:12]}"
    protocol_bytes = ledger.git_protocol_reader(commit)
    protocol_id = yaml.safe_load(protocol_bytes)["protocol_id"]
    looks = ledger.read_all(storage, protocol_id)
    if any(entry["run_id"] == run_id for entry in looks):
        raise ValueError(f"{run_id} already registered a look; refusing a re-run")
    models.synthetic_invariance_check()
    inputs = load_inputs(root, neutral)

    family = [e["run_id"] for e in looks if e["family"] == FAMILY]
    if window == "early" and family:
        raise ValueError(f"Early look needs an empty family, found {family}")
    if window == "headline" and not (
        len(family) == 1 and family[0].startswith("simple-benchmarks-early-")
    ):
        raise ValueError(f"Headline look needs exactly the early look, found {family}")
    seasons = WINDOWS[window]
    prefix = f"{RUNS}/{run_id}/"
    hashes = {
        "module_sha256": module_sha256,
        "input_and_recipe_sha256": meta["input_sha256"],
        "neutral_stage": config["neutral_stage"],
        "preflight_stage": config["preflight_stage"],
    }
    look = ledger.append(
        storage,
        ledger.LedgerEntry(
            run_id=run_id,
            commit=commit,
            protocol_hash=sha256(protocol_bytes),
            family=FAMILY,
            arm="ridge_elo",
            look_count=len(looks) + 1,
            protocol_id=protocol_id,
            metadata={
                "window": window,
                "seasons": list(seasons),
                "populations": ["fbs_fbs", "fbs_fcs"],
                "control_arms": ["ridge_permuted", "training_mean"],
                "contract_results": CONTRACT,
                "output_prefix": prefix,
                **hashes,
            },
        ),
    )
    after = [
        e["run_id"]
        for e in ledger.read_all(storage, protocol_id)
        if e["family"] == FAMILY
    ]
    if after != family + [run_id]:
        raise RuntimeError("Ledger family did not gain exactly this look")

    predictions, fits = _window_predictions(
        root, storage, inputs, window, preflight_payload
    )
    headline = inputs.frame.loc[inputs.frame.season.isin(HEADLINE)]
    n_targets = {
        "points": EXPECTED_GAMES["headline"][1],
        "probability": int(
            (
                headline.population.eq("fbs_fbs")
                & headline.home_points.ne(headline.away_points)
            ).sum()
        ),
    }
    status = neutral.loc[neutral.season.isin(seasons)].status.value_counts()
    neutral_status = {s: int(status.get(s, 0)) for s in STATUSES}
    available = bool(meta["early_p1_available"]) if window == "early" else True
    # Saved before metrics, so a metrics failure cannot lose the registered fits.
    children = [
        storage.write(key=f"{prefix}predictions.parquet", data=_parquet(predictions)),
        storage.write(key=f"{prefix}fits.parquet", data=_parquet(fits)),
    ]
    summary = metrics(predictions, window, n_targets, available, neutral_status)
    children.append(
        storage.write(key=f"{prefix}metrics.json", data=canonical_json(summary))
    )
    stage = storage.publish_stage(
        stage="scoring",
        identity=run_id,
        children=children,
        metadata={"ledger_look": look.as_dict(), "commit": commit, **hashes},
    )
    return {
        "run_id": run_id,
        "outputs": [ref.as_dict() for ref in (*children, stage)],
        "ledger_look": look.as_dict(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "build-neutral-site", help="build and pin the neutral-site table"
    )
    check = commands.add_parser(
        "preflight", help="receipts before any look; fits no benchmark"
    )
    check.add_argument("--neutral-stage", required=True)
    check.add_argument("--p3-source", type=Path)
    proxy = commands.add_parser(
        "power", help="proxy power; fits nothing, writes nothing"
    )
    proxy.add_argument("--preflight-stage")
    run = commands.add_parser("score", help="register a ledger look and score")
    run.add_argument("--window", choices=sorted(WINDOWS), required=True)
    args = parser.parse_args()
    root = Path(os.environ["CFB_LAB_LOCAL_ROOT"]).expanduser()
    if args.command == "build-neutral-site":
        result = build_neutral_site(root)
    elif args.command == "preflight":
        result = preflight(root, args.neutral_stage, args.p3_source)
    elif args.command == "power":
        result = power(root, args.preflight_stage)
    else:
        result = score(args.window, root)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
