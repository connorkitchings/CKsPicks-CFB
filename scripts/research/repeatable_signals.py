"""V6 Increment 3: repeatable scoring signals screen (E1 reliability, E2 validity).

Contract: docs/plans/2026-12-02/repeatable-signals-brief.md.

    zsh scripts/ops/with_preview_env.sh uv run python -m \
        scripts.research.repeatable_signals mirror-silver
    uv run python -m scripts.research.repeatable_signals preflight [--audit-source DIR]
    uv run python -m scripts.research.repeatable_signals power [--preflight-stage KEY]
    uv run python -m scripts.research.repeatable_signals score

Every source is filtered to 2015-2019 and 2021 before rows are decoded. `preflight`
and `power` fit no challenger. `score` registers the family's single ledger look
before any challenger statistic and writes create-once lab outputs. Local lab
storage only.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import sys
from dataclasses import asdict, replace
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import yaml

from cks_picks_cfb.charts.adjusted_epa import (
    _SIGN,
    TeamGameValue,
    adjust_team_game_values,
)
from cks_picks_cfb.data.lake import DatasetRef, read_dataset
from cks_picks_cfb.data.play_filters import scrimmage_play_mask
from cks_picks_cfb.preseason_features import canonical_team
from cks_picks_cfb.ratings.possession_measurements import build_possession_ledger
from cks_picks_cfb.ratings_lab import ledger
from cks_picks_cfb.ratings_lab.artifacts import (
    LocalLabStore,
    ReadOnlySource,
    canonical_json,
    sha256,
)
from cks_picks_cfb.ratings_lab.contracts import Game
from cks_picks_cfb.ratings_lab.reanchoring import filter_cutoff_games
from cks_picks_cfb.ratings_lab.scoring import DEFAULT_SEED, block_index_matrix, mde
from scripts.research import simple_benchmarks as benchmarks
from scripts.research.prepare_totals_drive_sample import (
    measure_drives,
    reconcile_and_count,
)
from scripts.research.replay_frozen_p3 import REFERENCE, _verified_file

SEASONS = (2015, 2016, 2017, 2018, 2019, 2021)
MAX_SEASON = 2021
HELD_OUT = (2016, 2017, 2018, 2019, 2021)
NOMINATION = (2018, 2019, 2021)
CHECKPOINTS = (2, 4, 6, 8)
RELIABILITY_CHECKPOINTS = (8, 4)
MIN_TARGET_GAMES = 3
UNITS = ("offense", "defense")
UNIT_CODE = {"offense": 0, "defense": 1}
OTHER = {"offense": "defense", "defense": "offense"}
# Added to a numerator as direction * s * h * den, as in adjust_team_game_values.
DIRECTION = {"offense": -1.0, "defense": 1.0}
INCUMBENT = "ppp"
SCREENED = (
    "ypp",
    "epa_per_play",
    "success_rate",
    "opportunity_creation",
    "finishing",
    "interceptions_per_dropback",
    "fumbles_lost_per_play",
)
CONTEXT = ("starting_field_position",)
MEASURES = (INCUMBENT, *SCREENED, *CONTEXT)
# ratings_lab.measurements success thresholds, share of needed yards by down.
SUCCESS_SHARE = {1: 0.50, 2: 0.70, 3: 1.00, 4: 1.00}
ZERO, UNRESOLVED, PPA = "zero_denominator", "unresolved_attribution", "missing_ppa"
RECONCILE, LATER = "failed_reconciliation", "insufficient_later_games"
CUMULATIVE = "cumulative_rule"
REPLICATES = 2000
CONTROL_SEED = 20261204
DELTA, ALPHA = 0.01, 0.05
COVERAGE_POOLED, COVERAGE_CHECKPOINT = 0.70, 0.50
INDEPENDENT = "FBS Independents"
EXPECTED_GAMES = (5037, 4378)  # 2015-2019 and 2021 regular season, FBS-vs-FBS

FAMILY = "v6_repeatable_signals"
ARM = "measurement_screen"
CONTROL_ARM = "within_season_checkpoint_permutation"
CONTRACT = "docs/plans/2026-12-02/repeatable-signals-brief.md#results"
CONFIG = ledger.REPO_ROOT / "conf/research/offseason_2027/repeatable_signals.json"
MODULES = ("scripts/research/repeatable_signals.py",)
RUNS = benchmarks.RUNS
GAME = ["season", "game_id"]
KEYS = ["season", "week", "game_id"]
FRAME_COLUMNS = [*KEYS, "kickoff_utc", "home_team", "away_team"] + [
    "outcome_valid",
    "home_points",
    "away_points",
]
GAMES_FILE, VALUES_FILE = "games.parquet", "team_game_values.parquet"
GOLDEN_TEST = (
    "tests/test_charts_module.py::"
    "test_adjusted_epa_window_equals_the_pre_extraction_golden_snapshot"
)
EXPOSURE = (
    "2018, 2019 and 2021 were the evaluation window of Increment 1 (look 1) and "
    "Increment 2 (look 3).",
    "The November baseline audit correlated earlier possession counts with final "
    "totals on 2016-2019 and 2021.",
    "Closed V6's four- and five-factor stages evaluated related measurement "
    "families at the game level.",
)

_pin = benchmarks._pin
_REBUILD = "source/rebuild/6a/6a-rebuild-w5-20261007-r2"
ROOT_MANIFEST = _pin(
    f"{_REBUILD}/root-manifest.json",
    "7865d35336b039f8983ee235c6855d2795a9b35233a779a7a67a959aee89d9b0",
)
SILVER_SUMMARY = _pin(
    f"{_REBUILD}/silver/summary.json",
    "06aa324f7092b6b3660947dc234d15d20f3436c7103a198877c24da5ea1cef75",
)
NEUTRAL_STAGE = {
    "key": f"{RUNS}/simple-benchmarks-neutral-site-773ee2b62d74694a/neutral-site.json",
    "sha256": "0c926e5f6989e76f8b47c7c7b175712e8c0c9c80d4b4e67d1fb6385952d1ea01",
}
DATASETS = {"byplay": "byplay_v1", "drives": "drives_v1"}
SILVER_MIRROR = "source/silver-mirror"
AUDIT_FALLBACK = ".worktrees/model-head-start-evidence/totals/output"
AUDIT_MIRROR = "source/model-head-start-evidence/totals"
AUDIT_PINS = {
    "drive_audit.parquet": "4cf742b34130c823271ab9c63962c1411f9d0f44b2ee319fed35620c085bdb00",
    "inputs.json": "c87e1ed34d0c1a541c8826dd428a96c20ad1a4d6139bbe3143b999e806b6c965",
}
PARITY = [
    "eligible_drives",
    "opportunity_known_drives",
    "opportunities",
    "opportunities_with_known_points",
    "starts",
    "scoring_drives",
    "points",
]


# ------------------------------------------------------------------ plumbing
def _module_sha256() -> dict[str, str]:
    return {path: benchmarks._file_sha256(ledger.REPO_ROOT / path) for path in MODULES}


def _require_screen_seasons(seasons) -> None:
    if outside := sorted(set(map(int, seasons)) - set(SEASONS)):
        raise ValueError(f"Seasons outside 2015-2019 and 2021 refused: {outside}")


def read_screen_rows(source, columns: list[str] | None = None) -> pd.DataFrame:
    """Rows with season <= 2021: pyarrow drops later rows before conversion; 2020 refused."""
    frame = pq.read_table(
        source, columns=columns, filters=[("season", "<=", MAX_SEASON)]
    ).to_pandas()
    _require_screen_seasons(frame.season)
    return frame


def _check_partition(source, season: int) -> None:
    """Decode only the season column; the partition must hold exactly one season."""
    seasons = set(
        pq.read_table(source, columns=["season"]).column("season").to_pylist()
    )
    if seasons != {season}:
        raise ValueError(f"Partition seasons {sorted(seasons)} are not {{{season}}}")


def _join(left: pd.DataFrame, right: pd.DataFrame, on: list[str], name: str):
    joined = left.merge(
        right, on=on, how="outer", validate="one_to_one", indicator=True
    )
    if not joined.pop("_merge").eq("both").all():
        raise ValueError(f"{name} keys differ from the regular-season keys")
    return joined


def _json(value):
    """JSON-safe copy: numpy scalars to Python, non-finite floats to None."""
    if isinstance(value, dict):
        return {str(key): _json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json(item) for item in value]
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        return float(value) if np.isfinite(value) else None
    return value


# ------------------------------------------------------------------ pinned inputs
def load_neutral(storage) -> tuple:
    ref, payload = benchmarks.load_stage(
        storage, NEUTRAL_STAGE["key"], NEUTRAL_STAGE["sha256"]
    )
    child = benchmarks.stage_child(storage, payload, benchmarks.NEUTRAL_FILE)
    table = read_screen_rows(io.BytesIO(child), ["season", "game_id", "status"])
    if not table.status.isin(["neutral", "non_neutral"]).all():
        raise ValueError("Neutral-site status unknown or conflicting for a screen key")
    return ref, table


def load_games(root: Path, neutral: pd.DataFrame) -> tuple[pd.DataFrame, list[dict]]:
    """Regular-season game table: keys, teams, kickoff, population, venue, conference.

    Final points are kept only for score reconciliation and the exclusion check.
    """
    manifest = json.loads(REFERENCE.read_text())["inputs"]
    teams = {season: manifest["teams"][str(season)] for season in SEASONS}
    population_pins = [
        benchmarks.CLASSIFICATION,
        benchmarks.GAME_POPULATION,
        benchmarks.QUARANTINE,
    ]
    refs = [
        manifest["features"],
        manifest["postseason"],
        *teams.values(),
        *population_pins,
    ]
    paths = {ref["path"]: _verified_file(root, ref) for ref in refs}
    games = read_screen_rows(paths[manifest["features"]["path"]], FRAME_COLUMNS)
    postseason = json.loads(paths[manifest["postseason"]["path"]].read_text())
    excluded = {tuple(key) for key in postseason}
    games = games.loc[[key not in excluded for key in zip(games.season, games.game_id)]]
    if games.duplicated(GAME).any():
        raise ValueError("Duplicate regular-season game keys")
    if json.loads(paths[benchmarks.QUARANTINE["path"]].read_text())["games"]:
        raise ValueError("Crosswalk quarantine is not empty")
    crosswalk = read_screen_rows(
        paths[benchmarks.GAME_POPULATION["path"]], [*KEYS, "population"]
    )
    games = _join(games, crosswalk, KEYS, "Crosswalk")
    games = _join(games, neutral[[*GAME, "status"]], GAME, "Neutral-site")
    games["neutral"] = games.pop("status").eq("neutral")
    fbs = games.population.eq("fbs_fbs")
    if (len(games), int(fbs.sum())) != EXPECTED_GAMES:
        raise ValueError(f"Expected {EXPECTED_GAMES} regular-season and FBS games")
    if not isinstance(games.kickoff_utc.dtype, pd.DatetimeTZDtype):
        raise ValueError("Kickoffs must be timezone-aware")
    conferences = {}
    for season, ref in teams.items():
        for record in json.loads(paths[ref["path"]].read_text()):
            if record.get("classification") == "fbs":
                team = canonical_team(record["school"])
                conferences.setdefault((season, team), record.get("conference"))
    for side in ("home", "away"):
        keys = zip(games.season, games[f"{side}_team"])
        games[f"{side}_conference"] = [conferences.get(key) for key in keys]
        if games.loc[fbs, f"{side}_conference"].isna().any():
            raise ValueError("FBS team without a conference in the season team list")
    return games.sort_values(KEYS, ignore_index=True), refs


def silver_refs(root: Path) -> dict[int, dict[str, DatasetRef]]:
    """Pinned byplay and drives partitions per screen season, from the Silver summary."""
    manifest = json.loads(_verified_file(root, ROOT_MANIFEST).read_bytes())
    summary = json.loads(_verified_file(root, SILVER_SUMMARY).read_bytes())
    prefix = f"rebuild/6a/{manifest['run_id']}"
    if manifest["objects"][f"{prefix}/silver/summary.json"] != SILVER_SUMMARY["sha256"]:
        raise ValueError("Silver summary hash differs from the rebuild root")
    refs: dict[int, dict[str, DatasetRef]] = {}
    for entry in summary["seasons"]:
        season = int(entry["season"])
        if season not in SEASONS:
            continue  # 2022+ partitions are never followed
        refs[season] = {}
        for dataset, schema in DATASETS.items():
            ref = DatasetRef(**entry["datasets"][dataset]["ref"])
            if ref.schema_version != schema or (
                manifest["objects"].get(ref.uri) != ref.content_sha
            ):
                raise ValueError(
                    f"{season} {dataset} ref differs from the rebuild root"
                )
            refs[season][dataset] = ref
    if set(refs) != set(SEASONS):
        raise ValueError("Silver summary lacks a screen season")
    return refs


def _mirror_pin(ref: DatasetRef) -> dict[str, str]:
    path = f"{SILVER_MIRROR}/{ref.dataset}/{ref.content_sha}.parquet"
    return _pin(path, ref.content_sha)


def mirror_silver(root: Path, seasons: tuple[int, ...] = SEASONS) -> dict:
    """Receipt 1: read-only Preview reads of pinned partitions, mirrored create-once."""
    from scripts.research.build_classification_crosswalk import _lake_source

    _require_screen_seasons(seasons)
    lake = _lake_source()  # exits naming the unset variables; never prints values
    storage = benchmarks._local_storage()
    refs = silver_refs(root)
    receipt: dict[str, dict] = {}
    for season in seasons:
        for dataset, ref in refs[season].items():
            pin = _mirror_pin(ref)
            destination = root / pin["path"]
            if not destination.exists():
                payload = lake.read_bytes(ref.uri)
                if sha256(payload) != ref.content_sha:
                    raise ValueError(f"{season} {dataset} content SHA mismatch")
                _check_partition(io.BytesIO(payload), season)
                destination.parent.mkdir(parents=True, exist_ok=True)
                with destination.open("xb") as stream:
                    stream.write(payload)
            _verified_file(root, pin)
            receipt.setdefault(str(season), {})[dataset] = {**asdict(ref), **pin}
    body = {"schema_version": "repeatable_signals_silver_mirror_v1", "mirror": receipt}
    identity = sha256(canonical_json(body))[:16]
    child = storage.write(
        key=f"{RUNS}/repeatable-signals-silver-mirror-{identity}/receipt.json",
        data=canonical_json(body),
    )
    stage = storage.publish_stage(
        stage="silver-mirror",
        identity=f"repeatable-signals-silver-mirror-{identity}",
        children=[child],
        metadata=body,
    )
    return {"stage_key": stage.key, "stage_sha256": stage.sha256, **body}


def read_mirrored(root: Path, ref: DatasetRef, season: int) -> pd.DataFrame:
    """Mirrored partition: file SHA, then season column, then read_dataset."""
    pin = _mirror_pin(ref)
    _check_partition(_verified_file(root, pin), season)
    return read_dataset(
        ReadOnlySource(LocalLabStore(root)), replace(ref, uri=pin["path"])
    )


def resolve_audit_source(argument: Path | None) -> Path:
    if argument is not None:
        return argument
    common = benchmarks._git("rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(common.decode().strip()).parent / AUDIT_FALLBACK


def mirror_audit(root: Path, source: Path) -> dict[str, Path]:
    """Copy the November audit files create-once under their hashes, SHA-checked."""
    for name, digest in AUDIT_PINS.items():
        if benchmarks._file_sha256(source / name) != digest:
            raise ValueError(f"Audit source SHA mismatch: {source / name}")
    out = {}
    for name, digest in AUDIT_PINS.items():
        pin = _pin(f"{AUDIT_MIRROR}/{digest}/{name}", digest)
        destination = root / pin["path"]
        if not destination.exists():
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("xb") as stream:
                stream.write((source / name).read_bytes())
        out[name] = _verified_file(root, pin)
    return out


def check_audit_inputs(audit_inputs: dict, refs: dict, forecast_sha: str) -> None:
    """The audit was built from the same rebuild, Silver summary and byplay refs."""
    expected = {
        "forecast_frame_sha256": forecast_sha,
        "rebuild_root_sha256": ROOT_MANIFEST["sha256"],
        "silver_summary_sha256": SILVER_SUMMARY["sha256"],
    }
    for name, digest in expected.items():
        if audit_inputs[name] != digest:
            raise ValueError(f"Drive audit {name} differs from the pin")
    for season in SEASONS:
        if audit_inputs["byplay"][str(season)] != asdict(refs[season]["byplay"]):
            raise ValueError(f"Drive audit byplay ref differs for {season}")


# ------------------------------------------------------------------ team-game values
def season_team_games(
    season_games: pd.DataFrame, plays: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """V5 ledgers and the November drive audit rules for one season's games."""
    plays = plays.loc[plays.game_id.isin(season_games.game_id)]
    possessions, events = build_possession_ledger(
        byplay=plays, population=season_games[[*GAME, "week", "kickoff_utc"]]
    )
    finals = season_games.loc[season_games.outcome_valid.eq(True)]
    drives = reconcile_and_count(
        measure_drives(plays, possessions, events), events, finals
    )
    return team_game_values(season_games, plays, events, drives), drives


