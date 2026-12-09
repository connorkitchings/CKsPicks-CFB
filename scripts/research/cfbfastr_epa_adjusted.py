"""EPA Increment 8 lab stage: venue and opponent adjusted EPA for 2021.

Opens the committed Increment 7 receipt (``epa-team-2021-55f6aebb8c57``), keeps the 732 FBS-vs-FBS
regular-season games, derives each team-game's venue sign from the pinned classification, schedule
and neutral-site tables, and adjusts ``cfbfastr_epa_per_play`` and ``cfbfastr_epa_per_possession``
per cumulative window through ``adjusted_epa_metric`` (``charts/adjusted_epa.py``). The other three
metrics stay raw. Lab only: nothing is pushed.

    CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6 uv run python -m scripts.research.cfbfastr_epa_adjusted

Contract: docs/plans/2026-12-09/cfbfastr-epa-adoption.md (Increment 8). The stage is create-once at
``epa-adjusted-2021-<sha12>``; the hash covers the stage name, season, the Increment 7 receipt, the
classification, neutral-site, teams, schedule and postseason pins, and the code SHA.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from cks_picks_cfb.charts.adjusted_epa import ADJUSTMENT_METHOD, adjusted_epa_metric
from cks_picks_cfb.metrics.registry import (
    CFBFASTR_SOURCE,
    cfbfastr_registry_checksum,
)
from cks_picks_cfb.preseason_features import canonical_team
from cks_picks_cfb.ratings_lab.artifacts import (
    ResearchArtifact,
    ResearchStorage,
    canonical_json,
)
from scripts.research import cfbfastr_epa_pilot as pilot
from scripts.research import cfbfastr_epa_team as team_stage
from scripts.research import repeatable_signals as screen
from scripts.research import replay_frozen_p3
from scripts.research import simple_benchmarks as benchmarks

SEASON = 2021
STAGE_NAME = "epa-adjusted"
STAGE_FILE = f"{STAGE_NAME}.json"
PREDECESSOR_IDENTITY = "epa-team-2021-55f6aebb8c57"
# SHA-256 of ``epa-team.json``, as committed in the adoption plan.
PREDECESSOR_SHA256 = "f91c714795b8bb9e5d6d1ba95c3432ebdf45c392fc9a9126fa269430f089f541"
SNAPSHOTS_FILE = "adjusted_snapshots.parquet"
GAMES_FILE = "game_population.parquet"
REPORT_JSON, REPORT_MD = "report.json", "report.md"
RUNS = benchmarks.RUNS
TOLERANCE = 1e-9
FIRST_AS_OF, ACTIVE_WEEK = 3, 16
ADJUSTED_METRICS = ("cfbfastr_epa_per_play", "cfbfastr_epa_per_possession")
RAW_METRICS = (
    "cfbfastr_epa_pass",
    "cfbfastr_epa_rush",
    "cfbfastr_early_down_epa",
)
K = ["season", "week", "game_id"]
ADJUSTMENT_COLUMNS = [
    "raw",
    "venue_correction",
    "neutral",
    "opponent_adjustment",
    "adjusted",
    "adjusted_rank",
    "cohort_size",
    "venue_coefficient",
    "venue_identified",
    "adjustment_method",
]
SNAPSHOT_COLUMNS = [
    "season",
    "as_of_week",
    "team",
    "role",
    "metric",
    "numerator",
    "denominator",
    "games",
    *ADJUSTMENT_COLUMNS,
]
CONTRACT = {"games": 849, "included": 732, "excluded": 117, "roster": 130}
ARMY_NAVY_GAME_ID = 401301056
LEADERS = 5
MODULES = (
    "scripts/research/cfbfastr_epa_adjusted.py",
    "scripts/research/cfbfastr_epa_team.py",
    "src/cks_picks_cfb/charts/adjusted_epa.py",
    "src/cks_picks_cfb/metrics/registry.py",
)


class AdjustedStageError(RuntimeError):
    """A refusal or failed hard check: nothing is written."""


@dataclass
class Predecessor:
    """The verified Increment 7 receipt and its team-game metric rows."""

    identity: str
    sha256: str
    metrics: pd.DataFrame


@dataclass
class Sources:
    """The pinned population, venue, team and schedule inputs, restricted to 2021."""

    classification: pd.DataFrame  # K, home_id, away_id, population
    neutral: pd.DataFrame  # season, game_id, status
    teams: list[dict]  # id, school, classification
    schedule: pd.DataFrame  # K, home_team, away_team (regular season only)


# ------------------------------------------------------------------ pins and loading
def default_pins() -> dict:
    """The five input pins; the schedule, postseason and team pins come from the P3 reference."""
    manifest = json.loads(replay_frozen_p3.REFERENCE.read_text())["inputs"]
    return {
        "classification": benchmarks.GAME_POPULATION,
        "neutral_site": screen.NEUTRAL_STAGE,
        "teams": manifest["teams"][str(SEASON)],
        "schedule": manifest["features"],
        "postseason": manifest["postseason"],
    }


def _verified(root: Path, pin: dict) -> Path:
    path = root / pin["path"]
    digest = pilot._sha256_file(path)
    if digest != pin["sha256"]:
        raise AdjustedStageError(f"SHA-256 mismatch for {path}: {digest}")
    return path


def load_sources(storage: ResearchStorage, root: Path, pins: dict) -> Sources:
    """Read every input at its pinned SHA-256; the neutral-site receipt and child are verified."""
    classification = pd.read_parquet(
        _verified(root, pins["classification"]),
        columns=[*K, "home_id", "away_id", "population"],
    )
    try:
        _, payload = benchmarks.load_stage(
            storage, pins["neutral_site"]["key"], pins["neutral_site"]["sha256"]
        )
    except (FileNotFoundError, ValueError) as error:
        raise AdjustedStageError(f"Neutral-site stage refused: {error}") from None
    neutral = pd.read_parquet(
        io.BytesIO(benchmarks.stage_child(storage, payload, benchmarks.NEUTRAL_FILE)),
        columns=["season", "game_id", "status"],
    )
    teams = json.loads(_verified(root, pins["teams"]).read_text())
    postseason = {
        tuple(key)
        for key in json.loads(_verified(root, pins["postseason"]).read_text())
    }
    schedule = pd.read_parquet(
        _verified(root, pins["schedule"]),
        columns=[*K, "home_team", "away_team"],
    )
    schedule = schedule[
        [
            season == SEASON and (season, game_id) not in postseason
            for season, game_id in zip(schedule.season, schedule.game_id, strict=True)
        ]
    ]
    return Sources(
        classification[classification.season == SEASON],
        neutral[neutral.season == SEASON],
        teams,
        schedule,
    )


def load_predecessor(
    storage: ResearchStorage,
    name: str = PREDECESSOR_IDENTITY,
    expected_sha: str = PREDECESSOR_SHA256,
) -> Predecessor:
    """Open the named Increment 7 receipt (child checksums verified by ``stage_at``).

    The receipt's own SHA-256 must equal ``expected_sha``, so a same-named receipt with altered
    metadata is refused even when its children are intact.
    """
    try:
        ref, payload = storage.stage_at(f"{RUNS}/{name}/{team_stage.STAGE_FILE}")
    except FileNotFoundError:
        raise AdjustedStageError(f"Team receipt {name} not found") from None
    if ref.sha256 != expected_sha:
        raise AdjustedStageError(
            f"Team receipt {name} has SHA-256 {ref.sha256}, expected {expected_sha}"
        )
    meta = payload.get("metadata", {})
    if payload.get("identity") != name or meta.get("identity") != name:
        raise AdjustedStageError(f"Team receipt {name} does not describe itself")
    if payload.get("stage") != team_stage.STAGE_NAME:
        raise AdjustedStageError(
            f"Receipt {name} is not a {team_stage.STAGE_NAME} receipt"
        )
    if meta.get("passed") is not True:
        raise AdjustedStageError(f"Team receipt {name} did not pass")
    if meta.get("season") != SEASON:
        raise AdjustedStageError(f"Team receipt {name} is not for season {SEASON}")
    children = {Path(c["key"]).name: c for c in payload["children"]}
    if team_stage.GAME_METRICS_FILE not in children:
        raise AdjustedStageError(f"Team receipt {name} lacks the team-game metrics")
    metrics = pd.read_parquet(
        io.BytesIO(
            storage.read_output(
                ResearchArtifact(**children[team_stage.GAME_METRICS_FILE])
            )
        )
    )
    return Predecessor(name, ref.sha256, metrics)


def stage_pins(predecessor: Predecessor, pins: dict) -> dict:
    return {
        "team_receipt": {
            "identity": predecessor.identity,
            "sha256": predecessor.sha256,
        },
        **pins,
    }


def stage_identity(pins: dict, code_sha: str) -> str:
    body = {"stage": STAGE_NAME, "season": SEASON, "pins": pins, "code_sha": code_sha}
    digest = hashlib.sha256(canonical_json(screen._json(body))).hexdigest()[:12]
    return f"{STAGE_NAME}-{SEASON}-{digest}"


# ------------------------------------------------------------------ hard checks
_result = team_stage._result
_close = team_stage._close


def _ids(frame: pd.DataFrame, limit: int = 5) -> list[int]:
    return sorted(frame["game_id"].astype(int))[:limit]


def _keys(frame: pd.DataFrame) -> set[tuple]:
    return set(map(tuple, frame[K].astype("int64").to_numpy().tolist()))


def check_key_sets(
    classification: pd.DataFrame,
    schedule: pd.DataFrame,
    metrics: pd.DataFrame,
    contract: dict,
    active_week: int,
) -> dict:
    """(season, week, game_id) sets of classification, schedule and Increment 7 are equal."""
    sides = {
        "classification": classification,
        "schedule": schedule,
        "increment7": metrics,
    }
    sets = {name: _keys(frame) for name, frame in sides.items()}
    problems = [
        f"{name} has duplicate game keys"
        for name, frame in sides.items()
        if name != "increment7" and frame.duplicated(K).any()
    ]
    for a, b in (("classification", "schedule"), ("classification", "increment7")):
        for left, right in ((a, b), (b, a)):
            if extra := sets[left] - sets[right]:
                problems.append(
                    f"{len(extra)} {left} keys absent from {right}: {sorted(extra)[:2]}"
                )
    if len(sets["classification"]) != contract["games"]:
        problems.append(f"{len(sets['classification'])} games != {contract['games']}")
    if int(metrics["week"].max()) >= active_week:
        problems.append(
            f"games reach week {int(metrics['week'].max())} >= {active_week}"
        )
    return _result(problems, games=len(sets["classification"]))


def build_games(sources: Sources) -> pd.DataFrame:
    """One row per game: population, neutral status, ordered names from both sources, ids."""
    school = {int(t["id"]): t["school"] for t in sources.teams}
    games = sources.classification.merge(
        sources.schedule.rename(
            columns={"home_team": "schedule_home", "away_team": "schedule_away"}
        ),
        on=K,
        validate="one_to_one",
    )
    if sources.neutral.duplicated(["season", "game_id"]).any():
        raise AdjustedStageError("Neutral-site table has duplicate game keys")
    games = games.merge(
        sources.neutral, on=["season", "game_id"], how="left", validate="one_to_one"
    )
    games["status"] = games["status"].fillna("missing")
    for side in ("home", "away"):
        ids = games[f"{side}_id"].astype("float64")
        games[f"{side}_team"] = ids.map(
            lambda i: canonical_team(school.get(int(i))) if i == i else None
        )
    games["included"] = games["population"] == "fbs_fbs"
    return games.sort_values(K, ignore_index=True)


def check_neutral_status(games: pd.DataFrame) -> dict:
    bad = games[~games["status"].isin(["neutral", "non_neutral"])]
    problems = (
        [f"{len(bad)} games lack neutral/non_neutral status: {_ids(bad)}"]
        if len(bad)
        else []
    )
    return _result(problems, neutral=int((games["status"] == "neutral").sum()))


def check_ordered_identity(games: pd.DataFrame) -> dict:
    """Classification ids to canonical school names equal the schedule's ordered names."""
    bad = games[
        (games["home_team"] != games["schedule_home"])
        | (games["away_team"] != games["schedule_away"])
    ]
    problems = [f"{len(bad)} games differ in ordered home/away names: {_ids(bad)}"]
    return _result(problems if len(bad) else [], games=len(games))


