"""EPA Increment 6 lab stage: descriptive possession EPA components for 2021.

Reads the passed pilot regular-season receipt, expands the possession ledger over its games, maps
every companion play to exactly one possession and writes possession, play and team-game
components under the complete-possession policy (``src/cks_picks_cfb/epa/aggregate.py``).

    CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6 uv run python -m scripts.research.cfbfastr_epa_possession

Contract: docs/plans/2026-12-09/cfbfastr-epa-adoption.md (Increment 6). The stage is create-once
at ``epa-possession-2021-<sha12>``; the hash covers the stage name, season, the pilot receipt
SHA-256, the byplay_v2 and Silver plays pins and the code SHA. The ledger runs without
outcomes, so the final-score cap is never exercised (``final_score_cap_exercised: false``).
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

from cks_picks_cfb.epa.aggregate import (
    PLAY_KEY,
    TEAM_GAME_COUNTS,
    check_mirror,
    play_components,
    possession_components,
    possession_play_map,
    silver_field_position,
    team_game_components,
)
from cks_picks_cfb.ratings.possession_measurements import build_possession_ledger
from cks_picks_cfb.ratings_lab.artifacts import (
    ResearchArtifact,
    ResearchStorage,
    canonical_json,
)
from scripts.research import cfbfastr_epa_pilot as pilot
from scripts.research import repeatable_signals as screen
from scripts.research import simple_benchmarks as benchmarks

SEASON = 2021
STAGE_NAME = "epa-possession"
STAGE_FILE = f"{STAGE_NAME}.json"
PREDECESSOR_IDENTITY = "epa-pilot-2021-regular-season-e85d3252d4b0"
PREDECESSOR_STAGE = "regular-season"
POSSESSIONS_FILE, PLAYS_FILE, TEAM_GAMES_FILE = (
    "possessions.parquet",
    "plays.parquet",
    "team_games.parquet",
)
REPORT_JSON, REPORT_MD = "report.json", "report.md"
RUNS = benchmarks.RUNS
BINS = [
    "opponent_red_zone",
    "opponent_territory",
    "own_territory",
    "own_deep",
    "invalid",
    "unknown",
]
UNVALIDATED_BINS = ("invalid", "unknown")
# The figures the adoption contract requires the stage to reproduce.
CONTRACT = {
    "incomplete_possessions": 100,
    "retained_plays": 105_148,
    "team_games": 1_698,
    "teams": 227,
}
MODULES = (
    "scripts/research/cfbfastr_epa_possession.py",
    "scripts/research/cfbfastr_epa_pilot.py",
    "src/cks_picks_cfb/epa/aggregate.py",
    "src/cks_picks_cfb/ratings/possession_measurements.py",
)


class PossessionStageError(RuntimeError):
    """A refusal or failed hard check: nothing is written."""


@dataclass
class Predecessor:
    """The verified pilot receipt and the inputs read through it."""

    identity: str
    sha256: str
    games: list[int]
    pins: dict
    companion: pd.DataFrame
    report: dict


# ------------------------------------------------------------------ identity and receipt
def stage_pins(predecessor: Predecessor) -> dict:
    return {
        "pilot_receipt": {
            "identity": predecessor.identity,
            "sha256": predecessor.sha256,
        },
        "byplay_v2": predecessor.pins["byplay_v2"],
        "silver_plays": predecessor.pins["silver_plays"],
    }


def stage_identity(pins: dict, code_sha: str) -> str:
    body = {
        "stage": STAGE_NAME,
        "season": SEASON,
        "pins": pins,
        "code_sha": code_sha,
    }
    digest = hashlib.sha256(canonical_json(screen._json(body))).hexdigest()[:12]
    return f"{STAGE_NAME}-{SEASON}-{digest}"


def load_predecessor(
    storage: ResearchStorage, name: str = PREDECESSOR_IDENTITY
) -> Predecessor:
    """Open the named pilot receipt directly (child checksums verified by ``stage_at``).

    The pilot's ``require_predecessor`` is not used: it re-derives the receipt name from the
    current code SHA, whereas this stage binds to one named receipt.
    """
    try:
        ref, payload = storage.stage_at(pilot.stage_key(name))
    except FileNotFoundError:
        raise PossessionStageError(f"Pilot receipt {name} not found") from None
    meta = payload.get("metadata", {})
    if payload.get("identity") != name or meta.get("identity") != name:
        raise PossessionStageError(f"Pilot receipt {name} does not describe itself")
    if (
        payload.get("stage") != pilot.STAGE_NAME
        or meta.get("stage") != PREDECESSOR_STAGE
    ):
        raise PossessionStageError(
            f"Receipt {name} is not a {PREDECESSOR_STAGE} receipt"
        )
    if meta.get("passed") is not True:
        raise PossessionStageError(f"Pilot receipt {name} did not pass")
    if meta.get("season") != SEASON:
        raise PossessionStageError(f"Pilot receipt {name} is not for season {SEASON}")
    games = meta.get("games")
    if not games or len(set(games)) != len(games):
        raise PossessionStageError(f"Pilot receipt {name} has no unique game list")
    children = {Path(c["key"]).name: c for c in payload["children"]}
    for needed in (pilot.COMPANION_FILE, pilot.REPORT_JSON):
        if needed not in children:
            raise PossessionStageError(f"Pilot receipt {name} lacks {needed}")
    companion = pd.read_parquet(
        io.BytesIO(
            storage.read_output(ResearchArtifact(**children[pilot.COMPANION_FILE]))
        )
    )
    if len(companion) != meta.get("rows"):
        raise PossessionStageError("Companion row count differs from the receipt")
    report = json.loads(
        storage.read_output(ResearchArtifact(**children[pilot.REPORT_JSON]))
    )
    for pin in ("byplay_v2", "silver_plays"):
        if not {"path", "sha256"} <= set(meta["pins"].get(pin, {})):
            raise PossessionStageError(f"Pilot receipt lacks the {pin} pin")
    return Predecessor(
        identity=name,
        sha256=ref.sha256,
        games=sorted(int(g) for g in games),
        pins=meta["pins"],
        companion=pilot._normalized(companion),
        report=report,
    )


def receipt_figures(report: dict) -> dict:
    """The pilot's own figures under the complete-possession policy, from its report."""
    possessions = report["completeness"]["possessions"]
    policy = report["exclusion_policies"]["policies"]["exclude_incomplete_possessions"]
    return {
        "complete_possessions": possessions["complete"],
        "incomplete_possessions": possessions["incomplete"],
        "zero_eligible_possessions": possessions["groups_without_eligible_play"],
        "retained_plays": policy["eligible_plays_retained"],
        "team_games": policy["team_games_retained"],
        "teams": policy["teams_ranked"],
    }


