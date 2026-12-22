#!/usr/bin/env python3
"""Game-level historical coverage inventory CLI (Step 1.4, outcome-blind, read-only).

Modes
-----
``--offline-config PATH`` (default): reads only the local sources named in a validated JSON
config (schedule parquet versions, a local archive store, lake parquet files, the CSV
serving-row export, committed prune exports). No network, no database.

``--confirm-read-only-live``: additionally reads the archive bucket with
``CFB_R2_ARCHIVE_READ_*`` and both Neon branches over server-enforced read-only
connections (``PREVIEW_DATABASE_URL``, ``DATABASE_URL``). Refused unless
``CKS_CREDENTIAL_SCOPE`` is ``inventory-read`` (see ``scripts/ops/run_scoped.py``).

``--out-dir DIR``: writes ``game-coverage-inventory.json`` and ``game-coverage-report.md``
atomically, only after the document passed reconciliation and the outcome-blind scanner.
Without it the run prints counts only. Outputs hold identities, statuses, digests and
counts: never scores, results, secrets or local paths.

Config keys (unknown keys are rejected; relative paths resolve against the config file's
directory and may not contain ``..``): ``schedule_versions`` [{version, path, sha256}],
``archive_store_dir`` + ``bundle_ids``, ``lake_games`` [{season, path, sha256}],
``lake_markets`` [{dataset, season, path, sha256}], ``serving_export`` {dir, manifest},
``prune_json`` [paths relative to ``repo_root``], ``repo_root``, ``e2_held_keys``
{object key: [[season, game_id], ...]} (live only; HEAD requests, never a download).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import tempfile
from collections.abc import Iterator, Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from cks_picks_cfb.ops.credential_scope import SCOPE_ENV_VAR, enforce_credential_scope

# ruff: noqa: E402 -- the scope check must run before any import reaching load_dotenv
enforce_credential_scope()

from cks_picks_cfb.season.archive import coverage as cov
from cks_picks_cfb.season.archive import coverage_sources as src
from cks_picks_cfb.season.archive.errors import ArchiveValidationError
from cks_picks_cfb.season.archive.fs_safety import validate_relative_posix_path
from cks_picks_cfb.season.archive.inventory import (
    DEFAULT_COMMITTED_PRUNE_JSON_EXPORTS,
    assert_sanitized_inventory_json,
    open_readonly_postgres_connection,
)
from cks_picks_cfb.season.archive.r2_store import (
    CANONICAL_ARCHIVE_PREFIX,
    R2ArchiveConfig,
    R2ArchiveStoreReader,
    create_hermetic_r2_client,
)
from cks_picks_cfb.season.archive.store import LocalArchiveStore, ReadOnlyArchiveStore

INVENTORY_NAME = "game-coverage-inventory.json"
REPORT_NAME = "game-coverage-report.md"
LIVE_SCOPE = "inventory-read"
NEON_URL_ENV = {"preview": "PREVIEW_DATABASE_URL", "production": "DATABASE_URL"}
_ENTRY_KEYS = {
    "schedule_versions": {"version", "path", "sha256"},
    "lake_games": {"season", "path", "sha256"},
    "lake_markets": {"dataset", "season", "path", "sha256"},
    "serving_export": {"dir", "manifest"},
}
_TOP_KEYS = {
    "schedule_versions", "archive_store_dir", "bundle_ids", "lake_games", "lake_markets",
    "serving_export", "prune_json", "repo_root", "e2_held_keys",
}  # fmt: skip


class ConfigError(ArchiveValidationError):
    """The config is invalid; the message is a reason code only."""


REASON_ERRORS = (
    ConfigError,
    src.CoverageSourceError,
    cov.CoverageReconciliationError,
    cov.OutcomeBlindError,
    cov.ForbiddenReadError,
)  # exceptions whose messages are reason codes and safe to print


# ----------------------------------------------------------------------- live factories
# Module-level so tests can monkeypatch them; these are the only network entry points.


def make_archive_reader() -> R2ArchiveStoreReader:
    cfg = R2ArchiveConfig.reader_from_env(
        mode="canonical", prefix=CANONICAL_ARCHIVE_PREFIX
    )
    return R2ArchiveStoreReader(cfg, client=create_hermetic_r2_client(cfg))


@contextlib.contextmanager
def open_neon_connection(environment: str) -> Iterator[Any | None]:
    """Server-enforced read-only connection, or ``None`` when the URL variable is unset."""
    url = os.environ.get(NEON_URL_ENV[environment], "").strip()
    if not url:
        yield None
        return
    with open_readonly_postgres_connection(url) as conn:
        yield conn


def make_held_key_client() -> tuple[Any, str] | None:
    """HEAD-capable client and bucket for E2-held keys; none is authorized in Phase 1."""
    return None


def live_forbidden_secrets() -> list[str]:
    names = [*NEON_URL_ENV.values()] + [
        f"CFB_R2_ARCHIVE_READ_{part}"
        for part in ("ACCOUNT_ID", "ACCESS_KEY", "SECRET_KEY")
    ]
    return [v for v in (os.environ.get(n, "").strip() for n in names) if v]


# --------------------------------------------------------------------------------- config


def _require(ok: bool, code: str) -> None:
    if not ok:
        raise ConfigError(f"config_invalid:{code}")


def _resolve(base: Path, value: Any) -> Path:
    _require(isinstance(value, str) and value and "\x00" not in value, "path")
    path = Path(value)
    if not path.is_absolute():
        validate_relative_posix_path(value)
        path = base / path
    return path


def load_config(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(src.read_local_file(path))
    except (src.CoverageSourceError, ValueError):
        raise ConfigError("config_invalid:unreadable") from None
    _require(isinstance(raw, dict) and set(raw) <= _TOP_KEYS, "unknown_top_level_key")
    for key, allowed in _ENTRY_KEYS.items():
        items = raw.get(key, [])
        for item in items if isinstance(items, list) else [items]:
            _require(isinstance(item, dict) and set(item) == allowed, f"{key}_entry")
    for key in ("bundle_ids", "prune_json"):
        _require(
            all(isinstance(v, str) for v in raw.get(key, [])), f"{key}_not_strings"
        )
    held = raw.get("e2_held_keys", {})
    _require(isinstance(held, dict), "e2_held_keys")
    return raw


class _LocalLake:
    """``read_bytes`` over local files, the only operation the lake adapters use."""

    def read_bytes(self, path: str) -> bytes:
        return src.read_local_file(Path(path))


def _lake_refs(base: Path, items: list[dict[str, Any]], key: Any) -> dict[Any, Any]:
    return {
        key(i): SimpleNamespace(
            uri=str(_resolve(base, i["path"])), content_sha=i["sha256"]
        )
        for i in items
    }


# --------------------------------------------------------------------------- orchestration


def gather(
    config: Mapping[str, Any],
    base: Path,
    *,
    reader: Any = None,
    neon: Mapping[str, Any] | None = None,
    held_client: tuple[Any, str] | None = None,
) -> tuple[list[cov.ScheduleVersion], list[src.SourceResult], set[int]]:
    """Read every configured source once: schedule versions first, then evidence."""
    lake = _LocalLake()
    versions: list[cov.ScheduleVersion] = []
    games_refs = _lake_refs(
        base, config.get("lake_games", []), lambda i: int(i["season"])
    )
    versions += src.lake_schedule_versions(lake, games_refs)
    for item in config.get("schedule_versions", []):
        frame = src.read_identity_frame(
            src.read_local_file(_resolve(base, item["path"])),
            expected_sha256=item["sha256"],
            dataset="schedule",
            columns=(
                "season",
                "week",
                "game_id",
                "home_team",
                "away_team",
                "kickoff_utc",
            ),
            optional=("population", "neutral_site", "home_id", "away_id"),
        )
        if "population" not in frame:
            frame["population"] = "fbs_fbs"
        versions.append(cov.schedule_version_from_frame(str(item["version"]), frame))

    bundles = None
    store = reader
    if config.get("archive_store_dir") and reader is None:
        store = ReadOnlyArchiveStore(
            LocalArchiveStore(
                _resolve(base, config["archive_store_dir"]), create_if_missing=False
            )
        )
    if store is not None:
        listing_complete = reader is not None
        ids = (
            src.list_bundle_ids(reader)
            if reader is not None
            else tuple(config.get("bundle_ids", []))
        )
        bundles = src.load_bundles(store, ids)
        versions += src.bundle_schedule_versions(bundles)
    _require(bool(versions), "no_schedule_source")

    universe = cov.build_game_universe(versions)
    seasons = {s for s, _ in universe.games}
    results: list[src.SourceResult] = []
    if bundles is not None:
        results.append(
            src.archive_adapter(bundles, universe, listing_complete=listing_complete)
        )
    if games_refs:
        results.append(src.lake_games_adapter(lake, games_refs, universe))
    market_refs = _lake_refs(
        base, config.get("lake_markets", []), lambda i: (i["dataset"], int(i["season"]))
    )
    if market_refs:
        results.append(src.lake_markets_adapter(lake, market_refs, universe))
    export = config.get("serving_export")
    if export:
        results.append(
            src.csv_export_adapter(
                _resolve(base, export["dir"]),
                src.read_local_file(_resolve(base, export["manifest"])),
                universe,
            )
        )
    for env, conn in (neon or {}).items():
        if conn is None:
            for prefix, cats in (
                ("neon_release", (cov.Category.FORECAST, cov.Category.MARKET, cov.Category.RESULT_AND_GRADING)),
                ("neon_legacy", (cov.Category.FORECAST, cov.Category.MARKET, cov.Category.RESULT_AND_GRADING)),
                ("neon_prospective", (cov.Category.REPRODUCIBILITY,)),
            ):  # fmt: skip
                results.append(
                    src.unverifiable_source(
                        f"{prefix}_{env}", cats, seasons, cov.StorageDurability.NEON_ONLY,
                        "neon_url_missing",
                    )
                )  # fmt: skip
            continue
        for adapter in (
            src.neon_release_adapter,
            src.neon_legacy_adapter,
            src.neon_prospective_adapter,
        ):
            results.append(adapter(conn, env, universe))
    held = {
        key: [(int(s), int(g)) for s, g in games]
        for key, games in config.get("e2_held_keys", {}).items()
    }
    if held and neon is not None:
        results.append(
            src.e2_held_keys_adapter(*held_client, held)
            if held_client
            else src.unverifiable_source(
                "e2_held_keys",
                (cov.Category.FORECAST,),
                seasons,
                cov.StorageDurability.LOCKED_ARCHIVE,
                "e2_held_head_unavailable",
            )  # fmt: skip
        )
    results += [src.unmounted_data_root(seasons), src.actions_artifacts(seasons)]
    repo_root = _resolve(base, config["repo_root"]) if "repo_root" in config else base
    digests = src.prune_json_digests(
        repo_root, config.get("prune_json", list(DEFAULT_COMMITTED_PRUNE_JSON_EXPORTS))
    )
    results.append(src.SourceResult([], (), digests))
    return versions, results, seasons


def build_document(
    versions: list[cov.ScheduleVersion],
    results: list[src.SourceResult],
    seasons: set[int],
    forbidden_secrets: list[str],
) -> dict[str, Any]:
    digests: dict[str, str] = {}
    for r in results:
        digests.update(r.digests)
    return cov.build_inventory(
        versions,
        [e for r in results for e in r.entries],
        [i for r in results for i in r.inspections],
        src.build_applicable_sources(seasons, results),
        source_digests=digests,
        forbidden_secrets=forbidden_secrets,
    )


def _atomic_write(directory: Path, name: str, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=f".{name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, directory / name)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def summarize(document: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "universe_totals": document["universe_totals"],
        "conflicts": len(document["conflicts"]),
        "incomplete_inspections": sum(
            not i["complete"] for i in document["inspections"]
        ),
        "orphan_evidence": document["orphan_evidence"]["count"],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--offline-config", type=Path, help="JSON config of local sources."
    )
    parser.add_argument(
        "--confirm-read-only-live",
        action="store_true",
        help=f"Also read R2 and Neon read-only; requires {SCOPE_ENV_VAR}={LIVE_SCOPE}.",
    )
    parser.add_argument(
        "--out-dir", type=Path, help="Write inventory JSON and report here."
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    live = args.confirm_read_only_live
    if live and os.environ.get(SCOPE_ENV_VAR) != LIVE_SCOPE:
        print(
            f"refused: live mode requires {SCOPE_ENV_VAR}={LIVE_SCOPE}", file=sys.stderr
        )
        return 2
    if args.offline_config is None and not live:
        print(
            "refused: provide --offline-config or --confirm-read-only-live",
            file=sys.stderr,
        )
        return 2
    try:
        config = load_config(args.offline_config) if args.offline_config else {}
        base = (
            args.offline_config.resolve().parent if args.offline_config else Path.cwd()
        )
        with contextlib.ExitStack() as stack:
            reader = stack.enter_context(make_archive_reader()) if live else None
            neon = (
                {
                    env: stack.enter_context(open_neon_connection(env))
                    for env in NEON_URL_ENV
                }
                if live
                else None
            )
            versions, results, seasons = gather(
                config, base, reader=reader, neon=neon,
                held_client=make_held_key_client() if live else None,
            )  # fmt: skip
            secrets = live_forbidden_secrets() if live else []
            document = build_document(versions, results, seasons, secrets)
        text = cov.canonical_json(document)
        report = cov.render_report_markdown(document)
        assert_sanitized_inventory_json(report, forbidden_secrets=secrets)
        if args.out_dir is not None:
            args.out_dir.mkdir(parents=True, exist_ok=True)
            _atomic_write(args.out_dir, INVENTORY_NAME, text)
            _atomic_write(args.out_dir, REPORT_NAME, report)
    except REASON_ERRORS as err:
        print(f"error: {type(err).__name__}: {err}", file=sys.stderr)
        return 1
    except Exception as err:  # noqa: BLE001 - other messages may carry paths or identifiers
        print(f"error: {type(err).__name__}", file=sys.stderr)
        return 1
    print(json.dumps(summarize(document), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