def check_population(games: pd.DataFrame, contract: dict) -> dict:
    counts = (int(games["included"].sum()), int((~games["included"]).sum()))
    want = (contract["included"], contract["excluded"])
    problems = [f"included/excluded {counts} != {want}"] if counts != want else []
    return _result(problems, included=counts[0], excluded=counts[1])


def check_roster(rows: pd.DataFrame, sources: Sources, contract: dict) -> dict:
    roster = {
        canonical_team(t["school"])
        for t in sources.teams
        if t.get("classification") == "fbs"
    }
    problems = []
    if len(roster) != contract["roster"]:
        problems.append(f"{len(roster)} FBS teams != {contract['roster']}")
    outside = sorted((set(rows["team"]) | set(rows["opponent"])) - roster)
    if outside:
        problems.append(f"teams outside the FBS roster: {outside[:5]}")
    return _result(problems, roster=len(roster))


def check_venue_signs(rows: pd.DataFrame) -> dict:
    """Neutral games are neutral on both sides; others have exactly one home and one away."""
    problems = []
    unknown = rows[rows["site"] == "unknown"]
    if len(unknown):
        problems.append(f"{len(unknown)} rows whose team is neither home nor away")
    seen = rows.groupby(["game_id", "metric", "role"]).agg(
        sites=("site", lambda s: tuple(sorted(s))), status=("status", "first")
    )
    wrong = {
        game
        for (game, _, _), sites, status in zip(
            seen.index, seen["sites"], seen["status"], strict=True
        )
        if sites != (("neutral",) * 2 if status == "neutral" else ("away", "home"))
    }
    if wrong:
        problems.append(
            f"{len(wrong)} games with wrong venue signs: {sorted(wrong)[:5]}"
        )
    return _result(problems, rows=len(rows))


