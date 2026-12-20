#!/usr/bin/env python3
"""Prepare a separate 2026 CFP forecast projection from immutable R2 evidence.

Capture and prepare are separate so a failed model calculation can be retried
without paying for another odds board. The JSON output is reviewed and deployed
through the normal website release process.
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import cfbd
from dotenv import load_dotenv

from cks_picks_cfb.data.storage import get_storage
from cks_picks_cfb.data.the_odds_api import MARKET_QUOTES_ENTITY, TheOddsAPIAdapter
from cks_picks_cfb.season.cfp import (
    bracket_schedule,
    build_bracket_topology,
    enrich_rest_days,
    forecast_games,
    match_quotes,
    project_games,
    validate_projection,
)
from cks_picks_cfb.season.inputs import load_inputs, read_ref
from cks_picks_cfb.season.manifest import (
    canonical,
    sha,
    utc,
    validate_model,
    validate_revision,
)

ROOT = Path(__file__).resolve().parents[2]
CONF = ROOT / "conf/season/2026"
PREFIX = "lake/cfp/season=2026"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def immutable(storage, kind: str, payload: dict) -> dict:
    raw = canonical(payload)
    digest = sha(raw)
    uri = f"{PREFIX}/{kind}/sha256={digest}.json"
    if storage.exists(uri):
        if storage.read_bytes(uri) != raw:
            raise ValueError(f"CFP immutable object collision: {uri}")
    else:
        storage.write_bytes(raw, uri)
    if storage.read_bytes(uri) != raw:
        raise ValueError(f"CFP readback failed: {uri}")
    return {"uri": uri, "sha256": digest}


def normalize_cfbd_games(provider_rows) -> list[dict]:
    # SDK to_dict() uses camelCase wire aliases; the bracket matcher consumes
    # the canonical snake_case Python attributes.
    return json.loads(
        json.dumps([game.dict(by_alias=False) for game in provider_rows], default=str)
    )


def capture(
    storage,
    bracket_path: Path,
    *,
    no_odds: bool,
    cfbd_retrospective_lines: bool = False,
) -> dict:
    bracket = json.loads(bracket_path.read_bytes())
    with cfbd.ApiClient(
        cfbd.Configuration(access_token=os.environ["CFBD_API_KEY"])
    ) as client:
        provider_rows = cfbd.GamesApi(client).get_games(
            year=2026, season_type="postseason", _request_timeout=60
        )
        rows = normalize_cfbd_games(provider_rows)
        schedule = bracket_schedule(bracket, rows)
        schedule_ids = {game["gameId"] for game in schedule}
        schedule_at = now()
        odds_rows = []
        if cfbd_retrospective_lines:
            betting_rows = cfbd.BettingApi(client).get_lines(
                year=2026, season_type="postseason", _request_timeout=60
            )
            by_id = {game["gameId"]: game for game in schedule}
            for betting_row in betting_rows:
                if betting_row.id not in schedule_ids:
                    continue
                game = by_id[betting_row.id]
                if utc(game["startDate"]) > utc(schedule_at):
                    continue
                for line in betting_row.lines or []:
                    if line.spread is None and line.over_under is None:
                        continue
                    odds_rows.append(
                        {
                            "source_event_id": f"cfbd-retro-{betting_row.id}",
                            "home_team": game["homeTeam"],
                            "away_team": game["awayTeam"],
                            "kickoff_utc": game["startDate"],
                            "captured_at": schedule_at,
                            "provider": line.provider,
                            "spread": (
                                None if line.spread is None else float(line.spread)
                            ),
                            "total": (
                                None
                                if line.over_under is None
                                else float(line.over_under)
                            ),
                            "retrospective": True,
                        }
                    )
        elif not no_odds:
            response = TheOddsAPIAdapter().fetch_live(
                MARKET_QUOTES_ENTITY, {"regions": "us"}
            )
            odds_rows = list(response.records)
    payload = {
        "season": 2026,
        "capturedAt": now(),
        "scheduleCapturedAt": schedule_at,
        "bracket": bracket,
        "cfbdGames": [row for row in rows if row["id"] in schedule_ids],
        "oddsBoard": odds_rows,
    }
    if cfbd_retrospective_lines:
        payload["retrospectiveLines"] = True
    return immutable(storage, "captures", payload)


def prepare(
    storage,
    capture_ref: dict,
    output: Path,
    previous: Path | None,
    *,
    retrospective: bool = False,
) -> dict:
    capture_payload = json.loads(read_ref(storage, capture_ref))
    schedule = bracket_schedule(
        capture_payload["bracket"], capture_payload["cfbdGames"]
    )
    as_of = now()
    if not (
        utc(capture_payload["scheduleCapturedAt"])
        <= utc(capture_payload["capturedAt"])
        <= utc(as_of)
    ):
        raise ValueError("CFP capture time is inconsistent with preparation")
    if any(
        utc(row["captured_at"]) > utc(capture_payload["capturedAt"])
        for row in capture_payload["oddsBoard"]
    ):
        raise ValueError("CFP odds quote postdates the captured board")
    if previous is None and output.exists():
        previous = output
    old = json.loads(previous.read_bytes()) if previous else None
    # The first web deployment may carry an empty placeholder projection.
    if old is not None and not old["games"]:
        old = None
    if old:
        validate_projection(old)
        old_digest = sha(canonical(old))
        ref = {
            "uri": f"{PREFIX}/projections/sha256={old_digest}.json",
            "sha256": old_digest,
        }
        read_ref(storage, ref)
    model_raw = (CONF / "model_manifest_v1.json").read_bytes()
    revision_raw = (CONF / "revision_manifest_w16_epa_v2.json").read_bytes()
    model, revision = json.loads(model_raw), json.loads(revision_raw)
    validate_model(model)
    validate_revision(revision)
    old_forecasts = {
        g["gameId"] for g in (old or {}).get("games", []) if g["forecastAt"]
    }
    targets = [g for g in schedule if g["gameId"] not in old_forecasts]
    inputs = load_inputs(storage, model, revision, 15)
    schedule = enrich_rest_days(schedule, inputs.schedule)
    bracket_topology = build_bracket_topology(capture_payload["bracket"], schedule)
    forecasts = forecast_games(
        inputs,
        revision,
        targets,
        as_of=as_of,
        model_sha=sha(model_raw),
        revision_sha=sha(revision_raw),
        retrospective=retrospective,
    )
    allow_retro = retrospective or bool(capture_payload.get("retrospectiveLines"))
    projection = project_games(
        schedule,
        forecasts,
        match_quotes(
            schedule,
            capture_payload["oddsBoard"],
            allow_retrospective=allow_retro,
        ),
        as_of=as_of,
        previous=old,
        allow_retrospective=allow_retro,
        bracket_topology=bracket_topology,
    )
    projection["provenance"] = {
        "capture": capture_ref,
        "modelSha256": sha(model_raw),
        "revisionSha256": sha(revision_raw),
        "previousProjectionSha256": sha(canonical(old)) if old else None,
        "marketPolicy": "consensus_then_median_v1",
    }
    # A lengthy preparation must not turn a scheduled forecast into a post-kickoff freeze.
    if not retrospective and any(
        g["gameId"] in forecasts and utc(g["startDate"]) <= utc(now())
        for g in projection["games"]
    ):
        raise ValueError(
            "CFP game started during preparation; rerun without forecasting it"
        )
    ref = immutable(storage, "projections", projection)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(output.suffix + ".tmp")
    temporary.write_bytes(canonical(projection) + b"\n")
    temporary.replace(output)
    return ref


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path)
    subs = parser.add_subparsers(dest="command", required=True)
    for name in ("capture", "refresh"):
        cmd = subs.add_parser(name)
        cmd.add_argument("--bracket", type=Path, default=CONF / "cfp_bracket.json")
        cmd.add_argument(
            "--no-odds",
            action="store_true",
            help="Skip the paid live odds board request",
        )
        cmd.add_argument(
            "--retrospective-cfbd-lines",
            action="store_true",
            help="Backfill completed games from CFBD lines and pre-kickoff Week 15 state",
        )
        if name == "refresh":
            cmd.add_argument("--output", type=Path, required=True)
            cmd.add_argument("--previous", type=Path)
    cmd = subs.add_parser("prepare")
    cmd.add_argument("--capture-uri", required=True)
    cmd.add_argument("--capture-sha256", required=True)
    cmd.add_argument("--output", type=Path, required=True)
    cmd.add_argument("--previous", type=Path)
    cmd.add_argument(
        "--retrospective",
        action="store_true",
        help="Allow retrospective forecasts from pre-kickoff Week 15 state",
    )
    cmd = subs.add_parser("validate")
    cmd.add_argument("--projection", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "validate":
        validate_projection(json.loads(args.projection.read_bytes()))
        print("CFP projection valid")
        return
    load_dotenv(args.env_file)
    if os.getenv("CFB_STORAGE_BACKEND") != "r2":
        raise ValueError("CFP publication requires the immutable R2 storage backend")
    storage = get_storage()
    if args.command in {"capture", "refresh"}:
        ref = capture(
            storage,
            args.bracket,
            no_odds=args.no_odds,
            cfbd_retrospective_lines=args.retrospective_cfbd_lines,
        )
        print(json.dumps({"capture": ref}), flush=True)
    else:
        ref = {"uri": args.capture_uri, "sha256": args.capture_sha256}
    if args.command in {"prepare", "refresh"}:
        retro = (
            args.retrospective
            if args.command == "prepare"
            else args.retrospective_cfbd_lines
        )
        print(
            json.dumps(
                {
                    "projection": prepare(
                        storage,
                        ref,
                        args.output,
                        args.previous,
                        retrospective=retro,
                    )
                }
            )
        )


if __name__ == "__main__":
    main()