# ------------------------------------------------------------------ gates
def _keys(frame: pd.DataFrame) -> pd.DataFrame:
    return pilot._frame_keys(frame)


def require_play_key_sets(
    companion: pd.DataFrame, v2: pd.DataFrame, play_map: pd.DataFrame
) -> dict:
    """Companion, v2 and expanded-ledger play keys must each be unique and exactly equal."""
    named = {
        "companion": _keys(companion),
        "byplay_v2": _keys(v2),
        "ledger": _keys(play_map),
    }
    problems = []
    for name, frame in named.items():
        if n := int(frame.duplicated().sum()):
            problems.append(f"{name} holds {n} duplicate play keys")
    sets = {
        name: set(frame.itertuples(index=False, name=None))
        for name, frame in named.items()
    }
    for left, right in (("companion", "byplay_v2"), ("companion", "ledger")):
        for a, b in ((left, right), (right, left)):
            if extra := sets[a] - sets[b]:
                problems.append(
                    f"{len(extra)} {a} keys are absent from {b}: {sorted(extra)[:3]}"
                )
    if problems:
        raise PossessionStageError("Play key sets differ: " + "; ".join(problems))
    return {
        "companion_rows": len(named["companion"]),
        "byplay_v2_rows": len(named["byplay_v2"]),
        "ledger_rows": len(named["ledger"]),
        "unique_equal": True,
    }