def _pool(rows: pd.DataFrame, as_of_weeks: range) -> pd.DataFrame:
    """Direct pool of components over ``week < as_of_week`` with positive denominator."""
    parts = []
    for as_of in as_of_weeks:
        window = rows[(rows["week"] < as_of) & (rows["denominator"] > 0)]
        parts.append(
            window.groupby(["team", "role", "metric"])
            .agg(
                numerator=("numerator", "sum"),
                denominator=("denominator", "sum"),
                games=("game_id", "nunique"),
            )
            .reset_index()
            .assign(season=SEASON, as_of_week=as_of)
        )
    return pd.concat(parts, ignore_index=True)


def check_raw_equals_pool(snapshots: pd.DataFrame, pooled: pd.DataFrame) -> dict:
    on = ["as_of_week", "team", "role", "metric"]
    both = pooled.merge(
        snapshots, on=on, how="outer", suffixes=("", "_s"), indicator=True
    )
    problems = []
    if (absent := both["_merge"] != "both").any():
        problems.append(
            f"{int(absent.sum())} snapshot keys differ from the direct pool"
        )
    both = both[~absent]
    wrong = (
        ~_close(both["numerator"], both["numerator_s"])
        | ~_close(both["denominator"], both["denominator_s"])
        | ~_close(both["raw"], both["numerator"] / both["denominator"])
        | (both["games"] != both["games_s"])
    )
    if wrong.any():
        problems.append(f"{int(wrong.sum())} rows differ from the direct pool")
    return _result(problems, rows=len(snapshots))


