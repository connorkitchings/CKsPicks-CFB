"""Sealed season release candidates that pass the REAL verification.

A candidate is the bytes ``runner.prepare`` hands to staging (run manifest,
``season_verification_v2`` report, serving-projection payload, and the pinned
revision manifest), chained by checksums exactly as the runner writes them. The payload is
``test_season_verification.synthetic_payload`` for the candidate's own run id, so
``verification.derive_checks`` / ``validate_report`` pass on it unmodified.
Candidates are of the staging set unless a retained set is named.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Iterable

import pandas as pd

from cks_picks_cfb.charts.team_epa import build_team_epa_snapshots, build_team_game_epa
from cks_picks_cfb.epa.team_metrics import team_game_metrics
from cks_picks_cfb.season import projection_charts
from cks_picks_cfb.season import verification as v
from cks_picks_cfb.season.manifest import canonical, sha
from cks_picks_cfb.season.projection_common import (
    PROJECTION_SETS,
    STAGING_PROJECTION_SET,
    epa_source,
)
from tests.test_season_verification import (
    IDENTITY,
    OUTPUT_REFS,
    REVISION_RAW,
    passing_prepare,
    synthetic_payload,
)

#: The owner policy every candidate identity satisfies.
POLICY = {
    "model_manifest_sha256": IDENTITY["model_manifest_sha256"],
    "workflow_version": IDENTITY["workflow_version"],
    "grading_policy_sha256": IDENTITY["grading_policy_sha256"],
}


def identity_for(label: str) -> dict:
    """A run identity per label: same model/policy, distinct config (and run id)."""
    return {**IDENTITY, "config_sha": sha(label.encode())}


def run_id(label: str) -> str:
    return v.run_id_for(identity_for(label))


def payload_for(label: str) -> dict[str, list[dict]]:
    """The consistent synthetic payload of ``label``'s run."""
    identity = identity_for(label)
    lineage = v.lineage_identities(identity, OUTPUT_REFS)
    return synthetic_payload(run_id(label), lineage["rating"], lineage["measurement"])


def epa_team_games(team_games: Iterable[dict]) -> pd.DataFrame:
    """Increment 7 team-game metrics for the games of ``team_game_stats`` rows.

    Each offense has two retained plays (a first-down dropback and a second-down
    rush) in one complete possession and one ineligible play in another, with EPA
    that differs by team and game.
    """
    plays, possessions, v2 = [], [], []
    for row in team_games:
        game, team = int(row["game_id"]), row["team"]
        base = (sum(map(ord, team)) % 7) / 10 + (game % 5) / 100
        for n, (down, dropback, eligible) in enumerate(
            ((1, 1, True), (2, 0, True), (1, 0, False))
        ):
            possession = f"{game}-{team}-{int(not eligible)}"
            key = {"season": 2026, "game_id": game, "source_play_id": f"{team}-{n}"}
            epa = base - n / 4 if eligible else None
            plays.append(
                {
                    **key,
                    "possession_id": possession,
                    "epa": epa,
                    "epa_eligible": eligible,
                    "possession_status": "complete" if eligible else "zero_eligible",
                    "retained": eligible,
                    "contribution": epa if eligible else 0.0,
                }
            )
            possessions.append(
                {
                    "possession_id": possession,
                    "offense": team,
                    "defense": row["opponent"],
                }
            )
            v2.append(
                {
                    **key,
                    "week": row["week"],
                    "down": down,
                    "dropback": dropback,
                    "rush_attempt": 1 - dropback,
                }
            )
    return team_game_metrics(
        pd.DataFrame(plays),
        pd.DataFrame(possessions).drop_duplicates(),
        pd.DataFrame(v2),
    )


