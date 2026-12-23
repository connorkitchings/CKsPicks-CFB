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

``--preflight``: no data GET. Prints a deterministic JSON map of check name to ``ok`` or a
reason code (scope, deny set, lake credentials and bucket variables, branch-to-bucket
mapping, Neon identity per branch, one HEAD probe of a held key) and exits nonzero on any
failure. Live mode additionally reads the lake through ``LakeReader`` (``CFB_R2_LAKE_READ_*``
only), resolves refs from ``catalog.dataset_versions`` per branch, and writes
``lake-snapshot-diff.json`` and ``execution-metadata.json`` (timestamps, Neon write counters,
GitHub Actions artifact metadata) next to the inventory. Neon connections must be the
pipeline roles (``cks_preview_pipeline``, ``cks_prod_pipeline``), verified before labeling.

``--out-dir DIR``: writes ``game-coverage-inventory.json`` and ``game-coverage-report.md``
atomically (partitioned per season behind a digest manifest above ``--partition-bytes``),
only after the document passed reconciliation and the outcome-blind scanner.
Without it the run prints counts only. Outputs hold identities, statuses, digests and
counts: never scores, results, secrets or local paths.

Config keys (unknown keys are rejected; relative paths resolve against the config file's
directory and may not contain ``..``): ``schedule_versions`` [{version, path, sha256}],
``archive_store_dir`` + ``bundle_ids``, ``lake_games`` [{season, path, sha256}] (offline universe only; live uses Silver
``fbs_involved_games``),
``lake_markets`` [{dataset, season, path, sha256}], ``serving_export`` {dir, manifest},
``prune_json`` [paths relative to ``repo_root``], ``repo_root``, ``e2_held_keys``
{object key: [[season, game_id], ...]} (live only; HEAD requests, never a download).
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NamedTuple

from cks_picks_cfb.ops.credential_scope import SCOPE_ENV_VAR, enforce_credential_scope

# ruff: noqa: E402 -- the scope check must run before any import reaching load_dotenv
enforce_credential_scope()

from cks_picks_cfb.season.archive import coverage as cov
from cks_picks_cfb.season.archive import coverage_lake as cl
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
    SERVING_EXPORTS_ARCHIVE_PREFIX,
    R2ArchiveConfig,
    R2ArchiveStoreReader,
    create_hermetic_r2_client,
)
from cks_picks_cfb.season.archive.store import LocalArchiveStore, ReadOnlyArchiveStore

INVENTORY_NAME = "game-coverage-inventory.json"
INVENTORY_MANIFEST_NAME = "game-coverage-inventory.manifest.json"
INVENTORY_CORE_NAME = "game-coverage-inventory.core.json"
SNAPSHOT_DIFF_NAME = "lake-snapshot-diff.json"
ARCHIVE_SNAPSHOT_DIFF_NAME = "archive-snapshot-diff.json"
EXECUTION_METADATA_NAME = "execution-metadata.json"
REPORT_NAME = "game-coverage-report.md"
LIVE_SCOPE = "inventory-read"
FBS_INVOLVED_DATASET = "fbs_involved_games"
MARKET_DATASETS = ("market_quotes", "betting_lines")
DEFAULT_PARTITION_BYTES = 8 * 1024 * 1024
# Season boundaries of the approved contract (2020 excluded).
LIVE_SEASONS = (*range(2015, 2020), *range(2021, 2027))
# The variable name only labels the Neon branch; the label is trusted only after
# ``assert_neon_identity`` verified the pipeline role (A1 F4). Under the launch order the
# Preview wrapper is outside and the Production pipeline wrapper inside, so ``DATABASE_URL``
# is the Production pipeline URL only in the inner wrapper.
NEON_URL_ENV = {"preview": "PREVIEW_DATABASE_URL", "production": "DATABASE_URL"}
# Branch -> lake bucket. Both variables resolve to one shared bucket in this repo today
# (session_logs/2026-10-07/03-pre-week6-audit.md: environments are separated by key prefix),
# so the authorized set is the set of values, never required to be distinct.
# ``CFB_R2_SOURCE_BUCKET`` (the raw source store) is the third authorized bucket.
LAKE_BUCKET_ENV = {
    "preview": "CFB_R2_PREVIEW_BUCKET",
    "production": "CFB_R2_BUCKET",
    "source": "CFB_R2_SOURCE_BUCKET",
}
LAKE_READ_ENV = tuple(
    f"CFB_R2_LAKE_READ_{part}" for part in ("ACCOUNT_ID", "ACCESS_KEY", "SECRET_KEY")
)
ACTIONS_WORKFLOW = "weekly-season-update.yml"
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