def team_game_values(
    games: pd.DataFrame, plays: pd.DataFrame, events: pd.DataFrame, drives: pd.DataFrame
) -> pd.DataFrame:
    """Per game and offense team: numerator, denominator and missing cause per measure."""
    keys = [*GAME, "team"]
    base = pd.concat(
        games[[*GAME, f"{side}_team"]].set_axis(keys, axis=1)
        for side in ("home", "away")
    ).set_index(keys)

    plays = plays.assign(team=plays.offense.map(canonical_team))
    snaps = plays.loc[scrimmage_play_mask(plays)]

    def number(column: str) -> pd.Series:
        return pd.to_numeric(snaps[column], errors="coerce")

    down, to_first, to_goal = (
        number("down"),
        number("yards_to_first"),
        number("yards_to_goal"),
    )
    gained, ppa, dropback = (
        number("yards_gained"),
        number("ppa"),
        number("dropback").eq(1),
    )
    goal_to_go = (to_first <= 0) | ((to_goal > 0) & (to_first >= to_goal))
    needed = to_goal.where(goal_to_go, to_first)
    valid = down.between(1, 4) & needed.gt(0) & gained.notna()
    play = (
        snaps[keys]
        .assign(
            plays=1,
            yards=gained,
            ppa=ppa,
            bad_ppa=~np.isfinite(ppa),
            valid=valid,
            success=valid & (gained >= down.map(SUCCESS_SHARE) * needed),
            dropbacks=dropback,
            interceptions=dropback & number("interception_turnover").eq(1),
            fumbles=number("fumble_turnover").eq(1),
        )
        .groupby(keys)
        .sum()
    )
    drive = (
        drives.rename(columns={"offense": "team"})
        .groupby(keys)[
            [
                "eligible_drives",
                "opportunity_known_drives",
                "opportunities",
                "opportunities_with_known_points",
                "opportunity_points",
                "starts",
                "start_yards",
            ]
        ]
        .sum()
    )
    points = (
        events.loc[events.scoring_category.eq("eligible_regulation_offense")]
        .groupby(keys)
        .score_increment.sum()
        .to_frame("points")
    )
    table = base.join([play, drive, points]).fillna(0)
    unresolved_keys = events.loc[events.scoring_category.eq("unresolved"), keys]
    unresolved = pd.Series(
        table.index.isin(pd.MultiIndex.from_frame(unresolved_keys)), index=table.index
    )
    unknown_points = table.opportunities_with_known_points < table.opportunities

    out = pd.DataFrame(index=table.index)

    def put(measure: str, numerator: str, denominator: str, *causes) -> None:
        out[f"{measure}_num"] = table[numerator].astype(float)
        out[f"{measure}_den"] = table[denominator].astype(float)
        why = pd.Series(None, index=table.index, dtype=object)
        for mask, reason in reversed([(table[denominator].le(0), ZERO), *causes]):
            why = why.mask(mask, reason)
        out[f"{measure}_why"] = why

    put(INCUMBENT, "points", "eligible_drives", (unresolved, UNRESOLVED))
    put("ypp", "yards", "plays")
    put("epa_per_play", "ppa", "plays", (table.bad_ppa.gt(0), PPA))
    put("success_rate", "success", "valid")
    put("opportunity_creation", "opportunities", "opportunity_known_drives")
    put(
        "finishing",
        "opportunity_points",
        "opportunities",
        (unknown_points & unresolved, UNRESOLVED),
        (unknown_points, RECONCILE),
    )
    put("interceptions_per_dropback", "interceptions", "dropbacks")
    put("fumbles_lost_per_play", "fumbles", "plays")
    put("starting_field_position", "start_yards", "starts")
    # The November cumulative rule: any undeterminable drive or unknown points.
    out["finishing_poison"] = unknown_points | (
        table.eligible_drives != table.opportunity_known_drives
    )
    return out.reset_index()