def check_decomposition(snapshots: pd.DataFrame) -> dict:
    """``raw - venue_correction - opponent_adjustment`` equals ``adjusted``."""
    adj = snapshots[snapshots["adjusted"].notna()]
    ok = _close(
        adj["raw"] - adj["venue_correction"] - adj["opponent_adjustment"],
        adj["adjusted"],
    )
    problems = [f"{int((~ok).sum())} rows do not close"] if not ok.all() else []
    return _result(problems, adjusted_rows=len(adj))


def check_ranks(snapshots: pd.DataFrame, pooled: pd.DataFrame) -> dict:
    """Offense higher-is-better, defense lower-is-better; cohort is positive-exposure teams."""
    adj = snapshots[snapshots["adjusted"].notna()]
    window = ["as_of_week", "metric"]
    group = ["as_of_week", "role", "metric"]
    problems = []
    for role, ascending in (("offense", False), ("defense", True)):
        part = adj[adj["role"] == role]
        rank = part.groupby(window)["adjusted"].rank(method="min", ascending=ascending)
        if (rank != part["adjusted_rank"]).any():
            problems.append(f"{role} ranks differ from the adjusted ordering")
    cohort = pooled.groupby(group).size().rename("cohort")
    seen = adj.join(cohort, on=group)
    if (seen["cohort"] != seen["cohort_size"]).any():
        problems.append("cohort_size differs from the positive-exposure team count")
    raw_only = snapshots[snapshots["adjusted"].isna()]
    if raw_only[["adjusted_rank", "cohort_size"]].notna().any().any():
        problems.append("raw-only rows carry ranks")
    return _result(problems, adjusted_rows=len(adj))


