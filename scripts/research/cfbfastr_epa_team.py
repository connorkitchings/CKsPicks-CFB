"""EPA Increment 7 lab stage: team-game and team-season EPA aggregation for 2021.

Opens the committed Increment 6 receipt (``epa-possession-2021-2337324d6b32``), reads its plays,
possessions and team-game children without recomputing them, joins week, down, dropback and
rush_attempt from the pinned ``byplay_v2`` and writes the five ``cfbfastr_*`` metrics per team
game plus cumulative season snapshots (``src/cks_picks_cfb/epa/team_metrics.py``).

    CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6 uv run python -m scripts.research.cfbfastr_epa_team

Contract: docs/plans/2026-12-09/cfbfastr-epa-adoption.md (Increment 7). The stage is create-once
at ``epa-team-2021-<sha12>``; the hash covers the stage name, season, the Increment 6 receipt
SHA-256, the byplay_v2 pin and the code SHA.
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

from cks_picks_cfb.data.schema_contracts import schema_for
from cks_picks_cfb.epa.team_metrics import (
    COVERAGE_COUNTS,
    season_snapshots,
    team_game_metrics,
)
from cks_picks_cfb.metrics.contracts import team_game_epa_problems
from cks_picks_cfb.metrics.registry import (
    CFBFASTR_METRICS,
    CFBFASTR_SOURCE,
    cfbfastr_registry_checksum,
)
from cks_picks_cfb.ratings_lab.artifacts import (
    ResearchArtifact,
    ResearchStorage,
    canonical_json,
)
from scripts.research import cfbfastr_epa_pilot as pilot
from scripts.research import cfbfastr_epa_possession as possession
from scripts.research import repeatable_signals as screen
from scripts.research import simple_benchmarks as benchmarks

SEASON = 2021
STAGE_NAME = "epa-team"
STAGE_FILE = f"{STAGE_NAME}.json"
PREDECESSOR_IDENTITY = "epa-possession-2021-2337324d6b32"
# SHA-256 of ``epa-possession.json``, as committed in the adoption plan.
PREDECESSOR_SHA256 = "4c3430d2a2b9c5dd32df87e52f496081b8e7f18e4fa75e91868226b33d6f4aa0"
SCHEMA = ("team_game_epa", "team_game_epa_v1")
GAME_METRICS_FILE = "team_game_metrics.parquet"
SNAPSHOTS_FILE = "season_snapshots.parquet"
REPORT_JSON, REPORT_MD = "report.json", "report.md"
RUNS = benchmarks.RUNS
TOLERANCE = 1e-9
V2_COLUMNS = [
    "season",
    "game_id",
    "source_play_id",
    "week",
    "down",
    "dropback",
    "rush_attempt",
]
KEY = ["season", "game_id", "team", "opponent", "role"]
LEADERS = 5
# Offense-only 2021 totals the adoption contract requires (Increment 6 figures).
CONTRACT = {
    "retained_plays": 105_148,
    "complete_possessions": 18_943,
    "team_games": 1_698,
    "teams": 227,
}
MODULES = (
    "scripts/research/cfbfastr_epa_team.py",
    "scripts/research/cfbfastr_epa_possession.py",
    "src/cks_picks_cfb/epa/team_metrics.py",
    "src/cks_picks_cfb/metrics/registry.py",
    "src/cks_picks_cfb/metrics/contracts.py",
    "src/cks_picks_cfb/data/schema_contracts.py",
)


class TeamStageError(RuntimeError):
    """A refusal or failed hard check: nothing is written."""


@dataclass
class Predecessor:
    """The verified Increment 6 receipt and the children read through it."""

    identity: str
    sha256: str
    pins: dict
    plays: pd.DataFrame
    possessions: pd.DataFrame
    team_games: pd.DataFrame


# ------------------------------------------------------------------ identity and receipt
def stage_pins(predecessor: Predecessor) -> dict:
    return {
        "possession_receipt": {
            "identity": predecessor.identity,
            "sha256": predecessor.sha256,
        },
        "byplay_v2": predecessor.pins["byplay_v2"],
    }


def stage_identity(pins: dict, code_sha: str) -> str:
    body = {"stage": STAGE_NAME, "season": SEASON, "pins": pins, "code_sha": code_sha}
    digest = hashlib.sha256(canonical_json(screen._json(body))).hexdigest()[:12]
    return f"{STAGE_NAME}-{SEASON}-{digest}"


def load_predecessor(
    storage: ResearchStorage,
    name: str = PREDECESSOR_IDENTITY,
    expected_sha: str = PREDECESSOR_SHA256,
) -> Predecessor:
    """Open the named Increment 6 receipt (child checksums verified by ``stage_at``).

    The receipt's own SHA-256 must equal ``expected_sha``, so a same-named receipt with altered
    metadata is refused even when its children are intact.
    """
    try:
        ref, payload = storage.stage_at(f"{RUNS}/{name}/{possession.STAGE_FILE}")
    except FileNotFoundError:
        raise TeamStageError(f"Possession receipt {name} not found") from None
    if ref.sha256 != expected_sha:
        raise TeamStageError(
            f"Possession receipt {name} has SHA-256 {ref.sha256}, expected {expected_sha}"
        )
    meta = payload.get("metadata", {})
    if payload.get("identity") != name or meta.get("identity") != name:
        raise TeamStageError(f"Possession receipt {name} does not describe itself")
    if payload.get("stage") != possession.STAGE_NAME:
        raise TeamStageError(f"Receipt {name} is not a {possession.STAGE_NAME} receipt")
    if meta.get("passed") is not True:
        raise TeamStageError(f"Possession receipt {name} did not pass")
    if meta.get("season") != SEASON:
        raise TeamStageError(f"Possession receipt {name} is not for season {SEASON}")
    if not {"path", "sha256"} <= set(meta.get("pins", {}).get("byplay_v2", {})):
        raise TeamStageError(f"Possession receipt {name} lacks the byplay_v2 pin")
    children = {Path(c["key"]).name: c for c in payload["children"]}
    frames = {}
    for needed in (
        possession.PLAYS_FILE,
        possession.POSSESSIONS_FILE,
        possession.TEAM_GAMES_FILE,
    ):
        if needed not in children:
            raise TeamStageError(f"Possession receipt {name} lacks {needed}")
        frames[needed] = pd.read_parquet(
            io.BytesIO(storage.read_output(ResearchArtifact(**children[needed])))
        )
    return Predecessor(
        identity=name,
        sha256=ref.sha256,
        pins=meta["pins"],
        plays=frames[possession.PLAYS_FILE],
        possessions=frames[possession.POSSESSIONS_FILE],
        team_games=frames[possession.TEAM_GAMES_FILE],
    )


# ------------------------------------------------------------------ hard checks
def _close(left: pd.Series | np.ndarray, right: pd.Series | np.ndarray) -> np.ndarray:
    return np.abs(np.asarray(left, float) - np.asarray(right, float)) <= TOLERANCE


def _result(problems: list[str], **detail) -> dict:
    return {**detail, "problems": problems[:5], "passed": not problems}


def check_reconciliation(game: pd.DataFrame, team_games: pd.DataFrame) -> dict:
    """Key set, five metrics per team-game, and agreement with the Increment 6 team games."""
    problems = []
    theirs = team_games[KEY].assign(
        season=lambda f: f["season"].astype("int64"),
        game_id=lambda f: f["game_id"].astype("int64"),
    )
    if theirs.duplicated().any():
        problems.append("Increment 6 team games hold duplicate keys")
    ours = game[KEY].drop_duplicates()
    sides = {
        "stage": set(ours.itertuples(index=False, name=None)),
        "increment6": set(theirs.itertuples(index=False, name=None)),
    }
    for a, b in (("stage", "increment6"), ("increment6", "stage")):
        if extra := sides[a] - sides[b]:
            problems.append(
                f"{len(extra)} {a} keys absent from {b}: {sorted(extra)[:2]}"
            )
    names = {m.metric for m in CFBFASTR_METRICS}
    per_group = game.groupby(KEY)["metric"].agg(
        lambda s: len(s) == len(names) and set(s) == names
    )
    if not per_group.all():
        problems.append(
            f"{int((~per_group).sum())} team-game rows lack exactly the five metrics"
        )
    joined = game.merge(team_games, on=KEY, how="inner", suffixes=("", "_i6"))
    play = joined[joined["metric"] == "cfbfastr_epa_per_play"]
    poss = joined[joined["metric"] == "cfbfastr_epa_per_possession"]
    for label, ok in (
        ("per-play numerator != epa_sum", _close(play["numerator"], play["epa_sum"])),
        (
            "per-play denominator != retained_plays",
            play["denominator"].to_numpy() == play["retained_plays_i6"].to_numpy(),
        ),
        (
            "per-possession denominator != complete_possessions",
            poss["denominator"].to_numpy()
            == poss["complete_possessions_i6"].to_numpy(),
        ),
    ):
        if not ok.all():
            problems.append(f"{int((~ok).sum())} rows: {label}")
    for count in COVERAGE_COUNTS:
        if (joined[count] != joined[f"{count}_i6"]).any():
            problems.append(f"{count} differs from Increment 6")
    return _result(problems, rows=len(game), team_games=len(sides["stage"]))


def check_mirror(game: pd.DataFrame) -> dict:
    """Every defense row equals the opposing offense row for the same metric."""
    columns = ["numerator", "denominator", *COVERAGE_COUNTS]
    key = ["season", "game_id", "team", "metric"]
    offense = game[game["role"] == "offense"].set_index(key)
    defense = game[game["role"] == "defense"]
    expected = offense.reindex(
        pd.MultiIndex.from_frame(
            defense[["season", "game_id", "opponent", "metric"]].set_axis(key, axis=1)
        )
    )
    actual = defense.set_axis(expected.index)
    problems = []
    if len(offense) != len(defense) or expected["numerator"].isna().any():
        problems.append("defense rows lack a matching offense row")
    else:
        for column in columns:
            if not _close(actual[column], expected[column]).all():
                problems.append(
                    f"{column} differs between defense and opposing offense"
                )
        both_null = actual["value"].isna() & expected["value"].isna()
        if not (both_null | _close(actual["value"], expected["value"])).all():
            problems.append("value differs between defense and opposing offense")
    return _result(problems, defense_rows=len(defense))


def _pool(frame: pd.DataFrame) -> pd.DataFrame:
    return (
        frame.groupby(["season", "team", "role", "metric"])
        .agg(
            numerator=("numerator", "sum"),
            denominator=("denominator", "sum"),
            games=("game_id", "nunique"),
        )
        .reset_index()
    )


def _differences(pooled: pd.DataFrame, snapshot: pd.DataFrame) -> int:
    on = ["season", "team", "role", "metric"]
    both = pooled.merge(
        snapshot, on=on, how="outer", suffixes=("", "_s"), indicator=True
    )
    bad = both["_merge"] != "both"
    both = both[~bad]
    return int(bad.sum()) + int(
        (
            ~_close(both["numerator"], both["numerator_s"])
            | ~_close(both["denominator"], both["denominator_s"])
            | (both["games"] != both["games_s"])
        ).sum()
    )


def check_pooling(
    game: pd.DataFrame, snapshots: pd.DataFrame, as_of: list[int]
) -> dict:
    """Each snapshot equals the summed game components of ``week < as_of_week``."""
    problems = []
    if sorted(snapshots["as_of_week"].unique()) != sorted(as_of):
        problems.append("snapshot as-of weeks differ from the expected weeks")
    for week in as_of:
        part = snapshots[snapshots["as_of_week"] == week]
        if n := _differences(_pool(game[game["week"] < week]), part):
            problems.append(f"as_of_week {week}: {n} pooled rows differ")
    return _result(problems, snapshots=len(as_of))


def check_last_snapshot(
    game: pd.DataFrame, snapshots: pd.DataFrame, as_of: list[int]
) -> dict:
    """The last snapshot equals the all-games pool."""
    last = snapshots[snapshots["as_of_week"] == max(as_of)]
    n = _differences(_pool(game), last)
    return _result(
        [f"{n} rows differ from the all-games pool"] if n else [],
        as_of_week=max(as_of),
    )


def check_contract_rows(game: pd.DataFrame) -> dict:
    problems = team_game_epa_problems(game)
    return _result(problems, rows=len(game))


def season_totals(game: pd.DataFrame) -> dict:
    """Offense-only season figures from the metric rows."""
    offense = game[game["role"] == "offense"]
    per_play = offense[offense["metric"] == "cfbfastr_epa_per_play"]
    per_poss = offense[offense["metric"] == "cfbfastr_epa_per_possession"]
    retained = per_play[per_play["denominator"] > 0]
    return {
        "retained_plays": int(per_play["denominator"].sum()),
        "complete_possessions": int(per_poss["denominator"].sum()),
        "team_games": len(retained),
        "teams": int(retained["team"].nunique()),
    }


def check_season_totals(game: pd.DataFrame, contract: dict | None) -> dict:
    figures = season_totals(game)
    problems = []
    if contract is not None:
        for name, want in contract.items():
            if figures[name] != want:
                problems.append(f"{name}: {figures[name]} != contract {want}")
    return _result(problems, figures=figures, contract=contract)


def hard_checks(
    game: pd.DataFrame,
    snapshots: pd.DataFrame,
    team_games: pd.DataFrame,
    as_of: list[int],
    contract: dict | None,
) -> dict:
    return {
        "reconciles_increment6": check_reconciliation(game, team_games),
        "season_totals": check_season_totals(game, contract),
        "offense_defense_mirror": check_mirror(game),
        "season_pools_equal_game_sums": check_pooling(game, snapshots, as_of),
        "last_snapshot_equals_full_season": check_last_snapshot(game, snapshots, as_of),
        "rows_satisfy_contract": check_contract_rows(game),
    }


# ------------------------------------------------------------------ report
def _coverage(game: pd.DataFrame) -> dict:
    out = {}
    for (metric, role), part in game.groupby(["metric", "role"]):
        out.setdefault(metric, {})[role] = {
            "rows": len(part),
            "null_denominator_rows": int((part["denominator"] == 0).sum()),
            "numerator": float(part["numerator"].sum()),
            "denominator": float(part["denominator"].sum()),
        }
    return out


def _leaders(snapshots: pd.DataFrame, as_of: int) -> dict:
    full = snapshots[(snapshots["as_of_week"] == as_of) & snapshots["value"].notna()]
    out = {}
    for (metric, role), part in full.groupby(["metric", "role"]):
        part = part.sort_values(["value", "team"], ascending=[False, True])
        cols = ["team", "value", "numerator", "denominator", "games"]
        out.setdefault(metric, {})[role] = {
            "leaders": part.head(LEADERS)[cols].to_dict("records"),
            "trailers": part.tail(LEADERS).iloc[::-1][cols].to_dict("records"),
            "teams_with_value": len(part),
        }
    return out


def build_report(
    identity: str,
    predecessor: Predecessor,
    pins: dict,
    game: pd.DataFrame,
    snapshots: pd.DataFrame,
    as_of: list[int],
    checks: dict,
    code: dict,
) -> dict:
    return screen._json(
        {
            "schema_version": "epa_team_report_v1",
            "stage": STAGE_NAME,
            "season": SEASON,
            "identity": identity,
            "passed": all(c["passed"] for c in checks.values()),
            "descriptive_only": True,
            "tolerance": TOLERANCE,
            "predecessor": {
                "identity": predecessor.identity,
                "stage_sha256": predecessor.sha256,
            },
            "pins": pins,
            "repository": code,
            "registry": {
                "source": CFBFASTR_SOURCE,
                "checksum": cfbfastr_registry_checksum(),
                "schema": {"dataset": SCHEMA[0], "sha256": schema_for(*SCHEMA).sha256},
            },
            "as_of_weeks": as_of,
            "season_totals": checks["season_totals"]["figures"],
            "coverage": _coverage(game),
            "full_season": _leaders(snapshots, max(as_of)),
            "checks": {name: c["passed"] for name, c in checks.items()},
        }
    )


def _table(headers: list[str], rows: list[list]) -> list[str]:
    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return out + [""]


def render_markdown(report: dict) -> str:
    lines = [
        f"# EPA team-game and team-season aggregation, {report['season']}",
        "",
        f"- Identity: `{report['identity']}`",
        f"- Possession receipt: `{report['predecessor']['identity']}` "
        f"(`{report['predecessor']['stage_sha256']}`)",
        f"- Passed: {report['passed']}. Descriptive only; float sums compared at "
        f"tolerance {report['tolerance']}.",
        f"- Snapshots as of weeks {report['as_of_weeks'][0]} to {report['as_of_weeks'][-1]}.",
        "",
        "## Season totals (offense)",
        "",
        *_table(
            ["figure", "value"], [[k, v] for k, v in report["season_totals"].items()]
        ),
        "## Coverage and null denominators",
        "",
        *_table(
            ["metric", "role", "rows", "null denominators", "numerator", "denominator"],
            [
                [
                    m,
                    r,
                    c["rows"],
                    c["null_denominator_rows"],
                    c["numerator"],
                    c["denominator"],
                ]
                for m, roles in report["coverage"].items()
                for r, c in roles.items()
            ],
        ),
        "## Full-season leaders and trailers",
        "",
    ]
    for metric, roles in report["full_season"].items():
        for role, part in roles.items():
            lines += [f"### {metric} ({role}), {part['teams_with_value']} teams", ""]
            lines += _table(
                ["rank", "team", "value", "denominator", "games"],
                [
                    [
                        f"{label} {i}",
                        t["team"],
                        round(t["value"], 4),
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


def load_frames(pins: dict) -> pd.DataFrame:
    """byplay_v2 at the SHA-256 the possession receipt pinned; stops without the play flags."""
    root = Path(os.environ["CFB_LAB_LOCAL_ROOT"]).expanduser()
    frame = possession._read_pinned(root, pins["byplay_v2"])
    if missing := [c for c in V2_COLUMNS if c not in frame.columns]:
        raise TeamStageError(
            f"byplay_v2 lacks {missing}; stop gate, no play_type fallback is allowed"
        )
    return frame[V2_COLUMNS]


def _sorted(frame: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    return frame.sort_values(by, kind="mergesort").reset_index(drop=True)


def execute_stage(
    storage: ResearchStorage,
    predecessor: Predecessor,
    v2: pd.DataFrame,
    code: dict,
    contract: dict | None = CONTRACT,
) -> dict:
    pins = stage_pins(predecessor)
    identity = stage_identity(pins, code["code_sha"])
    if missing := [c for c in V2_COLUMNS if c not in v2.columns]:
        raise TeamStageError(f"byplay_v2 lacks {missing}; no play_type fallback")
    game = team_game_metrics(predecessor.plays, predecessor.possessions, v2)
    as_of = list(range(2, int(game["week"].max()) + 2))
    snapshots = season_snapshots(game, as_of_weeks=as_of)
    checks = hard_checks(game, snapshots, predecessor.team_games, as_of, contract)
    if failed := [name for name, check in checks.items() if not check["passed"]]:
        raise TeamStageError(
            f"Hard checks failed: {failed}: "
            + json.dumps(screen._json({n: checks[n] for n in failed}), sort_keys=True)
        )
    report = build_report(
        identity, predecessor, pins, game, snapshots, as_of, checks, code
    )
    game = _sorted(game, ["season", "game_id", "role", "team", "metric"])
    snapshots = _sorted(snapshots, ["season", "as_of_week", "role", "team", "metric"])
    base = f"{RUNS}/{identity}"
    children: list[ResearchArtifact] = [
        storage.write(key=f"{base}/{name}", data=pilot._frame_bytes(frame))
        for name, frame in ((GAME_METRICS_FILE, game), (SNAPSHOTS_FILE, snapshots))
    ]
    children += [
        storage.write(key=f"{base}/{REPORT_JSON}", data=canonical_json(report)),
        storage.write(key=f"{base}/{REPORT_MD}", data=render_markdown(report).encode()),
    ]
    metadata = screen._json(
        {
            "schema_version": "epa_team_stage_v1",
            "stage": STAGE_NAME,
            "season": SEASON,
            "identity": identity,
            "passed": True,
            "checks": report["checks"],
            "pins": pins,
            "repository": code,
            "registry_checksum": cfbfastr_registry_checksum(),
            "metric_source": CFBFASTR_SOURCE,
            "schema": {"dataset": SCHEMA[0], "sha256": schema_for(*SCHEMA).sha256},
            "rows": {
                "team_game_metrics": len(game),
                "season_snapshots": len(snapshots),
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
        "season_totals": report["season_totals"],
    }


def run_stage(
    *,
    season: int = SEASON,
    loader=None,
    contract: dict | None = CONTRACT,
    predecessor_sha256: str = PREDECESSOR_SHA256,
) -> dict:
    """Guards, then ``execute_stage``. Every refusal happens before any write."""
    if season != SEASON:
        raise TeamStageError(f"The stage runs season {SEASON} only, not {season}")
    storage = benchmarks._local_storage()
    benchmarks._require_clean()
    code = repository_state()
    predecessor = load_predecessor(storage, expected_sha=predecessor_sha256)
    v2 = (loader or load_frames)(predecessor.pins)
    return execute_stage(storage, predecessor, v2, code, contract)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--season", type=int, default=SEASON)
    args = parser.parse_args(argv)
    print(json.dumps(run_stage(season=args.season), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