def _sides(games: pd.DataFrame) -> pd.DataFrame:
    """One row per game and participating team, with the team's own venue sign."""
    return pd.concat(
        games[[*KEYS, "kickoff_utc", "population"]].assign(
            team=games[f"{side}_team"],
            opponent=games[f"{other}_team"],
            site=np.where(games.neutral, "neutral", side),
            conference=games[f"{side}_conference"],
            points=games[f"{side}_points"],
            game_total=games.home_points + games.away_points,
        )
        for side, other in (("home", "away"), ("away", "home"))
    ).sort_values([*GAME, "team"], ignore_index=True)


def unit_values(team_games: pd.DataFrame, games: pd.DataFrame) -> pd.DataFrame:
    """Offense and defense team-game rows; a defense row holds the opponent's offense."""
    sides = _sides(games)
    offense = sides.merge(team_games, on=[*GAME, "team"], validate="one_to_one")
    defense = sides.merge(
        team_games.rename(columns={"team": "opponent"}),
        on=[*GAME, "opponent"],
        validate="one_to_one",
    )
    values = pd.concat([offense.assign(unit="offense"), defense.assign(unit="defense")])
    return values.sort_values([*GAME, "team", "unit"], ignore_index=True)


# ------------------------------------------------------------------ rows and inputs
def _observations(rows: pd.DataFrame, measure: str) -> list[TeamGameValue]:
    return [
        TeamGameValue(team, opponent, site, unit, float(numerator), float(denominator))
        for team, opponent, site, unit, numerator, denominator in zip(
            rows.team,
            rows.opponent,
            rows.site,
            rows.unit,
            rows[f"{measure}_num"],
            rows[f"{measure}_den"],
        )
    ]