# ------------------------------------------------------------------ inputs and fitting
def build_inputs(
    sources: Sources, metrics: pd.DataFrame, contract: dict, active_week: int
) -> tuple[dict, pd.DataFrame | None, pd.DataFrame | None]:
    """Games table, included Increment 7 rows with venue sites, and every check before fitting."""
    keys = check_key_sets(
        sources.classification, sources.schedule, metrics, contract, active_week
    )
    if not keys["passed"]:
        return {"key_sets": keys}, None, None
    games = build_games(sources)
    status = games["status"]
    games["home_site"] = np.where(status == "neutral", "neutral", "home")
    games["away_site"] = np.where(status == "neutral", "neutral", "away")
    rows = metrics.merge(
        games[[*K, "home_team", "away_team", "status", "included"]],
        on=K,
        how="left",
        validate="many_to_one",
    )
    side = np.select(
        [
            rows["team"].eq(rows["home_team"]) & rows["opponent"].eq(rows["away_team"]),
            rows["team"].eq(rows["away_team"]) & rows["opponent"].eq(rows["home_team"]),
        ],
        ["home", "away"],
        "unknown",
    )
    rows["site"] = np.where(
        (rows["status"] == "neutral") & (side != "unknown"), "neutral", side
    )
    rows = rows[rows["included"]].drop(columns=["home_team", "away_team", "included"])
    checks = {
        "key_sets": keys,
        "neutral_status": check_neutral_status(games),
        "ordered_identity": check_ordered_identity(games),
        "population": check_population(games, contract),
        "included_teams_in_roster": check_roster(rows, sources, contract),
        "venue_signs": check_venue_signs(rows),
        "offense_defense_mirror": team_stage.check_mirror(rows),
    }
    return checks, games, rows


