#!/usr/bin/env python3
"""Prepare or inspect one immutable fixed-model season run; release separately."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path

from cks_picks_cfb.data.storage import get_storage
from cks_picks_cfb.season.manifest import canonical, sha
from cks_picks_cfb.season.runner import prepare, status, verify_outputs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    preparation = commands.add_parser(
        "prepare", help="reconstruct completed weeks and prepare the next slate"
    )
    preparation.add_argument("--model-manifest", type=Path, required=True)
    preparation.add_argument("--revision-manifest", type=Path, required=True)
    preparation.add_argument("--through-week", type=int, required=True)
    preparation.add_argument("--next-week", type=int)
    preparation.add_argument(
        "--reconstruct-next-week",
        action="store_true",
        help="reconstruct the full next slate at its pinned pre-week cutoff",
    )
    preparation.add_argument("--as-of", required=True)
    preparation.add_argument("--output", type=Path, required=True)
    preparation.add_argument(
        "--environment", choices=("preview", "production"), required=True
    )
    inspection = commands.add_parser(
        "status", help="inspect and recheck retained output checksums"
    )
    inspection.add_argument("--output", type=Path, required=True)
    for verb in ("release", "rollback"):
        command = commands.add_parser(verb)
        command.add_argument(
            "--environment", choices=("preview", "production"), required=True
        )
        command.add_argument("--expected-previous-release-id")
        command.add_argument("--initial", action="store_true")
        if verb == "release":
            command.add_argument(
                "--stage-only",
                action="store_true",
                help="stage and commit the candidate without activating it (Preview only)",
            )
            command.add_argument("--run-manifest", type=Path, required=True)
            command.add_argument(
                "--projection-payload-sha256",
                required=True,
                help="operator pin; must equal the manifest's serving_projections ref",
            )
        else:
            command.add_argument("--season", type=int, default=2026)
            command.add_argument("--release-id", required=True)
            command.add_argument("--decision-ref", required=True)
            command.add_argument("--owner-authorized", action="store_true")
    args = parser.parse_args(argv)
    if getattr(args, "stage_only", False) and args.environment == "production":
        raise ValueError("--stage-only is Preview only")
    if args.command == "status":
        print(json.dumps(status(args.output), sort_keys=True))
        return 0
    if args.command == "prepare":
        if os.getenv("CFB_STORAGE_BACKEND") != "r2":
            raise ValueError("operational preparation requires explicit R2 backend")
        if subprocess.check_output(["git", "status", "--porcelain"], text=True).strip():
            raise ValueError("operational preparation requires clean committed code")
        code_sha = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True
        ).strip()
        manifest = prepare(
            model_raw=args.model_manifest.read_bytes(),
            revision_raw=args.revision_manifest.read_bytes(),
            reader=get_storage(environment=args.environment),
            through_week=args.through_week,
            next_week=args.next_week,
            as_of=args.as_of,
            output=args.output,
            code_sha=code_sha,
            reconstruct_next_week=args.reconstruct_next_week,
            environment=args.environment,
        )
        print(json.dumps(manifest, sort_keys=True))
        return 0
    return _release(args)


def _sealed_candidate(manifest: dict, pinned_sha256: str) -> tuple[bytes, bytes]:
    """Re-read and re-hash every prepared output; return (payload, verification).

    The payload comes only from the manifest's ``serving_projections`` ref, and
    the operator's pinned checksum must name that same ref.
    """
    ref = manifest["output_refs"]["serving_projections"]
    if pinned_sha256 != ref["sha256"]:
        raise ValueError("pinned projection payload checksum differs from manifest")
    verify_outputs(manifest)
    projection = Path(ref["uri"]).read_bytes()
    verification = Path(manifest["verification_uri"]).read_bytes()
    if sha(projection) != ref["sha256"]:
        raise ValueError("projection payload checksum differs")
    if sha(verification) != manifest["verification_sha256"]:
        raise ValueError("verification checksum changed")
    return projection, verification


def database_release_id(value: str | None, environment: str) -> str | None:
    """The database release ID: prefixed IDs as given, bare run IDs prefixed.

    Staging records ``<environment>-<run id>``; the local run folder is the bare ID.
    """
    if value is None or value.startswith(f"{environment}-"):
        return value
    if value.startswith(("preview-", "production-")):
        raise ValueError(f"release ID {value} does not belong to {environment}")
    if not value.startswith("season-"):
        raise ValueError(f"unrecognized release ID: {value}")
    return f"{environment}-{value}"


def _release(args: argparse.Namespace) -> int:
    import psycopg

    from cks_picks_cfb.season.release import (
        activate_release,
        rollback_release,
        stage_release,
    )

    if bool(args.initial) == bool(args.expected_previous_release_id):
        raise ValueError("choose --initial or --expected-previous-release-id")
    args.expected_previous_release_id = database_release_id(
        args.expected_previous_release_id, args.environment
    )
    if args.command == "rollback":
        args.release_id = database_release_id(args.release_id, args.environment)
    if (
        os.getenv("CFB_STORAGE_BACKEND") != "r2"
        or os.getenv("CFB_ARTIFACT_ENV") != args.environment
    ):
        raise ValueError("release requires matching explicit R2 environment")
    if subprocess.check_output(["git", "status", "--porcelain"], text=True).strip():
        raise ValueError("release requires clean committed code")
    executing_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], text=True
    ).strip()
    key = "PREVIEW_DATABASE_URL" if args.environment == "preview" else "DATABASE_URL"
    url = os.getenv(key)
    if not url:
        raise ValueError(f"{key} is required")
    if args.command == "release":
        raw = args.run_manifest.read_bytes()
        manifest = json.loads(raw)
        if manifest["code_sha"] != executing_sha or manifest["config_sha"] != sha(
            canonical({})
        ):
            raise ValueError("executing code/config differs from prepared candidate")
        projection, verification = _sealed_candidate(
            manifest, args.projection_payload_sha256
        )
    with psycopg.connect(url) as conn:
        if args.command == "rollback":
            result = rollback_release(
                conn,
                environment=args.environment,
                season=args.season,
                release_id=args.release_id,
                expected_previous_release_id=args.expected_previous_release_id,
                owner_authorized=args.owner_authorized,
                decision_ref=args.decision_ref,
            )
        else:
            # Without activation, staging itself must check the reviewed pointer.
            expected = (
                {"expected_active_release_id": args.expected_previous_release_id}
                if args.stage_only
                else {}
            )
            release_id = stage_release(
                conn,
                manifest_raw=raw,
                # Bytes are read locally; the database records the logical URI.
                run_manifest_uri=manifest["run_manifest_logical_uri"],
                verification_raw=verification,
                projection_raw=projection,
                # Re-hashed with every output by _sealed_candidate; staging
                # checks it against the run identity.
                revision_raw=Path(
                    manifest["output_refs"]["revision_manifest"]["uri"]
                ).read_bytes(),
                environment=args.environment,
                **expected,
            )
            if args.stage_only:
                result = {"release_id": release_id, "stage_only": True}
            elif args.environment == "production":
                preview_url = os.getenv("PREVIEW_DATABASE_URL")
                if not preview_url:
                    raise ValueError(
                        "Production requires separate Preview rehearsal connection"
                    )
                with psycopg.connect(
                    preview_url, options="-c default_transaction_read_only=on"
                ) as preview:
                    preview.read_only = True
                    result = activate_release(
                        conn,
                        environment=args.environment,
                        season=manifest["season"],
                        release_id=release_id,
                        expected_previous_release_id=args.expected_previous_release_id,
                        preview_conn=preview,
                    )
            else:
                result = activate_release(
                    conn,
                    environment=args.environment,
                    season=manifest["season"],
                    release_id=release_id,
                    expected_previous_release_id=args.expected_previous_release_id,
                )
        conn.commit()
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