def checkpoint_rows(games: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """First cutoff with >= k available FBS-vs-FBS games; >= 3 later games scheduled.

    The cutoff is the earliest regular-season kickoff of the week; an input game is
    from an earlier week with kickoff + 6 h at or before the cutoff.
    """
    cutoffs = games.groupby(["season", "week"]).kickoff_utc.min()
    fbs = games.loc[games.population.eq("fbs_fbs")]
    sides = _sides(fbs)
    rows, windows = [], {}
    for season, season_cutoffs in cutoffs.groupby(level="season"):
        season_sides = sides.loc[sides.season.eq(season)]
        schedule = [
            Game(
                int(row.season),
                int(row.week),
                int(row.game_id),
                row.kickoff_utc.isoformat(),
                row.home_team,
                row.away_team,
            )
            for row in fbs.loc[fbs.season.eq(season)].itertuples(index=False)
        ]
        reached: dict[tuple[str, int], tuple[int, int]] = {}
        for (_, week), cutoff in season_cutoffs.items():
            earlier = [game for game in schedule if game.week < week]
            kept = filter_cutoff_games(earlier, cutoff.to_pydatetime())
            ids = frozenset(game.game_id for game in kept)
            counts = season_sides.loc[
                season_sides.game_id.isin(ids)
            ].team.value_counts()
            for team, count in counts.items():
                for k in CHECKPOINTS:
                    if count >= k and (team, k) not in reached:
                        reached[team, k] = int(week), int(count)
                        windows[int(season), int(week)] = ids
        for (team, k), (week, count) in sorted(reached.items()):
            later = int((season_sides.team.eq(team) & season_sides.week.ge(week)).sum())
            if later >= MIN_TARGET_GAMES:
                rows.append(
                    {
                        "season": int(season),
                        "team": team,
                        "checkpoint": k,
                        "week": week,
                        "input_games": count,
                        "later_games": later,
                    }
                )
    frame = pd.DataFrame(rows)
    used = set(zip(frame.season, frame.week))
    return frame, {key: ids for key, ids in windows.items() if key in used}


def _cause(reasons: pd.Series):
    reasons = reasons.dropna()
    return reasons.value_counts().sort_index().idxmax() if len(reasons) else None


def window_inputs(window: pd.DataFrame, measure: str) -> pd.DataFrame:
    """Adjusted value, missing cause and venue-neutral split halves per team-unit."""
    usable = window.loc[window[f"{measure}_why"].isna()].sort_values(
        ["kickoff_utc", "game_id", "team", "unit"]
    )
    fit = adjust_team_game_values(_observations(usable, measure), measurement=measure)
    neutral = (
        usable[f"{measure}_num"]
        + usable.unit.map(DIRECTION)
        * usable.site.map(_SIGN)
        * fit.fit.coefficient
        * usable[f"{measure}_den"]
    )
    order = usable.groupby(["team", "unit"]).cumcount()  # 0, 2, ... are odd-numbered
    halves = (
        usable.assign(neutral=neutral, half=np.where(order % 2 == 0, "a", "b"))
        .groupby(["team", "unit", "half"])[["neutral", f"{measure}_den"]]
        .sum()
    )
    halves = (halves.neutral / halves[f"{measure}_den"]).unstack("half")
    out = (
        window.groupby(["team", "unit"])[f"{measure}_why"]
        .agg(_cause)
        .to_frame(f"{measure}_why")
    )
    out[measure] = [
        fit.values[key].adjusted if key in fit.values else np.nan for key in out.index
    ]
    out[f"{measure}_why"] = out[f"{measure}_why"].where(out[measure].isna())
    for half in ("a", "b"):
        column = halves[half] if half in halves else pd.Series(dtype=float)
        out[f"{measure}_half_{half}"] = column.reindex(out.index)
    return out


def input_rows(
    values: pd.DataFrame, games: pd.DataFrame, measures: tuple[str, ...] = MEASURES
) -> pd.DataFrame:
    """Checkpoint rows with season-to-date inputs from available earlier games only."""
    rows, windows = checkpoint_rows(games)
    fbs = values.loc[values.population.eq("fbs_fbs")]
    parts = []
    for (season, week), ids in sorted(windows.items()):
        window = fbs.loc[fbs.season.eq(season) & fbs.game_id.isin(ids)]
        frame = pd.concat([window_inputs(window, m) for m in measures], axis=1)
        if "finishing" in measures:
            totals = window.groupby(["team", "unit"]).agg(
                poison=("finishing_poison", "any"),
                opportunities=("finishing_den", "sum"),
            )
            frame["finishing_cumulative"] = ~totals.poison & totals.opportunities.gt(0)
        parts.append(frame.reset_index().assign(season=season, week=week))
    conference = _sides(games)[["season", "team", "conference"]].drop_duplicates()
    rows = rows.merge(pd.DataFrame({"unit": UNITS}), how="cross")
    rows = rows.merge(conference, on=["season", "team"], validate="many_to_one")
    rows = rows.merge(
        pd.concat(parts), on=["season", "week", "team", "unit"], validate="one_to_one"
    )
    return rows.sort_values(["season", "team", "unit", "checkpoint"], ignore_index=True)


def _centers(values: dict) -> dict[str, float]:
    sums: dict[str, list[float]] = {}
    for (_, role), value in values.items():
        total = sums.setdefault(role, [0.0, 0.0])
        total[0] += value.adjusted * value.n
        total[1] += value.n
    return {
        role: numerator / denominator for role, (numerator, denominator) in sums.items()
    }


def target_games(values: pd.DataFrame) -> pd.DataFrame:
    """Adjusted PPP per usable FBS-vs-FBS team-game.

    Venue-neutralized and offset by the opponent's adjusted level from a season-end
    fit on every FBS-vs-FBS game except the focal team's.
    """
    fbs = values.loc[values.population.eq("fbs_fbs") & values.ppp_why.isna()]
    fbs = fbs.sort_values(["kickoff_utc", "game_id", "team", "unit"])
    out = []
    for (season, team), own in fbs.groupby(["season", "team"]):
        season_rows = fbs.loc[fbs.season.eq(season)]
        others = season_rows.loc[~season_rows.game_id.isin(own.game_id)]
        fit = adjust_team_game_values(
            _observations(others, INCUMBENT), measurement=INCUMBENT
        )
        centers = _centers(fit.values)
        for row in own.itertuples(index=False):
            level = fit.values.get((row.opponent, OTHER[row.unit]))
            if level is None:
                continue
            venue = DIRECTION[row.unit] * _SIGN[row.site] * fit.fit.coefficient
            out.append(
                {
                    "season": season,
                    "team": team,
                    "unit": row.unit,
                    "game_week": row.week,
                    "game_id": row.game_id,
                    "weight": row.ppp_den,
                    "value": row.ppp_num / row.ppp_den
                    + venue
                    - (level.adjusted - centers[OTHER[row.unit]]),
                }
            )
    return pd.DataFrame(out)


def attach_targets(rows: pd.DataFrame, values: pd.DataFrame) -> pd.DataFrame:
    """Rest-of-season adjusted PPP: possession-weighted mean of games from the cutoff week."""
    later = (
        rows[["season", "team", "unit", "week"]]
        .reset_index()
        .merge(target_games(values), on=["season", "team", "unit"])
    )
    later = later.loc[later.game_week.ge(later.week)]
    totals = (
        later.assign(weighted=later.value * later.weight)
        .groupby("index")
        .agg(
            games=("value", "size"),
            weighted=("weighted", "sum"),
            weight=("weight", "sum"),
        )
    )
    rows = rows.copy()
    rows["target_games"] = totals.games.reindex(rows.index, fill_value=0)
    rows["target"] = (totals.weighted / totals.weight).reindex(rows.index)
    rows["target"] = rows.target.where(rows.target_games.ge(MIN_TARGET_GAMES))
    return rows


# ------------------------------------------------------------------ comparison
def _design(rows, columns, mean, scale) -> np.ndarray:
    indicators = rows.checkpoint.to_numpy()[:, None] == np.array(CHECKPOINTS)
    standardized = ((rows[columns] - mean) / scale).to_numpy(float)
    return np.column_stack([indicators.astype(float), standardized])


def held_out_predictions(rows: pd.DataFrame, columns: list[str]) -> pd.Series:
    """OLS of target on checkpoint indicators plus columns, per held-out season.

    Each fit uses strictly earlier seasons only, standardized with training moments.
    """
    prediction = pd.Series(np.nan, index=rows.index)
    for season in HELD_OUT:
        train, test = rows.loc[rows.season.lt(season)], rows.loc[rows.season.eq(season)]
        if train.empty or test.empty:
            continue
        mean = train[columns].mean()
        scale = train[columns].std(ddof=0).replace(0.0, 1.0)
        beta = np.linalg.lstsq(
            _design(train, columns, mean, scale),
            train.target.to_numpy(float),
            rcond=None,
        )[0]
        prediction.loc[test.index] = _design(test, columns, mean, scale) @ beta
    return prediction


def partial_r2(sse_challenger: float, sse_base: float) -> float:
    return 1.0 - sse_challenger / sse_base


def _team_seasons(rows: pd.DataFrame) -> np.ndarray:
    return (rows.season.astype(str) + ":" + rows.team).to_numpy()


def _conference_seasons(rows: pd.DataFrame) -> np.ndarray:
    group = rows.conference.where(rows.conference.ne(INDEPENDENT), rows.team)
    return (rows.season.astype(str) + ":" + group.fillna(rows.team)).to_numpy()


def _index(indices: dict, unit: str, clusters: np.ndarray):
    """One shared index matrix per unit and cluster key set."""
    key = (unit, *np.unique(clusters))
    if key not in indices:
        indices[key] = block_index_matrix(np.unique(clusters), REPLICATES, DEFAULT_SEED)
    return indices[key]


def cluster_bootstrap(
    sq_base, sq_challenger, clusters, unit: str, indices: dict
) -> dict:
    """Partial R² over resampled clusters; both arms read the same index rows."""
    uniq, inverse = np.unique(clusters, return_inverse=True)
    pick = _index(indices, unit, clusters).matrix
    base = np.bincount(inverse, np.asarray(sq_base, float), len(uniq))[pick].sum(1)
    challenger = np.bincount(inverse, np.asarray(sq_challenger, float), len(uniq))
    replicates = 1.0 - challenger[pick].sum(1) / base
    return {
        "clusters": len(uniq),
        "se": float(replicates.std()),
        "ci95": [float(np.quantile(replicates, q)) for q in (0.025, 0.975)],
        "p_one_sided": float(np.mean(replicates <= 0)),
    }


def compare(
    rows: pd.DataFrame, base: list[str], challenger: list[str], indices: dict
) -> tuple[pd.DataFrame, dict]:
    """Held-out partial R² of the challenger arm over the base arm on matched rows."""
    rows = rows.assign(
        base=held_out_predictions(rows, base),
        challenger=held_out_predictions(rows, challenger),
    ).dropna(subset=["base"])
    nominated = rows.loc[rows.season.isin(NOMINATION)]
    if nominated.empty:
        return rows, {"n": 0}

    def gain(frame: pd.DataFrame) -> float:
        squares = (
            (frame.target - frame.challenger) ** 2,
            (frame.target - frame.base) ** 2,
        )
        return partial_r2(squares[0].sum(), squares[1].sum())

    by_season = {int(s): gain(group) for s, group in rows.groupby("season")}
    sq_base = (nominated.target - nominated.base) ** 2
    sq_challenger = (nominated.target - nominated.challenger) ** 2
    unit = nominated.unit.iloc[0]
    return rows, {
        "n": len(nominated),
        "partial_r2": gain(nominated),
        "primary": cluster_bootstrap(
            sq_base, sq_challenger, _team_seasons(nominated), unit, indices
        ),
        "sensitivity": cluster_bootstrap(
            sq_base, sq_challenger, _conference_seasons(nominated), unit, indices
        ),
        "by_season": by_season,
        "by_checkpoint": {
            int(k): gain(group) for k, group in nominated.groupby("checkpoint")
        },
        "positive_nomination_seasons": sum(
            by_season.get(season, np.nan) > 0 for season in NOMINATION
        ),
    }


def spearman_brown(r):
    return 2 * r / (1 + r)


def _correlation(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    a = a - a.mean(-1, keepdims=True)
    b = b - b.mean(-1, keepdims=True)
    return (a * b).sum(-1) / np.sqrt((a * a).sum(-1) * (b * b).sum(-1))


def split_half(
    rows: pd.DataFrame, measure: str, checkpoint: int, indices: dict
) -> dict:
    """Spearman-Brown split-half reliability with a team-season cluster bootstrap."""
    halves = [f"{measure}_half_a", f"{measure}_half_b"]
    sub = rows.loc[rows.checkpoint.eq(checkpoint)].dropna(subset=halves)
    if len(sub) < 3:
        return {"n": len(sub)}
    clusters = _team_seasons(sub)
    uniq, inverse = np.unique(clusters, return_inverse=True)
    if len(uniq) != len(sub):
        raise ValueError("Split-half rows must be one per team-season")
    a, b = np.empty(len(uniq)), np.empty(len(uniq))
    a[inverse], b[inverse] = (
        sub[halves[0]].to_numpy(float),
        sub[halves[1]].to_numpy(float),
    )
    pick = _index(indices, sub.unit.iloc[0], clusters).matrix
    replicates = spearman_brown(_correlation(a[pick], b[pick]))
    return {
        "n": len(sub),
        "reliability": float(spearman_brown(_correlation(a, b))),
        "ci95": [float(np.nanquantile(replicates, q)) for q in (0.025, 0.975)],
    }


def holm(pvalues: dict) -> dict:
    """Holm step-down adjusted p-values, monotone in rank."""
    adjusted, running = {}, 0.0
    for rank, key in enumerate(sorted(pvalues, key=pvalues.get)):
        running = max(running, min(1.0, (len(pvalues) - rank) * pvalues[key]))
        adjusted[key] = running
    return adjusted


def coverage(rows: pd.DataFrame, measure: str) -> dict:
    """Matched nomination rows as a share of rows with a usable incumbent."""
    eligible = rows.loc[rows.season.isin(NOMINATION) & rows[INCUMBENT].notna()]
    matched = eligible[measure].notna() & eligible.target.notna()
    causes = np.where(eligible[measure].isna(), eligible[f"{measure}_why"], LATER)
    by_checkpoint = matched.groupby(eligible.checkpoint).mean()
    pooled = matched.mean() if len(eligible) else np.nan
    return {
        "incumbent_rows": len(eligible),
        "matched_rows": int(matched.sum()),
        "pooled": pooled,
        "by_checkpoint": by_checkpoint.to_dict(),
        "met": bool(
            pooled >= COVERAGE_POOLED and (by_checkpoint >= COVERAGE_CHECKPOINT).all()
        ),
        "missing_causes": pd.Series(causes[~matched.to_numpy()])
        .value_counts()
        .to_dict(),
    }


def decide(
    stats: dict, coverage_met: bool, reliability_lower: float, control_ok=None
) -> dict:
    """Close (precedence), nominate, or defer with the failed conditions named."""
    lower, upper = stats.get("primary", {}).get("ci95", (np.nan, np.nan))
    conditions = {
        "coverage": coverage_met,
        "holm_p_below_alpha": stats.get("holm_p", 1.0) < ALPHA,
        "primary_lower_above_zero": lower > 0,
        "sensitivity_lower_above_zero": stats.get("sensitivity", {}).get(
            "ci95", (np.nan,)
        )[0]
        > 0,
        "positive_in_two_nomination_seasons": stats.get(
            "positive_nomination_seasons", 0
        )
        >= 2,
        "reliability_lower_above_zero": reliability_lower > 0,
    }
    if control_ok is not None:
        conditions["negative_control"] = control_ok
    conditions = {name: bool(value) for name, value in conditions.items()}
    if coverage_met and upper < DELTA:
        decision = "close"
    elif all(conditions.values()):
        decision = "nominate"
    else:
        decision = "defer"
    failed = [name for name, value in conditions.items() if not value]
    return {
        "decision": decision,
        "conditions": conditions,
        "failed": failed if decision == "defer" else [],
    }


def permute_within(rows: pd.DataFrame, column: str) -> pd.Series:
    """Permute a column across team-units within season x checkpoint x unit."""
    out = rows[column].copy()
    ordered = rows.sort_values(["season", "checkpoint", "unit", "team"])
    for (season, checkpoint, unit), group in ordered.groupby(
        ["season", "checkpoint", "unit"]
    ):
        rng = np.random.default_rng([CONTROL_SEED, season, checkpoint, UNIT_CODE[unit]])
        out.loc[group.index] = group[column].to_numpy()[rng.permutation(len(group))]
    return out


def _lower(reliability: dict) -> float:
    return reliability.get("ci95", [np.nan])[0]


def screen(rows: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Every measurement x unit, its permutation control, Holm and decisions."""
    indices: dict = {}
    predictions, pairs, joint, incumbent_reliability = [], {}, {}, {}
    for unit in UNITS:
        unit_rows = rows.loc[rows.unit.eq(unit)]
        nominated = unit_rows.loc[unit_rows.season.isin(NOMINATION)]
        reliability = {
            measure: {
                k: split_half(nominated, measure, k, indices)
                for k in RELIABILITY_CHECKPOINTS
            }
            for measure in MEASURES
        }
        incumbent_reliability[unit] = reliability[INCUMBENT]
        for measure in (*SCREENED, *CONTEXT):
            matched = unit_rows.dropna(subset=[INCUMBENT, measure, "target"])
            held, real = compare(matched, [INCUMBENT], [INCUMBENT, measure], indices)
            permuted = matched.assign(**{measure: permute_within(matched, measure)})
            held_control, control = compare(
                permuted, [INCUMBENT], [INCUMBENT, measure], indices
            )
            predictions.append(
                held[["season", "team", "unit", "checkpoint", "target", "base"]].assign(
                    measure=measure,
                    challenger=held.challenger,
                    control=held_control.challenger,
                )
            )
            pair = {
                "measure": measure,
                "unit": unit,
                "screened": measure in SCREENED,
                "coverage": coverage(unit_rows, measure),
                "real": real,
                "control": control,
                "reliability": reliability[measure],
                "predicted_locus": max(
                    real.get("by_checkpoint", {}).items(),
                    key=lambda item: item[1],
                    default=(None,),
                )[0],
            }
            if measure == "finishing":
                cumulative = unit_rows.assign(
                    finishing=unit_rows.finishing.where(
                        unit_rows.finishing_cumulative.astype(bool)
                    ),
                    finishing_why=unit_rows.finishing_why.fillna(CUMULATIVE),
                )
                pair["coverage_cumulative_rule"] = coverage(cumulative, "finishing")
            pairs[f"{measure}:{unit}"] = pair
        both = ["opportunity_creation", "finishing"]
        matched = unit_rows.dropna(subset=[INCUMBENT, *both, "target"])
        joint[unit] = compare(matched, [INCUMBENT], [INCUMBENT, *both], indices)[1]

    screened = {key: pair for key, pair in pairs.items() if pair["screened"]}
    for arm in ("real", "control"):
        pvalues = {
            key: pair[arm].get("primary", {}).get("p_one_sided", 1.0)
            for key, pair in screened.items()
        }
        for key, value in holm(pvalues).items():
            screened[key][arm]["holm_p"] = value
    for pair in screened.values():
        lower = _lower(pair["reliability"][8])
        pair["control"]["decision"] = decide(
            pair["control"], pair["coverage"]["met"], lower
        )
    triggered = sorted(
        key
        for key, pair in screened.items()
        if pair["control"]["decision"]["decision"] == "nominate"
    )
    for pair in screened.values():
        pair["decision"] = decide(
            pair["real"],
            pair["coverage"]["met"],
            _lower(pair["reliability"][8]),
            control_ok=not triggered,
        )
    conditions = next(iter(screened.values()))["control"]["decision"]["conditions"]
    metrics = {
        "seasons": list(SEASONS),
        "nomination_seasons": list(NOMINATION),
        "rows_by_season_checkpoint_unit": {
            f"{s}:{k}:{u}": n
            for (s, k, u), n in rows.groupby(["season", "checkpoint", "unit"])
            .size()
            .items()
        },
        "incumbent_reliability": incumbent_reliability,
        "pairs": pairs,
        "joint_creation_finishing": joint,
        "decisions": {
            key: pair["decision"]["decision"] for key, pair in screened.items()
        },
        "integrity_failure": bool(triggered),
        "integrity_triggered_by": triggered,
        "controls_clearing": {
            name: sum(
                p["control"]["decision"]["conditions"][name] for p in screened.values()
            )
            for name in conditions
        },
        "exposure": list(EXPOSURE),
    }
    return pd.concat(predictions, ignore_index=True), _json(metrics)


def exclusion_check(values: pd.DataFrame) -> dict:
    """Final scores of finishing-included versus attribution-excluded team-games."""
    offense = values.loc[values.unit.eq("offense") & values.population.eq("fbs_fbs")]
    excluded = offense.finishing_why.isin([UNRESOLVED, RECONCILE])
    out = {}
    for (season, flag), group in offense.groupby(["season", excluded]):
        out.setdefault(str(season), {})["excluded" if flag else "included"] = {
            "team_games": len(group),
            "team_points_mean": group.points.mean(),
            "team_points_median": group.points.median(),
            "game_total_mean": group.game_total.mean(),
            "game_total_median": group.game_total.median(),
        }
    return _json(out)


# ------------------------------------------------------------------ preflight
def input_coverage(rows: pd.DataFrame, values: pd.DataFrame) -> dict:
    """Receipt 4: rows and usable-input coverage; reads no target."""
    usable = {}
    for unit in UNITS:
        unit_rows = rows.loc[rows.unit.eq(unit)]
        checks = {f"{INCUMBENT}:{unit}": (unit_rows, INCUMBENT)}
        with_incumbent = unit_rows.loc[unit_rows[INCUMBENT].notna()]
        for measure in (*SCREENED, *CONTEXT):
            checks[f"{measure}:{unit}"] = (with_incumbent, measure)
        cumulative = with_incumbent.assign(
            finishing=with_incumbent.finishing.where(
                with_incumbent.finishing_cumulative.astype(bool)
            ),
            finishing_why=with_incumbent.finishing_why.fillna(CUMULATIVE),
        )
        checks[f"finishing_cumulative_rule:{unit}"] = (cumulative, "finishing")
        for key, (frame, measure) in checks.items():
            have = frame[measure].notna()
            usable[key] = {
                "rows": len(frame),
                "usable": int(have.sum()),
                "by_season_checkpoint": {
                    f"{s}:{k}": share
                    for (s, k), share in have.groupby([frame.season, frame.checkpoint])
                    .mean()
                    .items()
                },
                "missing_causes": frame.loc[~have, f"{measure}_why"]
                .value_counts()
                .to_dict(),
            }
    fcs = values.loc[values.population.eq("fbs_fcs")].drop_duplicates(GAME)
    return _json(
        {
            "rows_by_season_checkpoint_unit": {
                f"{s}:{k}:{u}": n
                for (s, k, u), n in rows.groupby(["season", "checkpoint", "unit"])
                .size()
                .items()
            },
            "usable_inputs": usable,
            "fbs_fcs_games_by_season": fcs.groupby("season").size().to_dict(),
        }
    )


def ledger_parity(drives: pd.DataFrame, audit: pd.DataFrame) -> dict:
    """Receipt 2: rebuilt eligible-drive and scoring counts equal the audit per season."""

    def counts(frame: pd.DataFrame) -> pd.DataFrame:
        frame = frame.assign(scoring_drives=frame.points.gt(0))
        return frame.groupby(frame.season.astype(int))[PARITY].sum().astype(float)

    ours, theirs = counts(drives), counts(audit)
    if not ours.equals(theirs):
        raise ValueError(f"Ledger parity failed:\n{ours.compare(theirs)}")
    return {str(season): row.to_dict() for season, row in ours.iterrows()}


def hand_checked_adjustment() -> dict:
    """Two teams, home and away: h = 0.5; four passes return the neutral values."""
    observations = [
        TeamGameValue("A", "B", "home", "offense", 30.0, 10.0),
        TeamGameValue("B", "A", "away", "defense", 30.0, 10.0),
        TeamGameValue("B", "A", "away", "offense", 10.0, 10.0),
        TeamGameValue("A", "B", "home", "defense", 10.0, 10.0),
        TeamGameValue("B", "A", "home", "offense", 20.0, 10.0),
        TeamGameValue("A", "B", "away", "defense", 20.0, 10.0),
        TeamGameValue("A", "B", "away", "offense", 20.0, 10.0),
        TeamGameValue("B", "A", "home", "defense", 20.0, 10.0),
    ]
    fit = adjust_team_game_values(observations, measurement="hand_check")
    expected = {
        ("A", "offense"): 2.5,
        ("B", "offense"): 1.5,
        ("A", "defense"): 1.5,
        ("B", "defense"): 2.5,
    }
    gaps = [abs(fit.values[key].adjusted - value) for key, value in expected.items()]
    if (
        not fit.fit.identified
        or abs(fit.fit.coefficient - 0.5) > 1e-12
        or max(gaps) > 1e-12
    ):
        raise ValueError("Adjuster does not reproduce the hand-checked case")
    return {"venue_coefficient": fit.fit.coefficient, "max_gap": max(gaps)}


def adjuster_parity() -> dict:
    """Receipt 3: the golden byte-identity test passes and the hand case holds."""
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", GOLDEN_TEST],
        cwd=ledger.REPO_ROOT,
        capture_output=True,
        text=True,
    )
    if result.returncode:
        raise RuntimeError(f"Adjuster golden test failed:\n{result.stdout[-2000:]}")
    return {"golden_test": GOLDEN_TEST, "passed": True, **hand_checked_adjustment()}


def preflight(root: Path, audit_source: Path | None = None) -> dict:
    """Receipts 2-5 from the mirrored inputs; fits no challenger and reads no target."""
    commit = benchmarks._require_clean()
    storage = benchmarks._local_storage()
    neutral_ref, neutral = load_neutral(storage)
    games, refs = load_games(root, neutral)
    silver = silver_refs(root)
    audit = mirror_audit(root, resolve_audit_source(audit_source))
    forecast_sha = json.loads(REFERENCE.read_text())["inputs"]["features"]["sha256"]
    check_audit_inputs(
        json.loads(audit["inputs.json"].read_text()), silver, forecast_sha
    )
    tables, drives = [], []
    for season in SEASONS:
        _verified_file(root, _mirror_pin(silver[season]["drives"]))
        plays = read_mirrored(root, silver[season]["byplay"], season)
        table, season_drives = season_team_games(
            games.loc[games.season.eq(season)], plays
        )
        tables.append(table)
        drives.append(season_drives)
    parity = ledger_parity(
        pd.concat(drives), read_screen_rows(audit["drive_audit.parquet"])
    )
    adjuster = adjuster_parity()
    values = unit_values(pd.concat(tables, ignore_index=True), games)
    rows = input_rows(values, games)
    input_sha256 = {
        ref["path"]: ref["sha256"]
        for ref in (
            *refs,
            ROOT_MANIFEST,
            SILVER_SUMMARY,
            *(_mirror_pin(ref) for by in silver.values() for ref in by.values()),
            *(_pin(f"{AUDIT_MIRROR}/{d}/{n}", d) for n, d in AUDIT_PINS.items()),
        )
    }
    identity = f"repeatable-signals-preflight-{commit[:12]}"
    prefix = f"{RUNS}/{identity}"
    receipts = {
        "silver_refs.json": {
            str(s): {d: asdict(r) for d, r in by.items()} for s, by in silver.items()
        },
        "ledger_parity.json": parity,
        "adjuster_parity.json": adjuster,
        "coverage.json": input_coverage(rows, values),
        "input_hashes.json": input_sha256,
    }
    children = [
        storage.write(key=f"{prefix}/{name}", data=canonical_json(body))
        for name, body in receipts.items()
    ]
    children += [
        storage.write(key=f"{prefix}/{GAMES_FILE}", data=benchmarks._parquet(games)),
        storage.write(key=f"{prefix}/{VALUES_FILE}", data=benchmarks._parquet(values)),
    ]
    metadata = {
        "commit": commit,
        "neutral_stage": {"key": neutral_ref.key, "sha256": neutral_ref.sha256},
        "module_sha256": _module_sha256(),
        "input_sha256": input_sha256,
    }
    stage = storage.publish_stage(
        stage="preflight", identity=identity, children=children, metadata=metadata
    )
    return {"stage_key": stage.key, "stage_sha256": stage.sha256}


def _preflight_frames(storage, payload: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    return tuple(
        read_screen_rows(io.BytesIO(benchmarks.stage_child(storage, payload, name)))
        for name in (GAMES_FILE, VALUES_FILE)
    )


# ------------------------------------------------------------------ power
def power_proxy(rows: pd.DataFrame) -> dict:
    """Incumbent arm against checkpoint indicators only, nomination seasons."""
    out = {}
    for unit in UNITS:
        matched = rows.loc[rows.unit.eq(unit)].dropna(subset=[INCUMBENT, "target"])
        _, stats = compare(matched, [], [INCUMBENT], {})
        se = stats["primary"]["se"]
        out[unit] = {
            "n": stats["n"],
            "partial_r2": stats["partial_r2"],
            "team_season_se": se,
            "mde_partial_r2": mde(se, stats["n"]),
            "by_season": stats["by_season"],
        }
    return _json(out)


def power(preflight_key: str | None = None) -> dict:
    """Power proxy from the preflight stage; fits no challenger and writes nothing."""
    storage = benchmarks._local_storage()
    if preflight_key is None:
        commit = benchmarks._git("rev-parse", "HEAD").decode().strip()
        preflight_key = (
            f"{RUNS}/repeatable-signals-preflight-{commit[:12]}/preflight.json"
        )
    _, payload = benchmarks.load_stage(storage, preflight_key)
    games, values = _preflight_frames(storage, payload)
    rows = attach_targets(input_rows(values, games, (INCUMBENT,)), values)
    return {
        "basis": "proxy: incumbent arm over checkpoint indicators only; no challenger",
        **power_proxy(rows),
    }


# ------------------------------------------------------------------ score
def _check_modules(config: dict, preflight_meta: dict) -> dict[str, str]:
    if set(config["modules"]) != set(MODULES):
        raise ValueError("CONFIG modules must name exactly the runner module")
    disk = _module_sha256()
    for path in MODULES:
        head = sha256(benchmarks._git("show", f"HEAD:{path}"))
        if not (
            disk[path]
            == config["modules"][path]
            == preflight_meta["module_sha256"][path]
            == head
        ):
            raise ValueError(f"Module SHA mismatch for {path}")
    return disk


def score() -> dict:
    """The family's single look: ledger entry first, then every statistic."""
    commit = benchmarks._require_clean()
    storage = benchmarks._local_storage()
    if not CONFIG.exists():
        raise RuntimeError(f"Missing {CONFIG}")
    config = json.loads(CONFIG.read_text())
    _, payload = benchmarks.load_stage(
        storage, config["preflight_stage"]["key"], config["preflight_stage"]["sha256"]
    )
    meta = payload["metadata"]
    module_sha256 = _check_modules(config, meta)
    protocol_bytes = ledger.git_protocol_reader(commit)
    protocol_id = yaml.safe_load(protocol_bytes)["protocol_id"]
    looks = ledger.read_all(storage, protocol_id)
    if family := [e["run_id"] for e in looks if e["family"] == FAMILY]:
        raise ValueError(f"{FAMILY} already registered {family}; refusing a re-run")
    games, values = _preflight_frames(storage, payload)
    run_id = f"repeatable-signals-{commit[:12]}"
    prefix = f"{RUNS}/{run_id}/"
    hashes = {
        "module_sha256": module_sha256,
        "input_sha256": meta["input_sha256"],
        "preflight_stage": config["preflight_stage"],
    }
    look = ledger.append(
        storage,
        ledger.LedgerEntry(
            run_id=run_id,
            commit=commit,
            protocol_hash=sha256(protocol_bytes),
            family=FAMILY,
            arm=ARM,
            look_count=len(looks) + 1,
            protocol_id=protocol_id,
            metadata={
                "control_arm": CONTROL_ARM,
                "measurements": list(SCREENED),
                "context_measurements": list(CONTEXT),
                "units": list(UNITS),
                "seasons": list(SEASONS),
                "nomination_seasons": list(NOMINATION),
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
    if after != [run_id]:
        raise RuntimeError("Ledger family did not gain exactly this look")

    rows = attach_targets(input_rows(values, games), values)
    # Saved before any statistic, so a failure cannot lose the registered rows.
    children = [
        storage.write(key=f"{prefix}rows.parquet", data=benchmarks._parquet(rows))
    ]
    predictions, metrics = screen(rows)
    metrics["exclusion_check"] = exclusion_check(values)
    children += [
        storage.write(
            key=f"{prefix}predictions.parquet", data=benchmarks._parquet(predictions)
        ),
        storage.write(key=f"{prefix}metrics.json", data=canonical_json(metrics)),
    ]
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
        "decisions": metrics["decisions"],
        "integrity_failure": metrics["integrity_failure"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "mirror-silver", help="receipt 1: mirror pinned Silver partitions read-only"
    )
    check = commands.add_parser("preflight", help="receipts 2-5; fits no challenger")
    check.add_argument(
        "--audit-source",
        type=Path,
        help=f"November drive audit directory (default: <main checkout>/{AUDIT_FALLBACK})",
    )
    proxy = commands.add_parser(
        "power", help="power proxy; fits no challenger, writes nothing"
    )
    proxy.add_argument("--preflight-stage")
    commands.add_parser("score", help="register the single ledger look and screen")
    args = parser.parse_args()
    root = Path(os.environ["CFB_LAB_LOCAL_ROOT"]).expanduser()
    if args.command == "mirror-silver":
        result = mirror_silver(root)
    elif args.command == "preflight":
        result = preflight(root, args.audit_source)
    elif args.command == "power":
        result = power(args.preflight_stage)
    else:
        result = score()
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