def red_zone_concordance(plays: pd.DataFrame, v2: pd.DataFrame) -> dict:
    """v2 ``red_zone`` against the Silver bin on rows whose Silver bin is valid.

    A row is valid when its bin is neither ``invalid`` nor ``unknown``. It agrees when
    ``v2.red_zone == 1`` exactly when the bin is ``opponent_red_zone``. The check passes with
    zero disagreements. Rows without a valid bin are counted, never compared.
    """
    joined = plays[[*PLAY_KEY, "epa_field_position_bin"]].merge(
        pilot._normalized(v2[[*PLAY_KEY, "red_zone"]]), on=PLAY_KEY, validate="1:1"
    )
    in_bin = joined["epa_field_position_bin"] == "opponent_red_zone"
    flagged = joined["red_zone"] == 1
    valid = ~joined["epa_field_position_bin"].isin(UNVALIDATED_BINS)
    bad = valid & (in_bin != flagged)
    return {
        "rule": "on valid-bin rows, v2 red_zone == 1 iff bin == opponent_red_zone",
        "valid_rows": int(valid.sum()),
        "disagreements": int(bad.sum()),
        "examples": joined.loc[bad, PLAY_KEY].head(10).values.tolist(),
        "not_compared": {
            b: {
                "rows": int((joined["epa_field_position_bin"] == b).sum()),
                "v2_red_zone_flagged": int(
                    ((joined["epa_field_position_bin"] == b) & flagged).sum()
                ),
            }
            for b in UNVALIDATED_BINS
        },
        "passed": not bool(bad.any()),
    }


def _field_position_tables(plays: pd.DataFrame, v2: pd.DataFrame) -> dict:
    """Pilot coverage comparison by the new bin, and mean ``ep_before`` (diagnostic only)."""
    ppa = pilot._normalized(v2[[*PLAY_KEY, "ppa"]])
    frame = plays.drop(columns="ppa", errors="ignore").merge(
        ppa, on=PLAY_KEY, validate="1:1"
    )
    eligible = frame[frame["epa_eligible"]]
    coverage, ep_before = {}, {}
    for name in BINS:
        part = eligible[eligible["epa_field_position_bin"] == name]
        has_epa, has_ppa = part["epa"].notna(), part["ppa"].notna()
        coverage[name] = {
            **pilot._rates(part),
            "four_way": {
                "both": int((has_epa & has_ppa).sum()),
                "ppa_only": int((has_ppa & ~has_epa).sum()),
                "epa_only": int((has_epa & ~has_ppa).sum()),
                "neither": int((~has_epa & ~has_ppa).sum()),
            },
        }
        values = part["ep_before"].dropna()
        ep_before[name] = {
            "n": len(values),
            "mean": float(values.mean()) if len(values) else None,
        }
    return {
        "coverage_by_bin": coverage,
        "mean_ep_before_by_bin": {
            "diagnostic_only": True,
            "note": "down, distance and time also move EP; not a gate",
            "bins": ep_before,
        },
    }


# ------------------------------------------------------------------ computation
def aggregate(
    predecessor: Predecessor, v2: pd.DataFrame, silver_plays: pd.DataFrame
) -> dict:
    """All stage frames and figures. Raises on the key-set and mapping stop gates."""
    games = predecessor.games
    v2s = pilot._normalized(pilot._stage_rows(v2, games))
    if set(v2s["game_id"]) != set(games):
        raise PossessionStageError("byplay_v2 lacks games of the pilot receipt")
    population = pd.DataFrame({"season": SEASON, "game_id": games})
    possessions, _ = build_possession_ledger(
        byplay=v2s, population=population, play_identity="byplay_v2"
    )
    play_map = possession_play_map(possessions)
    companion = predecessor.companion
    key_sets = require_play_key_sets(companion, v2s, play_map)
    plays = play_components(companion, play_map)  # raises on any non-1 mapping
    silver = pilot._stage_rows(silver_plays, games)
    bins = silver_field_position(companion, silver)
    plays = plays.merge(
        bins[[*PLAY_KEY, "epa_field_position_bin"]], on=PLAY_KEY, validate="1:1"
    )
    poss = possession_components(plays)
    team_games = team_game_components(plays, possessions)
    return {
        "v2": v2s,
        "key_sets": key_sets,
        "plays": plays,
        "possessions": poss,
        "team_games": team_games,
    }