def lake_buckets(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Configured lake bucket names by role (``preview``/``production``/``source``)."""
    env = os.environ if env is None else env
    found = {role: env.get(var, "").strip() for role, var in LAKE_BUCKET_ENV.items()}
    return {role: name for role, name in found.items() if name}


def make_held_key_client() -> cl.LakeReader:
    """The one read-only lake reader (HEAD, List, guarded GET) used by the whole run."""
    buckets = lake_buckets()
    if not {"preview", "production"} <= set(buckets):
        raise src.CoverageSourceError("lake_bucket_missing")
    return cl.LakeReader(cl.build_lake_client(os.environ), buckets, cl.load_deny_set())


def live_forbidden_secrets() -> list[str]:
    names = [*NEON_URL_ENV.values(), *LAKE_READ_ENV] + [
        f"CFB_R2_ARCHIVE_READ_{part}"
        for part in ("ACCOUNT_ID", "ACCESS_KEY", "SECRET_KEY")
    ]
    return [v for v in (os.environ.get(n, "").strip() for n in names) if v]


def neon_write_counters(conn: Any) -> dict[str, Any]:
    """Read-only supporting evidence: database size and per-table write counters."""
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT pg_database_size(current_database())")
            size = cur.fetchone()[0]
            cur.execute(
                "SELECT schemaname, relname, n_tup_ins, n_tup_upd, n_tup_del "
                "FROM pg_stat_user_tables ORDER BY schemaname, relname"
            )
            rows = cur.fetchall()
    finally:
        conn.rollback()
    return {
        "database_size_bytes": int(size),
        "tables": {
            f"{schema}.{rel}": {"n_tup_ins": ins, "n_tup_upd": upd, "n_tup_del": dele}
            for schema, rel, ins, upd, dele in rows
        },
    }


def _counters_or_error(conn: Any) -> dict[str, Any]:
    try:
        return neon_write_counters(conn)
    except Exception:  # noqa: BLE001 - supporting evidence only; reason code
        return {"error": "neon_counters_unavailable"}


@contextlib.contextmanager
def open_verified_neon(environment: str) -> Iterator[Any | None]:
    """A branch connection whose label is proven by its role (A1 item 4, finding F4)."""
    with open_neon_connection(environment) as conn:
        if conn is not None:
            src.assert_neon_identity(conn, environment)
        yield conn


# ---------------------------------------------------------------- GitHub Actions metadata

_GH_ENDPOINT = re.compile(
    r"^repos/\{owner\}/\{repo\}/actions/"
    rf"(workflows/{re.escape(ACTIONS_WORKFLOW)}/runs|runs/\d+/artifacts)"
    r"\?per_page=100&page=\d+$"
)
_GH_PAGE = 100
_GH_MAX_PAGES = 100  # safety cap per listing; reaching it marks the listing incomplete
_ARTIFACT_FIELDS = (
    "name", "size_in_bytes", "created_at", "expires_at", "expired", "digest",
)  # fmt: skip
# Populations the contract names that no source of this inventory ingests (Section 3).
CFP_FILE = "web/src/data/cfp-2026.json"
CFP_BASIS = "bundle-classified games only, not independent population"
CFP_NOT_INGESTED = (
    {"population": "cfp_2026", "reason": "cfp_population_not_ingested"},
)
# The CFP identities are ingested and their provenance pins recorded, never checked.
CFP_PINS_NOT_VERIFIED = (
    {"population": "cfp_2026", "reason": "cfp_2026_pins_not_verified"},
)


def default_gh_runner(args: Sequence[str]) -> str:
    return subprocess.run(  # noqa: S603 - fixed argv, never a shell
        ["gh", *args], capture_output=True, text=True, check=True, timeout=60
    ).stdout


def _gh_get(gh_runner: Callable[[Sequence[str]], str], endpoint: str) -> dict[str, Any]:
    """GET one metadata endpoint; anything but the two listing endpoints is refused."""
    if not _GH_ENDPOINT.fullmatch(endpoint):
        raise src.CoverageSourceError("gh_endpoint_not_metadata")
    return json.loads(gh_runner(["api", endpoint]))


def _gh_list(
    gh_runner: Callable[[Sequence[str]], str], base: str, key: str
) -> tuple[list[dict[str, Any]], bool]:
    """Every item of a paginated listing and whether it ended on a short page."""
    items: list[dict[str, Any]] = []
    for page in range(1, _GH_MAX_PAGES + 1):
        got = _gh_get(gh_runner, f"{base}?per_page={_GH_PAGE}&page={page}").get(key, [])
        items += got
        if len(got) < _GH_PAGE:
            return items, True
    return items, False


def fetch_actions_metadata(
    gh_runner: Callable[[Sequence[str]], str] = default_gh_runner,
) -> dict[str, Any]:
    """Artifact metadata (never content) of every ``weekly-season-update.yml`` run.

    All runs are listed, then each run's artifacts. Only name, size, created, expires,
    expired and the sha256 digest are kept; the per-game status stays ``NOT_VERIFIED``
    because no artifact is downloaded. ``complete`` is true only if every listing ended.
    """
    try:
        runs, complete = _gh_list(
            gh_runner,
            f"repos/{{owner}}/{{repo}}/actions/workflows/{ACTIONS_WORKFLOW}/runs",
            "workflow_runs",
        )
        artifacts: list[dict[str, Any]] = []
        without = 0
        for run_id in sorted({int(r["id"]) for r in runs}):
            items, done = _gh_list(
                gh_runner,
                f"repos/{{owner}}/{{repo}}/actions/runs/{run_id}/artifacts",
                "artifacts",
            )
            complete = complete and done
            without += not items
            artifacts += [{k: a.get(k) for k in _ARTIFACT_FIELDS} for a in items]
    except src.CoverageSourceError as err:
        return {"workflow": ACTIONS_WORKFLOW, "artifacts": [], "error": str(err)}
    except Exception:  # noqa: BLE001 - gh/JSON failures reduce to a reason code
        return {
            "workflow": ACTIONS_WORKFLOW,
            "artifacts": [],
            "error": "gh_unavailable",
        }
    artifacts.sort(key=lambda a: (str(a["created_at"]), str(a["name"])))
    return {
        "workflow": ACTIONS_WORKFLOW,
        "artifacts": artifacts,
        "complete": complete,
        "runs_scanned": len(runs),
        "runs_without_artifacts": without,
    }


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


class Gathered(NamedTuple):
    versions: list[cov.ScheduleVersion]
    results: list[src.SourceResult]
    seasons: set[int]
    incomplete: dict[int, str]  # season -> reason: universe not verifiable (A1 item 10)
    # Registered pre-kickoff policy; None keeps the default so every market row stays
    # ``provenance_unverified`` (no complete capture index on every connected branch).
    line_policy: cov.LineSnapshotPolicy | None = None
    # Games without a confirmed population (reported as ``unresolved``), per season.
    population_unconfirmed: Mapping[int, int] = {}
    # Identity-only CFP schedule (overlay), its recorded provenance pins and the bundle
    # classification diagnostics (labelled CFP_BASIS in every output).
    cfp: cov.ScheduleVersion | None = None
    cfp_pins: Mapping[str, str] = {}
    bundle_diagnostics: Mapping[str, Any] = {}


def _merge_resolutions(
    resolutions: Mapping[str, src.LakeRefResolution],
    seasons: Sequence[int],
    datasets: Sequence[str] = src.CATALOG_DATASETS,
) -> src.LakeRefResolution:
    """One ref per slot: Production's wins, then Preview's. Absent only if absent everywhere."""
    branches = [resolutions[e] for e in ("production", "preview") if e in resolutions]
    refs: dict[tuple[str, int], src.LakeRef] = {}
    unresolved: dict[tuple[str, int], str] = {}
    absent: set[tuple[str, int]] = set()
    for dataset in datasets:
        for season in seasons:
            slot = (dataset, season)
            found = next((b.refs[slot] for b in branches if slot in b.refs), None)
            if found is not None:
                refs[slot] = found
            elif branches and all(slot in b.absent for b in branches):
                absent.add(slot)
            else:
                unresolved[slot] = next(
                    (b.unresolved[slot] for b in branches if slot in b.unresolved),
                    "neon_url_missing",
                )
    return src.LakeRefResolution(refs, unresolved, frozenset(absent))


def _capture_index(
    neon: Mapping[str, Any],
    resolutions: Mapping[str, src.LakeRefResolution],
    lake_reader: Any,
) -> src.CaptureIndex | None:
    """Registered captures of the market rows, or ``None`` when not fully verifiable.

    Per connected branch: the capture ids its ``market_quotes`` refs reference are looked
    up in that branch's ``catalog.source_captures``. Any incomplete lookup (or no connected
    branch) returns ``None`` so the default policy keeps every row ``provenance_unverified``.
    Production's capture wins over Preview's for the same id.
    """
    captures: dict[str, src.Capture] = {}
    connected = [e for e in ("preview", "production") if neon.get(e) is not None]
    if not connected:
        return None
    for env in connected:  # Production last so it wins
        ids = src.market_capture_ids(lake_reader, resolutions[env].refs)
        index = src.catalog_source_captures(neon[env], env, ids)
        if not index.complete:
            return None
        captures.update(index.captures)
    return src.CaptureIndex(captures, True)


def gather(
    config: Mapping[str, Any],
    base: Path,
    *,
    reader: Any = None,
    neon: Mapping[str, Any] | None = None,
    lake_reader: Any = None,
    buckets: Mapping[str, str] | None = None,
) -> Gathered:
    """Read every configured source once: schedule versions first, then evidence.

    Offline (no ``lake_reader``) the lake datasets are the local files of the config. Live,
    lake refs are resolved per Neon branch from ``catalog.dataset_versions`` and read only
    through ``lake_reader``.
    """
    buckets = buckets or {}
    versions: list[cov.ScheduleVersion] = []
    incomplete: dict[int, str] = {}
    games_unresolved: dict[int, str] = {}
    games_absent: set[int] = set()
    capture_index: src.CaptureIndex | None = None
    market_unresolved: dict[tuple[str, int], str] = {}
    market_absent: set[tuple[str, int]] = set()
    if lake_reader is None:
        lake: Any = _LocalLake()
        games_refs = _lake_refs(
            base, config.get("lake_games", []), lambda i: int(i["season"])
        )
        market_refs = _lake_refs(
            base,
            config.get("lake_markets", []),
            lambda i: (i["dataset"], int(i["season"])),
        )
        versions += src.lake_schedule_versions(lake, games_refs)
    else:
        lake = lake_reader
        resolutions = {
            env: src.resolve_lake_refs(
                conn, env, lake_reader, buckets.get(env), LIVE_SEASONS
            )
            for env, conn in (neon or {}).items()
            if conn is not None
        }
        merged = _merge_resolutions(resolutions, LIVE_SEASONS)
        capture_index = _capture_index(neon or {}, resolutions, lake_reader)
        games_refs = {s: r for (d, s), r in merged.refs.items() if d == "games"}
        fbs_refs = {
            s: r for (d, s), r in merged.refs.items() if d == FBS_INVOLVED_DATASET
        }
        market_refs = {k: r for k, r in merged.refs.items() if k[0] in MARKET_DATASETS}
        games_unresolved = {
            s: r for (d, s), r in merged.unresolved.items() if d == "games"
        }
        games_absent = {s for d, s in merged.absent if d == "games"}
        market_unresolved = {
            k: r for k, r in merged.unresolved.items() if k[0] in MARKET_DATASETS
        }
        market_absent = {k for k in merged.absent if k[0] in MARKET_DATASETS}
        # The universe is every FBS-involved game; ``games`` (FBS-vs-FBS only) is used
        # solely for results. No fallback: a missing ref makes the season incomplete.
        fbs_missing = {
            s: r for (d, s), r in merged.unresolved.items() if d == FBS_INVOLVED_DATASET
        } | {
            s: "fbs_involved_games_absent"
            for d, s in merged.absent
            if d == FBS_INVOLVED_DATASET
        }
        load = src.lake_fbs_involved_universe(lake, fbs_refs, fbs_missing)
        versions += load.versions
        incomplete = load.incomplete_reasons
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
            # Never defaulted to fbs_fbs: the confirmed map, else ``unresolved``.
            known = src.population_map(versions)
            frame["population"] = [
                known.get((int(s), int(g)), "unresolved")
                for s, g in zip(frame["season"], frame["game_id"], strict=True)
            ]
        versions.append(cov.schedule_version_from_frame(str(item["version"]), frame))

    bundles = None
    bundle_diagnostics: dict[str, Any] = {}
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
        bundle_versions, bundle_diagnostics = (
            src.bundle_schedule_versions_with_diagnostics(
                bundles, src.population_map(versions)
            )
        )
        versions += bundle_versions
        bundle_diagnostics["classified_populations_2026"] = {
            p: n for p, n in sorted(_population_counts(bundle_versions, 2026).items())
        }
        bundle_diagnostics["basis"] = CFP_BASIS
    _require(bool(versions), "no_schedule_source")

    universe = cov.build_game_universe(versions)
    seasons = {s for s, _ in universe.games}
    unconfirmed: dict[int, int] = defaultdict(int)
    for game in universe.games.values():
        if game.population == "unresolved":
            unconfirmed[game.season] += 1
    results: list[src.SourceResult] = []
    if bundles is not None:
        results.append(
            src.archive_adapter(
                bundles,
                universe,
                listing_complete=listing_complete,
                lake=lake_reader,
                lake_bucket=buckets.get("production"),
            )
        )
    if games_refs or games_unresolved or games_absent:
        results.append(
            src.lake_games_adapter(
                lake,
                games_refs,
                universe,
                unresolved=games_unresolved,
                absent=games_absent,
            )
        )
    if market_refs or market_unresolved or market_absent:
        results.append(
            src.lake_markets_adapter(
                lake,
                market_refs,
                universe,
                unresolved=market_unresolved,
                absent=market_absent,
                **(
                    {
                        "captures": capture_index.captures,
                        "policy": cov.REGISTERED_CAPTURE_POLICY,
                    }
                    if capture_index is not None
                    else {}
                ),
            )
        )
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
        lake_kw = {"lake": lake_reader, "lake_bucket": buckets.get(env)}
        results.append(
            src.neon_release_adapter(conn, env, universe, bundles=bundles, **lake_kw)
        )
        results.append(src.neon_legacy_adapter(conn, env, universe))
        results.append(src.neon_prospective_adapter(conn, env, universe, **lake_kw))
    held = {
        key: [(int(s), int(g)) for s, g in games]
        for key, games in config.get("e2_held_keys", {}).items()
    }
    if held and neon is not None:
        results.append(
            src.e2_held_keys_adapter(lake_reader.head, buckets["production"], held)
            if lake_reader is not None and "production" in buckets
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
    cfp, cfp_pins = None, {}
    cfp_path = repo_root / CFP_FILE
    if cfp_path.is_file():
        payload = src.read_local_file(cfp_path)
        cfp_sha = hashlib.sha256(payload).hexdigest()
        cfp = src.cfp_schedule_version(payload, cfp_sha)
        cfp_pins = src.cfp_provenance(payload, cfp_sha)
        digests = {**digests, f"cfp_json:{CFP_FILE}": cfp_sha}
    results.append(src.SourceResult([], (), digests))
    return Gathered(
        versions,
        results,
        seasons,
        incomplete,
        cov.REGISTERED_CAPTURE_POLICY if capture_index is not None else None,
        dict(sorted(unconfirmed.items())),
        cfp,
        cfp_pins,
        bundle_diagnostics,
    )


def _population_counts(versions: Sequence[cov.ScheduleVersion], season: int) -> dict:
    counts: dict[str, int] = defaultdict(int)
    for game in cov.build_game_universe(versions).games.values():
        if game.season == season:
            counts[game.population] += 1
    return dict(counts)


def merged_universe(
    gathered: Gathered,
) -> tuple[cov.GameUniverse, tuple[tuple[int, int], ...]]:
    """Existing sources first; the CFP identities are only added, never overwrite."""
    base = cov.build_game_universe(gathered.versions)
    if gathered.cfp is None:
        return base, ()
    return cov.merge_overlay_universe(base, cov.build_game_universe([gathered.cfp]))


def build_document(gathered: Gathered, forbidden_secrets: list[str]) -> dict[str, Any]:
    digests: dict[str, str] = {}
    for r in gathered.results:
        digests.update(r.digests)
    entries = [e for r in gathered.results for e in r.entries]
    inspections = [i for r in gathered.results for i in r.inspections]
    applicable = src.build_applicable_sources(gathered.seasons, gathered.results)
    # 2026 stays universe_incomplete: bundle classification is not the population.
    incomplete = src.forecast_universe_incomplete(gathered.incomplete)
    common: dict[str, Any] = {
        "source_digests": digests,
        "forbidden_secrets": forbidden_secrets,
        "universe_incomplete_reasons": incomplete,
        "line_policy": gathered.line_policy,
    }
    if gathered.cfp is None:
        return cov.build_inventory(
            gathered.versions, entries, inspections, applicable, **common
        )
    attached = cov.attach_evidence(merged_universe(gathered)[0], entries, inspections)
    return cov.build_inventory_document(attached, applicable, **common)


# ------------------------------------------------------------------------- partitioning


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def season_partition_name(season: int) -> str:
    return f"game-coverage-inventory.season-{season:04d}.json"


def inventory_files(document: Mapping[str, Any], threshold: int) -> dict[str, str]:
    """File name -> text: the single inventory, or per-season partitions plus a manifest."""
    text = cov.canonical_json(document)
    size = len(text.encode("utf-8"))
    if size <= threshold:
        return {INVENTORY_NAME: text}
    by_season: dict[int, list[Any]] = defaultdict(list)
    for game in document["games"]:
        by_season[int(game["identity"]["season"])].append(game)
    if [g for s in sorted(by_season) for g in by_season[s]] != list(document["games"]):
        raise ConfigError("config_invalid:partition_game_order")
    core = cov.canonical_json({k: v for k, v in document.items() if k != "games"})
    parts = {INVENTORY_CORE_NAME: (None, core)} | {
        season_partition_name(s): (s, cov.canonical_json({"season": s, "games": g}))
        for s, g in sorted(by_season.items())
    }
    manifest = {
        "logical_document_bytes": size,
        "logical_document_sha256": _sha(text),
        "partition_bytes_threshold": threshold,
        "partitions": [
            {
                "name": name,
                "season": season,
                "bytes": len(body.encode("utf-8")),
                "sha256": _sha(body),
            }
            for name, (season, body) in parts.items()
        ],
        "reassembly": "core document plus each season's games, seasons ascending",
        "schema": "game_coverage_inventory_partitions_v1",
    }
    return {n: body for n, (_, body) in parts.items()} | {
        INVENTORY_MANIFEST_NAME: cov.canonical_json(manifest)
    }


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


def population_unconfirmed_counts(gathered: Gathered) -> dict[str, Any]:
    """Counts only: games reported as ``unresolved`` population, total and per season."""
    by_season = {str(s): n for s, n in sorted(gathered.population_unconfirmed.items())}
    return {"total": sum(by_season.values()), "by_season": by_season}


def unverified_populations(gathered: Gathered | None) -> list[dict[str, str]]:
    ingested = gathered is not None and gathered.cfp is not None
    return list(CFP_PINS_NOT_VERIFIED if ingested else CFP_NOT_INGESTED)


def _status_counts(games: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for game in games:
        for category, status in game["category_summary"].items():
            cell = out.setdefault(category, {})
            cell[status] = cell.get(status, 0) + 1
    return {c: dict(sorted(v.items())) for c, v in sorted(out.items())}


def coverage_by_season_type(document: Mapping[str, Any]) -> dict[str, Any]:
    """Category status counts per season type; regular and postseason never merged."""
    groups: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for game in document.get("games", ()):
        groups[game["identity"]["season_type"] or "none"].append(game)
    return {t: _status_counts(g) for t, g in sorted(groups.items())}


def week1_season_type_check(universe: cov.GameUniverse) -> dict[str, Any]:
    """2015-2025 ``fbs_fbs`` canonical-week-1 games by season type.

    Week 1 holds the regular opening games plus the postseason games folded into week 1.
    ``non_postseason_extra_game_ids`` lists week-1 games whose type is neither
    ``regular`` nor ``postseason`` (so the owner can confirm every extra is postseason).
    """
    by_season: dict[str, dict[str, int]] = {}
    unexpected: list[list[int]] = []
    for g in universe.games.values():
        if g.week != 1 or g.population != "fbs_fbs" or not 2015 <= g.season <= 2025:
            continue
        label = g.season_type or "none"
        cell = by_season.setdefault(str(g.season), {})
        cell[label] = cell.get(label, 0) + 1
        if label not in ("regular", "postseason"):
            unexpected.append([g.season, g.game_id])
    return {
        "by_season": {y: dict(sorted(c.items())) for y, c in sorted(by_season.items())},
        "non_postseason_extra_game_ids": sorted(unexpected),
    }


def cfp_and_classification_report(
    gathered: Gathered, document: Mapping[str, Any]
) -> dict[str, Any]:
    """Deterministic metadata for the CFP overlay and the bundle diagnostics."""
    universe, overlap = merged_universe(gathered)
    cfp_keys = {
        (int(r["season"]), int(r["game_id"]))
        for r in (gathered.cfp.rows if gathered.cfp else ())
    }
    cfp_games = [
        g for g in document.get("games", ())
        if (g["identity"]["season"], g["identity"]["game_id"]) in cfp_keys
    ]  # fmt: skip
    return {
        "cfp_overlap_game_ids": [list(k) for k in overlap],
        "cfp_overlap_count": len(overlap),
        "cfp_category_coverage": _status_counts(cfp_games),
        "cfp_games": len(cfp_games),
        "cfp_provenance_pins": dict(gathered.cfp_pins),
        "bundle_classification_diagnostics": dict(gathered.bundle_diagnostics),
        "season_type_counts": document.get("season_type_counts", {}),
        "coverage_by_season_type": coverage_by_season_type(document),
        "week1_fbs_fbs_season_type_check": week1_season_type_check(universe),
    }


def summarize(
    document: Mapping[str, Any], gathered: Gathered | None = None
) -> dict[str, Any]:
    extra = (
        cfp_and_classification_report(gathered, document)
        if gathered is not None
        else {"season_type_counts": document.get("season_type_counts", {})}
    )
    return extra | {
        "population_unconfirmed": (
            population_unconfirmed_counts(gathered) if gathered is not None else None
        ),
        "unverified_populations": unverified_populations(gathered),
        "universe_totals": document["universe_totals"],
        "conflicts": len(document["conflicts"]),
        "incomplete_inspections": sum(
            not i["complete"] for i in document["inspections"]
        ),
        "orphan_evidence": document["orphan_evidence"]["count"],
    }


def _snapshot_prefixes(reader: cl.LakeReader) -> list[str]:
    return [
        cl.canonical_uri(bucket, src.LAKE_DATASET_PREFIX.format(dataset=dataset))
        for bucket in sorted(reader.authorized_buckets)
        for dataset in src.CATALOG_DATASETS
    ]


def _held_uris(config: Mapping[str, Any], buckets: Mapping[str, str]) -> list[str]:
    if "production" not in buckets:
        return []
    return [
        cl.canonical_uri(buckets["production"], k)
        for k in config.get("e2_held_keys", {})
    ]


def _json_text(value: Any) -> str:
    return cov.canonical_json(value)


# ------------------------------------------------------------------- archive snapshots


class _RecordingClient:
    """Pass-through S3 client that records the key of every HEAD/GET (not listings)."""

    def __init__(self, inner: Any, keys: set[str]) -> None:
        self._inner, self._keys = inner, keys

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def get_object(self, **kwargs: Any) -> Any:
        self._keys.add(str(kwargs["Key"]))
        return self._inner.get_object(**kwargs)

    def head_object(self, **kwargs: Any) -> Any:
        self._keys.add(str(kwargs["Key"]))
        return self._inner.head_object(**kwargs)


class ArchiveWatch:
    """Before/after snapshots of both archive prefixes plus every archive key accessed.

    Covers ``season-releases/v1`` (the reader's own prefix) and ``serving-row-exports/v1``
    in the same bucket; a read-only reader per prefix shares one recording client.
    """

    def __init__(self, reader: R2ArchiveStoreReader) -> None:
        self.keys: set[str] = set()
        client = _RecordingClient(reader._client, self.keys)  # noqa: SLF001
        reader._client = client  # noqa: SLF001 - record every archive HEAD/GET
        self.bucket = reader.config.bucket
        serving = dataclasses.replace(
            reader.config, mode="serving_exports", prefix=SERVING_EXPORTS_ARCHIVE_PREFIX
        )
        self.readers = [reader, R2ArchiveStoreReader(serving, client=client)]
        self.prefixes = sorted(
            f"s3://{self.bucket}/{r.config.prefix}/" for r in self.readers
        )

    def snapshot(self) -> cl.LakeSnapshot:
        objects: dict[str, cl.ObjectMeta | None] = {}
        complete: dict[str, bool] = {}
        for r in self.readers:
            prefix = f"s3://{self.bucket}/{r.config.prefix}/"
            try:
                listed = r.list_object_metadata_under_rel_prefix("")
            except Exception:  # noqa: BLE001 - reduces to an incomplete listing
                complete[prefix] = False
                continue
            complete[prefix] = True
            for item in listed:
                uri = cl.canonical_uri(self.bucket, item["key"])
                objects[uri] = cl.ObjectMeta(
                    uri, self.bucket, item["key"], item["size"],
                    item["etag"], item["last_modified"],
                )  # fmt: skip
        return cl.LakeSnapshot(objects, complete)

    def diff(
        self, before: cl.LakeSnapshot, after: cl.LakeSnapshot
    ) -> tuple[bool, dict[str, Any]]:
        """``(clean, document)``; unclean on any change, incomplete listing or uncovered access."""
        diff = cl.diff_snapshots(before, after)
        accessed = sorted(cl.canonical_uri(self.bucket, k) for k in self.keys)
        uncovered = [
            u
            for u in accessed
            if not any(
                snap.prefixes_complete.get(p) and u.startswith(p)
                for snap in (before, after)
                for p in self.prefixes
            )
        ]
        clean = diff.clean and not uncovered
        document = diff.to_json() | {
            "accessed_objects": accessed,
            "accessed_not_snapshotted": uncovered,
            "prefixes": self.prefixes,
            "clean": clean,
        }
        return clean, document


def unsuccessful_reasons(
    lake_diff: cl.SnapshotDiff,
    lake_reader: cl.LakeReader,
    archive_clean: bool,
) -> list[str]:
    """Reasons the run cannot count as a successful validation (empty when successful)."""
    reasons: list[str] = []
    if lake_diff.added or lake_diff.removed or lake_diff.changed:
        reasons.append("lake_changed_during_run")
    if lake_diff.incomplete:
        reasons.append("lake_snapshot_incomplete")
    if lake_reader.changed_during_read_uris():
        reasons.append("lake_object_changed_during_read")
    read = {r.uri for r in lake_reader.accessed_objects() if r.op == "get" and r.ok}
    if read & set(lake_diff.not_in_before):
        reasons.append("lake_read_without_pre_read_metadata")
    if not archive_clean:
        reasons.append("archive_changed_during_run")
    return reasons


# --------------------------------------------------------------------------- preflight


def _reason(err: Exception) -> str:
    return str(err) if isinstance(err, REASON_ERRORS) else "check_failed"


def run_preflight() -> dict[str, str]:
    """Checks with no data GET: reason codes only, never values or paths."""
    checks: dict[str, str] = {}
    checks["scope"] = (
        "ok"
        if os.environ.get(SCOPE_ENV_VAR) == LIVE_SCOPE
        else "scope_not_inventory_read"
    )
    deny = cl.load_deny_set()
    checks["deny_set"] = deny.unavailable_reason or "ok"
    checks["lake_credentials"] = (
        "ok"
        if all(os.environ.get(n, "").strip() for n in LAKE_READ_ENV)
        else "lake_credentials_missing"
    )
    buckets = lake_buckets()
    missing = sorted(v for r, v in LAKE_BUCKET_ENV.items() if r not in buckets)
    checks["bucket_variables"] = "ok" if not missing else "missing:" + ",".join(missing)
    try:
        authorized = cl.LakeReader(None, buckets, cl.DenySet()).authorized_buckets
        mapped = all(buckets.get(r) in authorized for r in ("preview", "production"))
        checks["bucket_mapping"] = "ok" if mapped else "branch_bucket_unmapped"
    except src.CoverageSourceError as err:
        checks["bucket_mapping"] = str(err)
    for env in NEON_URL_ENV:
        try:
            with open_neon_connection(env) as conn:
                if conn is None:
                    checks[f"neon_{env}"] = "neon_url_missing"
                else:
                    src.assert_neon_identity(conn, env)
                    checks[f"neon_{env}"] = "ok"
        except Exception as err:  # noqa: BLE001
            checks[f"neon_{env}"] = (
                str(err) if isinstance(err, REASON_ERRORS) else "neon_connect_failed"
            )
    if deny.unavailable_reason or "production" not in buckets:
        checks["lake_head_probe"] = "probe_prerequisites_failed"
    else:
        try:
            probe = cl.canonical_uri(buckets["production"], min(deny.keys))
            make_held_key_client().head(
                probe
            )  # HEAD only; absent or present both prove access
            checks["lake_head_probe"] = "ok"
        except Exception as err:  # noqa: BLE001
            checks["lake_head_probe"] = _reason(err)
    return checks


# ------------------------------------------------------------------------------- output


def _clear_stale(directory: Path, keep: set[str]) -> None:
    for path in directory.glob("game-coverage-inventory*.json"):
        if path.name not in keep:
            path.unlink()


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
        "--preflight",
        action="store_true",
        help="Check scope, deny set, buckets and Neon identity without any data GET.",
    )
    parser.add_argument(
        "--out-dir", type=Path, help="Write inventory JSON and report here."
    )
    parser.add_argument(
        "--partition-bytes",
        type=int,
        default=DEFAULT_PARTITION_BYTES,
        help="Partition the inventory per season above this serialized size.",
    )
    return parser


def main(
    argv: list[str] | None = None,
    *,
    gh_runner: Callable[[Sequence[str]], str] = default_gh_runner,
) -> int:
    args = build_parser().parse_args(argv)
    if args.preflight:
        checks = run_preflight()
        print(json.dumps(checks, sort_keys=True))
        return 0 if all(v == "ok" for v in checks.values()) else 1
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
    if args.partition_bytes <= 0:
        print("refused: --partition-bytes must be positive", file=sys.stderr)
        return 2
    try:
        config = load_config(args.offline_config) if args.offline_config else {}
        base = (
            args.offline_config.resolve().parent if args.offline_config else Path.cwd()
        )
        extras: dict[str, str] = {}
        reasons: list[str] = []
        with contextlib.ExitStack() as stack:
            reader = stack.enter_context(make_archive_reader()) if live else None
            lake_reader = make_held_key_client() if live else None
            buckets = lake_buckets() if live else {}
            neon = (
                {
                    env: stack.enter_context(open_verified_neon(env))
                    for env in NEON_URL_ENV
                }
                if live
                else None
            )
            if live:
                started = datetime.now(UTC).isoformat()
                counters_before = {
                    env: _counters_or_error(c) for env, c in neon.items() if c
                }
                prefixes = _snapshot_prefixes(lake_reader)
                held_uris = _held_uris(config, buckets)
                before = cl.snapshot_for_run(lake_reader, prefixes, held_uris)
                archive_watch = ArchiveWatch(reader)
                archive_before = archive_watch.snapshot()
            gathered = gather(
                config, base, reader=reader, neon=neon,
                lake_reader=lake_reader, buckets=buckets,
            )  # fmt: skip
            secrets = live_forbidden_secrets() if live else []
            document = build_document(gathered, secrets)
            if live:
                after = cl.snapshot_for_run(lake_reader, prefixes, held_uris)
                diff = cl.diff_snapshots(before, after)
                archive_clean, archive_doc = archive_watch.diff(
                    archive_before, archive_watch.snapshot()
                )
                reasons = unsuccessful_reasons(diff, lake_reader, archive_clean)
                extras[SNAPSHOT_DIFF_NAME] = _json_text(diff.to_json())
                extras[ARCHIVE_SNAPSHOT_DIFF_NAME] = _json_text(archive_doc)
                extras[EXECUTION_METADATA_NAME] = _json_text(
                    {
                        "started_at": started,
                        "finished_at": datetime.now(UTC).isoformat(),
                        "neon_write_counters": {
                            env: {
                                "before": counters_before[env],
                                "after": _counters_or_error(c),
                            }
                            for env, c in neon.items()
                            if c
                        },
                        "lake_objects_accessed": len(
                            lake_reader.accessed_object_uris()
                        ),
                        "lake_objects_read_verified": lake_reader.read_verified_count(),
                        "archive_objects_accessed": len(archive_watch.keys),
                        "successful": not reasons,
                        "unsuccessful_reasons": reasons,
                        "validation": (
                            "complete"
                            if not reasons
                            else "not_claimed_run_unsuccessful"
                        ),
                        "actions_artifacts": fetch_actions_metadata(gh_runner),
                        "population_unconfirmed": population_unconfirmed_counts(
                            gathered
                        ),
                        "unverified_populations": unverified_populations(gathered),
                        **cfp_and_classification_report(gathered, document),
                    }
                )
        files = inventory_files(document, args.partition_bytes)
        report = cov.render_report_markdown(document)
        for body in (report, *files.values(), *extras.values()):
            assert_sanitized_inventory_json(body, forbidden_secrets=secrets)
        if args.out_dir is not None:
            args.out_dir.mkdir(parents=True, exist_ok=True)
            _clear_stale(args.out_dir, set(files))
            # Manifest last: it is the commit marker of a partitioned inventory.
            for name in sorted(files, key=lambda n: n == INVENTORY_MANIFEST_NAME):
                _atomic_write(args.out_dir, name, files[name])
            for name, body in extras.items():
                _atomic_write(args.out_dir, name, body)
            _atomic_write(args.out_dir, REPORT_NAME, report)
    except REASON_ERRORS as err:
        print(f"error: {type(err).__name__}: {err}", file=sys.stderr)
        return 1
    except Exception as err:  # noqa: BLE001 - other messages may carry paths or identifiers
        print(f"error: {type(err).__name__}", file=sys.stderr)
        return 1
    if reasons:
        print(
            "error: unsuccessful_run: " + ",".join(reasons) + " (diagnostics written)",
            file=sys.stderr,
        )
        return 1
    print(json.dumps(summarize(document, gathered), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