def build_snapshots(
    rows: pd.DataFrame, as_of_weeks: range
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Adjusted rows for the two adjusted metrics plus raw pools; also the direct pool."""
    pooled = _pool(rows, as_of_weeks)
    adjusted = [
        pd.DataFrame(
            adjusted_epa_metric(
                rows[rows["metric"] == metric],
                metric=metric,
                season=SEASON,
                active_week=as_of_weeks[-1],
            ),
            columns=SNAPSHOT_COLUMNS,
        )
        for metric in ADJUSTED_METRICS
    ]
    raw = pooled[pooled["metric"].isin(RAW_METRICS)].assign(
        raw=lambda f: f["numerator"] / f["denominator"]
    )
    snapshots = pd.concat([*adjusted, raw.reindex(columns=SNAPSHOT_COLUMNS)])
    snapshots = snapshots.sort_values(
        ["as_of_week", "metric", "role", "team"], kind="mergesort", ignore_index=True
    )
    for column in ("adjusted_rank", "cohort_size"):
        snapshots[column] = snapshots[column].astype("Int64")
    snapshots["venue_identified"] = snapshots["venue_identified"].astype("boolean")
    return snapshots, pooled


# ------------------------------------------------------------------ report
def _army_navy(games: pd.DataFrame) -> dict:
    game = games[games["game_id"] == ARMY_NAVY_GAME_ID]
    record = game.iloc[0] if len(game) else None
    return {
        "game_id": ARMY_NAVY_GAME_ID,
        "status": None if record is None else record["status"],
        "included": None if record is None else bool(record["included"]),
        "home_team": None if record is None else record["home_team"],
        "away_team": None if record is None else record["away_team"],
        "note": "Flagged non-neutral by the provider; kept as recorded.",
        "tolerance": TOLERANCE,
    }


def _leaders(snapshots: pd.DataFrame, as_of: int) -> dict:
    full = snapshots[(snapshots["as_of_week"] == as_of) & snapshots["adjusted"].notna()]
    cols = ["team", "adjusted", "raw", "denominator", "games"]
    out: dict = {}
    for (metric, role), part in full.groupby(["metric", "role"]):
        part = part.sort_values(["adjusted", "team"], ascending=[False, True])
        out.setdefault(metric, {})[role] = {
            "leaders": part.head(LEADERS)[cols].to_dict("records"),
            "trailers": part.tail(LEADERS).iloc[::-1][cols].to_dict("records"),
            "teams": len(part),
        }
    return out


def build_report(
    identity: str,
    predecessor: Predecessor,
    pins: dict,
    games: pd.DataFrame,
    snapshots: pd.DataFrame,
    checks: dict,
    code: dict,
) -> dict:
    last = int(snapshots["as_of_week"].max())
    adjusted = snapshots[snapshots["adjusted"].notna()]
    venue = adjusted.drop_duplicates(["as_of_week", "metric"])[
        ["as_of_week", "metric", "venue_coefficient", "venue_identified"]
    ]
    cohorts = adjusted.drop_duplicates(["as_of_week", "metric", "role"])[
        ["as_of_week", "metric", "role", "cohort_size"]
    ]
    coverage = snapshots[snapshots["as_of_week"] == last][
        ["team", "role", "metric", "games", "denominator"]
    ]
    return screen._json(
        {
            "schema_version": "epa_adjusted_report_v1",
            "stage": STAGE_NAME,
            "season": SEASON,
            "identity": identity,
            "passed": all(c["passed"] for c in checks.values()),
            "descriptive_only": True,
            "tolerance": TOLERANCE,
            "adjustment_method": ADJUSTMENT_METHOD,
            "predecessor": {
                "identity": predecessor.identity,
                "stage_sha256": predecessor.sha256,
            },
            "pins": pins,
            "repository": code,
            "registry_checksum": cfbfastr_registry_checksum(),
            "population": {
                "included": int(games["included"].sum()),
                "excluded": int((~games["included"]).sum()),
                "excluded_by_population": games[~games["included"]]["population"]
                .value_counts()
                .to_dict(),
            },
            "cohort_sizes": cohorts.to_dict("records"),
            "venue_coefficients": venue.to_dict("records"),
            "coverage": coverage.to_dict("records"),
            "full_season": _leaders(snapshots, last),
            "army_navy": _army_navy(games),
            "checks": {name: c["passed"] for name, c in checks.items()},
        }
    )


def render_markdown(report: dict) -> str:
    table = team_stage._table
    pop = report["population"]
    navy = report["army_navy"]
    cohort = pd.DataFrame(report["cohort_sizes"]).pivot(
        index="as_of_week", columns=["metric", "role"], values="cohort_size"
    )
    venue = pd.DataFrame(report["venue_coefficients"])
    coverage = pd.DataFrame(report["coverage"])
    offense = coverage[coverage["role"] == "offense"].pivot(
        index="team", columns="metric", values=["games", "denominator"]
    )
    lines = [
        f"# Venue and opponent adjusted EPA, {report['season']}",
        "",
        f"- Identity: `{report['identity']}`; method `{report['adjustment_method']}`",
        f"- Team receipt: `{report['predecessor']['identity']}` "
        f"(`{report['predecessor']['stage_sha256']}`)",
        f"- Passed: {report['passed']}. Descriptive only; tolerance {report['tolerance']}.",
        f"- Games: {pop['included']} included (FBS vs FBS), {pop['excluded']} excluded "
        f"{pop['excluded_by_population']}.",
        f"- Army-Navy {report['season']} (game {navy['game_id']}): status `{navy['status']}`. "
        f"{navy['note']} Sums compared at tolerance {navy['tolerance']}.",
        "",
        "## Cohort size per window",
        "",
        *table(
            ["as_of_week", *[f"{m} {r}" for m, r in cohort.columns]],
            [[w, *row] for w, row in zip(cohort.index, cohort.to_numpy().tolist())],
        ),
        "## Venue coefficient per window and metric",
        "",
        *table(
            ["as_of_week", "metric", "coefficient", "identified"],
            [
                [
                    r.as_of_week,
                    r.metric,
                    round(r.venue_coefficient, 5),
                    r.venue_identified,
                ]
                for r in venue.itertuples()
            ],
        ),
        "## Coverage (offense, games and denominator through the full season)",
        "",
        *table(
            ["team", "games", "plays", "possessions"],
            [
                [
                    t,
                    int(row[("games", ADJUSTED_METRICS[0])]),
                    int(row[("denominator", ADJUSTED_METRICS[0])]),
                    int(row[("denominator", ADJUSTED_METRICS[1])]),
                ]
                for t, row in offense.iterrows()
            ],
        ),
        "## Full-season adjusted leaders and trailers",
        "",
    ]
    for metric, roles in report["full_season"].items():
        for role, part in roles.items():
            lines += [f"### {metric} ({role}), {part['teams']} teams", ""]
            lines += table(
                ["rank", "team", "adjusted", "raw", "denominator", "games"],
                [
                    [
                        f"{label} {i}",
                        t["team"],
                        round(t["adjusted"], 4),
                        round(t["raw"], 4),
                        t["denominator"],
                        t["games"],
                    ]
                    for label, rows in (
                        ("top", part["leaders"]),
                        ("bottom", part["trailers"]),
                    )
                    for i, t in enumerate(rows, 1)
                ],
            )
    return "\n".join(lines)


# ------------------------------------------------------------------ IO layer
def repository_state() -> dict:
    status = benchmarks._git("status", "--porcelain", "--untracked-files=all")
    return {
        "code_sha": benchmarks._git("rev-parse", "HEAD").decode().strip(),
        "tree_clean": not status.strip(),
        "modules": {
            path: benchmarks._file_sha256(pilot.REPO_ROOT / path) for path in MODULES
        },
    }


def _require(checks: dict) -> None:
    if failed := [name for name, check in checks.items() if not check["passed"]]:
        raise AdjustedStageError(
            f"Hard checks failed: {failed}: "
            + json.dumps(screen._json({n: checks[n] for n in failed}), sort_keys=True)
        )


def execute_stage(
    storage: ResearchStorage,
    predecessor: Predecessor,
    sources: Sources,
    pins: dict,
    code: dict,
    contract: dict = CONTRACT,
    active_week: int = ACTIVE_WEEK,
) -> dict:
    pins = stage_pins(predecessor, pins)
    identity = stage_identity(pins, code["code_sha"])
    checks, games, rows = build_inputs(
        sources, predecessor.metrics, contract, active_week
    )
    _require(checks)  # before any fitting
    as_of_weeks = range(FIRST_AS_OF, active_week + 1)
    snapshots, pooled = build_snapshots(rows, as_of_weeks)
    checks |= {
        "raw_equals_direct_pool": check_raw_equals_pool(snapshots, pooled),
        "decomposition_closes": check_decomposition(snapshots),
        "ranks": check_ranks(snapshots, pooled),
    }
    _require(checks)
    report = build_report(identity, predecessor, pins, games, snapshots, checks, code)
    games_out = games[
        [
            *K,
            "population",
            "status",
            "home_team",
            "away_team",
            "home_site",
            "away_site",
            "included",
        ]
    ].rename(columns={"status": "neutral_status"})
    base = f"{RUNS}/{identity}"
    children = [
        storage.write(key=f"{base}/{name}", data=pilot._frame_bytes(frame))
        for name, frame in ((SNAPSHOTS_FILE, snapshots), (GAMES_FILE, games_out))
    ]
    children += [
        storage.write(key=f"{base}/{REPORT_JSON}", data=canonical_json(report)),
        storage.write(key=f"{base}/{REPORT_MD}", data=render_markdown(report).encode()),
    ]
    metadata = screen._json(
        {
            "schema_version": "epa_adjusted_stage_v1",
            "stage": STAGE_NAME,
            "season": SEASON,
            "identity": identity,
            "passed": True,
            "checks": report["checks"],
            "pins": pins,
            "repository": code,
            "registry_checksum": cfbfastr_registry_checksum(),
            "metric_source": CFBFASTR_SOURCE,
            "adjustment_method": ADJUSTMENT_METHOD,
            "counts": {
                "games": len(games),
                "included": report["population"]["included"],
                "excluded": report["population"]["excluded"],
                "snapshot_rows": len(snapshots),
            },
        }
    )
    stage_ref = storage.publish_stage(
        stage=STAGE_NAME, identity=identity, children=children, metadata=metadata
    )
    return {
        "stage": STAGE_NAME,
        "identity": identity,
        "stage_key": stage_ref.key,
        "stage_sha256": stage_ref.sha256,
        "passed": True,
        "checks": report["checks"],
        "population": report["population"],
    }


def run_stage(
    *,
    season: int = SEASON,
    pins: dict | None = None,
    contract: dict = CONTRACT,
    active_week: int = ACTIVE_WEEK,
    predecessor_sha256: str = PREDECESSOR_SHA256,
) -> dict:
    """Guards, then ``execute_stage``. Every refusal happens before any write."""
    if season != SEASON:
        raise AdjustedStageError(f"The stage runs season {SEASON} only, not {season}")
    storage = benchmarks._local_storage()
    benchmarks._require_clean()
    code = repository_state()
    pins = pins or default_pins()
    predecessor = load_predecessor(storage, expected_sha=predecessor_sha256)
    root = Path(os.environ["CFB_LAB_LOCAL_ROOT"]).expanduser()
    sources = load_sources(storage, root, pins)
    return execute_stage(
        storage, predecessor, sources, pins, code, contract, active_week
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--season", type=int, default=SEASON)
    args = parser.parse_args(argv)
    print(json.dumps(run_stage(season=args.season), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