def _pilot_recount(v2: pd.DataFrame, companion: pd.DataFrame) -> dict:
    """The same figures through the pilot's own definitions (``completeness`` and policy (a))."""
    frame = v2[[*PLAY_KEY, "drive_id", "offense"]].merge(
        companion[[*PLAY_KEY, "epa", "epa_eligible"]], on=PLAY_KEY, validate="1:1"
    )
    frame["epa_eligible"] = frame["epa_eligible"].astype(bool)
    possessions = pilot.completeness(frame)["possessions"]
    policy = pilot.exclusion_policies(frame)["policies"][
        "exclude_incomplete_possessions"
    ]
    return {
        "complete_possessions": possessions["complete"],
        "incomplete_possessions": possessions["incomplete"],
        "zero_eligible_possessions": possessions["groups_without_eligible_play"],
        "retained_plays": policy["eligible_plays_retained"],
        "team_games": policy["team_games_retained"],
        "teams": policy["teams_ranked"],
    }


def _new_figures(parts: dict) -> dict:
    status = parts["possessions"]["status"].value_counts()
    offense = parts["team_games"].query("role == 'offense'")
    retained = offense[offense["retained_plays"] > 0]
    return {
        "complete_possessions": int(status.get("complete", 0)),
        "incomplete_possessions": int(status.get("incomplete", 0)),
        "zero_eligible_possessions": int(status.get("zero_eligible", 0)),
        "retained_plays": int(parts["plays"]["retained"].sum()),
        "team_games": len(retained),
        "teams": int(retained["team"].nunique()),
    }


def _mirror(team_games: pd.DataFrame) -> dict:
    sums = {
        role: {
            c: float(team_games.loc[team_games["role"] == role, c].sum())
            for c in TEAM_GAME_COUNTS
        }
        for role in ("offense", "defense")
    }
    try:
        check_mirror(team_games)
        error = None
    except ValueError as exc:
        error = str(exc)
    equal = all(
        np.isclose(sums["offense"][c], sums["defense"][c]) for c in TEAM_GAME_COUNTS
    )
    return {
        "sums": sums,
        "error": error,
        "passed": error is None and equal,
    }


def hard_checks(
    parts: dict,
    predecessor: Predecessor,
    contract: dict | None,
    red_zone: dict,
) -> dict:
    new = _new_figures(parts)
    recount = _pilot_recount(parts["v2"], predecessor.companion)
    receipt = receipt_figures(predecessor.report)
    reproduction = {
        name: {
            "stage": new[name],
            "pilot_definitions": recount[name],
            "receipt": receipt[name],
            "contract": None if contract is None else contract.get(name),
            "passed": new[name] == recount[name] == receipt[name]
            and (contract is None or contract.get(name) in (None, receipt[name])),
        }
        for name in new
    }
    mirror = _mirror(parts["team_games"])
    return {
        # Both are stop gates that raise inside ``aggregate``; reaching here means they held.
        "key_sets": {**parts["key_sets"], "passed": True},
        "every_companion_play_maps_once": {
            "companion_rows": len(predecessor.companion),
            "passed": True,
        },
        "reproduces_pilot": {
            "figures": reproduction,
            "passed": all(v["passed"] for v in reproduction.values()),
        },
        "red_zone_concordance": red_zone,
        "mirror": mirror,
    }