def as_resume_v2(payload: dict, active_week: int = 2) -> dict[str, list[dict]]:
    """The ``resume_v2`` form of a consistent ``resume_v1`` payload without PPA rows."""
    team_games = pd.DataFrame(payload["team_game_stats"])
    game_epa = build_team_game_epa(
        epa_team_games(payload["team_game_stats"]), team_games
    )
    snapshots = build_team_epa_snapshots(game_epa, season=2026, active_week=active_week)
    tables = {
        **payload,
        "team_game_stats": [
            {**row, **dict.fromkeys(projection_charts.PPA_GAME_COLUMNS)}
            for row in payload["team_game_stats"]
        ],
        "team_game_epa": projection_charts._rows("team_game_epa", game_epa),
        "team_epa_snapshots": projection_charts._rows("team_epa_snapshots", snapshots),
    }
    return {
        name: tables[name]
        for name in ("prediction_runs", *PROJECTION_SETS["resume_v2"])
    }


def staged_payload(
    label: str, projection_set: str = STAGING_PROJECTION_SET
) -> dict[str, list[dict]]:
    """``label``'s payload as a candidate of ``projection_set`` carries it.

    ``payload_for`` is the PPA (``resume_v1``) form; cfbfastR sets convert it.
    """
    payload = payload_for(label)
    if epa_source(projection_set) == "cfbfastr":
        return as_resume_v2(payload)
    return payload


def rename_venue(payload: dict) -> None:
    """A content change every check still accepts (same identity, other bytes)."""
    for row in payload["game_venues"]:
        row["city"] = "Elsewhere"


def seal(
    label: str,
    payload: dict,
    *,
    reported_payload: dict | None = None,
    edit_report: Callable[[dict], None] | None = None,
    identity: dict | None = None,
) -> dict[str, bytes]:
    """Manifest/report/payload/revision bytes for ``payload`` under ``label``'s identity.

    ``identity`` replaces ``identity_for(label)``, for a run of another week.
    The report is computed by ``verification.assemble_report`` from
    ``reported_payload`` (default: ``payload`` itself) with prepare checks whose
    yardage evidence is bound to it, then ``edit_report`` may forge it; the
    manifest binds the exact payload bytes and report bytes.
    """
    identity = identity or identity_for(label)
    release_id = v.run_id_for(identity)
    projection_raw = canonical(payload)
    refs = {
        **OUTPUT_REFS,
        "serving_projections": {
            "uri": f"/prepared/{release_id}/serving-projections.json",
            "logical_uri": f"season-run:{release_id}/serving-projections.json",
            "sha256": sha(projection_raw),
            "rows": sum(map(len, payload.values())),
        },
    }
    context = {"identity": identity, "output_refs": refs}
    reported = copy.deepcopy(reported_payload or payload)
    report = v.assemble_report(reported, context, passing_prepare(reported))
    if edit_report:
        edit_report(report)
    verification_raw = canonical(report)
    manifest = {
        "schema_version": "season_run_v1",
        "release_id": release_id,
        **identity,
        "identity": identity,
        "identities": v.lineage_identities(identity, refs),
        "state": "prepared",
        "verification_uri": f"/prepared/{release_id}/verification.json",
        "verification_logical_uri": f"season-run:{release_id}/verification.json",
        "verification_sha256": sha(verification_raw),
        "run_manifest_logical_uri": f"season-run:{release_id}/run-manifest.json",
        "output_refs": refs,
    }
    return {
        "manifest_raw": canonical(manifest),
        "verification_raw": verification_raw,
        "projection_raw": projection_raw,
        "revision_raw": REVISION_RAW,
    }


def candidate(
    label: str = "r1",
    *,
    edit_payload: Callable[[dict], None] | None = None,
    projection_set: str = STAGING_PROJECTION_SET,
    **kwargs,
) -> dict[str, bytes]:
    """A sealed candidate of ``label``; ``edit_payload`` changes it before sealing."""
    payload = staged_payload(label, projection_set)
    if edit_payload:
        edit_payload(payload)
    return seal(label, payload, **kwargs)


def manifest_uri(sealed: dict[str, bytes]) -> str:
    """The logical run-manifest URI staging must record for ``sealed``."""
    return json.loads(sealed["manifest_raw"])["run_manifest_logical_uri"]