# ------------------------------------------------------------------ report
def build_report(
    identity: str,
    predecessor: Predecessor,
    pins: dict,
    parts: dict,
    checks: dict,
    code: dict,
) -> dict:
    figures = {n: v for n, v in checks["reproduces_pilot"]["figures"].items()}
    plays = parts["plays"]
    tables = _field_position_tables(plays, parts["v2"])
    return screen._json(
        {
            "schema_version": "epa_possession_report_v1",
            "stage": STAGE_NAME,
            "season": SEASON,
            "identity": identity,
            "passed": all(c["passed"] for c in checks.values()),
            "final_score_cap_exercised": False,
            "predecessor": {
                "identity": predecessor.identity,
                "stage_sha256": predecessor.sha256,
                "games": len(predecessor.games),
            },
            "pins": pins,
            "repository": code,
            "status_counts": {
                "possessions": {
                    k.removesuffix("_possessions"): v["stage"]
                    for k, v in figures.items()
                    if k.endswith("_possessions")
                },
                "plays": {
                    "companion": len(plays),
                    "eligible": int(plays["epa_eligible"].sum()),
                    "valued_eligible": int(
                        (plays["epa_eligible"] & plays["epa"].notna()).sum()
                    ),
                    "retained": int(plays["retained"].sum()),
                },
            },
            "retained_plays": figures["retained_plays"]["stage"],
            "distinct_offense_team_games_retained": figures["team_games"]["stage"],
            "teams": figures["teams"]["stage"],
            "reproduction": figures,
            "mirror": checks["mirror"],
            "field_position": {
                "red_zone_concordance": checks["red_zone_concordance"],
                **tables,
            },
            "checks": {name: c["passed"] for name, c in checks.items()},
        }
    )


def _table(headers: list[str], rows: list[list]) -> list[str]:
    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return out + [""]


def render_markdown(report: dict) -> str:
    fp = report["field_position"]
    lines = [
        f"# EPA possession components, {report['season']}",
        "",
        f"- Identity: `{report['identity']}`",
        f"- Pilot receipt: `{report['predecessor']['identity']}` "
        f"(`{report['predecessor']['stage_sha256']}`), {report['predecessor']['games']} games",
        f"- Passed: {report['passed']}; final-score cap exercised: "
        f"{report['final_score_cap_exercised']}",
        "",
        "## Reproduction of the pilot figures",
        "",
        *_table(
            ["figure", "stage", "pilot definitions", "receipt", "contract", "ok"],
            [
                [
                    n,
                    v["stage"],
                    v["pilot_definitions"],
                    v["receipt"],
                    v["contract"],
                    v["passed"],
                ]
                for n, v in report["reproduction"].items()
            ],
        ),
        "## Play status",
        "",
        *_table(
            ["count", "value"],
            [[f"{k} plays", v] for k, v in report["status_counts"]["plays"].items()]
            + [
                [f"{k} possessions", v]
                for k, v in report["status_counts"]["possessions"].items()
            ],
        ),
        f"Distinct offense team-games retained: {report['distinct_offense_team_games_retained']}; "
        f"teams: {report['teams']}.",
        "",
        "## Offense and defense mirror sums",
        "",
        *_table(
            ["count", "offense", "defense"],
            [
                [
                    c,
                    report["mirror"]["sums"]["offense"][c],
                    report["mirror"]["sums"]["defense"][c],
                ]
                for c in TEAM_GAME_COUNTS
            ],
        ),
        "## Coverage by Silver field-position bin (eligible plays)",
        "",
        "`invalid` and `unknown` are separate bins and are never imputed.",
        "",
        *_table(
            ["bin", "plays", "EPA", "PPA", "both", "ppa_only", "epa_only", "neither"],
            [
                [b, c["plays"], c["epa"], c["ppa"], *c["four_way"].values()]
                for b, c in fp["coverage_by_bin"].items()
            ],
        ),
        "## Red-zone concordance",
        "",
        f"Rule: {fp['red_zone_concordance']['rule']}.",
        f"Valid rows {fp['red_zone_concordance']['valid_rows']}, disagreements "
        f"{fp['red_zone_concordance']['disagreements']}.",
        "",
        *_table(
            ["bin not compared", "rows", "v2 red_zone flagged"],
            [
                [b, v["rows"], v["v2_red_zone_flagged"]]
                for b, v in fp["red_zone_concordance"]["not_compared"].items()
            ],
        ),
        "## Mean ep_before by bin (diagnostic only)",
        "",
        *_table(
            ["bin", "n", "mean ep_before"],
            [
                [b, v["n"], v["mean"]]
                for b, v in fp["mean_ep_before_by_bin"]["bins"].items()
            ],
        ),
    ]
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


def _read_pinned(
    root: Path, pin: dict, columns: list[str] | None = None
) -> pd.DataFrame:
    path = root / pin["path"]
    digest = pilot._sha256_file(path)
    if digest != pin["sha256"]:
        raise PossessionStageError(f"SHA-256 mismatch for {path}: {digest}")
    frame = pd.read_parquet(path, columns=columns)
    if "rows" in pin and len(frame) != pin["rows"]:
        raise PossessionStageError(f"Row count differs from the pin for {path}")
    return frame


def load_frames(pins: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """byplay_v2 and Silver plays, each read at the SHA-256 the pilot receipt pinned."""
    root = Path(os.environ["CFB_LAB_LOCAL_ROOT"]).expanduser()
    return (
        _read_pinned(root, pins["byplay_v2"]),
        _read_pinned(
            root,
            pins["silver_plays"],
            ["season", "game_id", "play_id", "yards_to_goal"],
        ),
    )


def _sorted(frame: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    return frame.sort_values(by, kind="mergesort").reset_index(drop=True)


def execute_stage(
    storage: ResearchStorage,
    predecessor: Predecessor,
    v2: pd.DataFrame,
    silver_plays: pd.DataFrame,
    code: dict,
    contract: dict | None = CONTRACT,
) -> dict:
    pins = stage_pins(predecessor)
    identity = stage_identity(pins, code["code_sha"])
    parts = aggregate(predecessor, v2, silver_plays)
    red_zone = red_zone_concordance(parts["plays"], parts["v2"])
    checks = hard_checks(parts, predecessor, contract, red_zone)
    if failed := [name for name, check in checks.items() if not check["passed"]]:
        raise PossessionStageError(
            f"Hard checks failed: {failed}: "
            + json.dumps(screen._json({n: checks[n] for n in failed}), sort_keys=True)
        )
    report = build_report(identity, predecessor, pins, parts, checks, code)
    plays = _sorted(
        parts["plays"][
            [
                *PLAY_KEY,
                "possession_id",
                "epa",
                "epa_missing_reason",
                "epa_eligible",
                "possession_status",
                "retained",
                "contribution",
                "epa_field_position_bin",
            ]
        ],
        PLAY_KEY,
    )
    possessions = _sorted(
        parts["possessions"], ["season", "game_id", "drive_id", "offense"]
    )
    team_games = _sorted(parts["team_games"], ["season", "game_id", "team", "role"])
    base = f"{RUNS}/{identity}"
    children: list[ResearchArtifact] = [
        storage.write(key=f"{base}/{name}", data=pilot._frame_bytes(frame))
        for name, frame in (
            (POSSESSIONS_FILE, possessions),
            (PLAYS_FILE, plays),
            (TEAM_GAMES_FILE, team_games),
        )
    ]
    children += [
        storage.write(key=f"{base}/{REPORT_JSON}", data=canonical_json(report)),
        storage.write(key=f"{base}/{REPORT_MD}", data=render_markdown(report).encode()),
    ]
    metadata = screen._json(
        {
            "schema_version": "epa_possession_stage_v1",
            "stage": STAGE_NAME,
            "season": SEASON,
            "identity": identity,
            "passed": True,
            "final_score_cap_exercised": False,
            "checks": report["checks"],
            "pins": pins,
            "repository": code,
            "rows": {
                "possessions": len(possessions),
                "plays": len(plays),
                "team_games": len(team_games),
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
        "retained_plays": report["retained_plays"],
        "team_games": report["distinct_offense_team_games_retained"],
        "teams": report["teams"],
    }


def run_stage(
    *, season: int = SEASON, loader=None, contract: dict | None = CONTRACT
) -> dict:
    """Guards, then ``execute_stage``. Every refusal happens before any read or write."""
    if season != SEASON:
        raise PossessionStageError(f"The stage runs season {SEASON} only, not {season}")
    storage = benchmarks._local_storage()
    benchmarks._require_clean()
    code = repository_state()
    predecessor = load_predecessor(storage)
    v2, silver_plays = (loader or load_frames)(predecessor.pins)
    return execute_stage(storage, predecessor, v2, silver_plays, code, contract)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--season", type=int, default=SEASON)
    args = parser.parse_args(argv)
    print(json.dumps(run_stage(season=args.season), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
