"""Outcome-blind rebuild spike for four pruned Production releases (Weeks 9-12).

    uv run python -m scripts.research.phase_f_rebuild_spike \\
        [--repo-main DIR] [--lab-root DIR] --output INVENTORY.json            # stage 6a
    uv run python -m scripts.research.phase_f_rebuild_spike ... --rebuild \\
        --scratch-dir DIR                                                      # stage 6b

Stage 6a (default, no rebuild, no database) lists, per release, every input a rebuild
needs and whether it is recoverable from local files, naming the exact missing item. The
output is canonical JSON with no timestamps and no absolute paths, so it is deterministic.

Stage 6b is gated on a complete 6a inventory and never runs an unmodified historical
prepare path. `OutcomeBlindReader` raises on any finals/outcome pin, `blind_grade_predictions`
replaces `grade_predictions` with a call that receives no outcome rows, and a release that
cannot be rebuilt faithfully is reported UNRESOLVED with the precise reason. A digest
mismatch is never papered over: confirmed facts and suspected causes are reported apart.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path

import pandas as pd

from scripts.research.phase_f_v5_parity import write_canonical

SCHEMA = "phase_f_rebuild_spike_v1"
REPO = Path(__file__).resolve().parents[2]
RELEASES = {"923f3c7b": 9, "3921681d": 10, "5d50a63e": 11, "06917363": 12}
PRUNE_EXPORT = "session_logs/2026-12-07/01-neon-release-prune-export.json"
DIGEST_AUDIT = "docs/plans/2026-12-21/evidence/served-digest-audit-2026-12-21.json"
RETAINED_FIELDS = (
    "release_id",
    "model_manifest_sha256",
    "revision_manifest_sha256",
    "workflow_version",
    "grading_policy_sha256",
    "code_sha",
    "config_sha",
    "run_manifest_uri",
    "run_manifest_sha256",
    "verification_uri",
    "verification_sha256",
    "active_week",
    "created_at",
)
#: Revision pins whose bytes are outcomes: a rebuild may never read them.
OUTCOME_PIN_NAMES = frozenset({"finals", "outcomes", "scoring_events"})
SKIP_DIRS = frozenset({".git", ".worktrees", "node_modules", ".venv"})
FORBIDDEN_TREE = "n1a-local-release-archive"
MAX_JSON_BYTES = 8_000_000
CODE_MODULES = (
    "prepare",
    "grading",
    "projection_serving",
    "projection_football",
    "release",
    "inputs",
)
SEARCH_SECONDS_PER_STEP = 1


# --------------------------------------------------------------------------- helpers
def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def label(roots: Sequence[tuple[str, Path]], path: Path) -> str:
    for name, root in roots:
        with contextlib.suppress(ValueError):
            return f"{name}:{path.relative_to(root).as_posix()}"
    return path.name


def walk_files(root: Path) -> Iterator[Path]:
    """Every file under root, never entering VCS data or the archive worktree."""
    if not root.is_dir():
        return
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and d != FORBIDDEN_TREE)
        for name in sorted(files):
            yield Path(base) / name


def json_sha_index(
    roots: Sequence[tuple[str, Path]],
) -> dict[str, list[tuple[str, Path]]]:
    """sha256 -> (label, path) of every small JSON file under the roots."""
    index: dict[str, dict[str, Path]] = {}
    for _, root in roots:
        for path in walk_files(root):
            if path.suffix != ".json" or path.is_symlink():
                continue
            try:
                if path.stat().st_size > MAX_JSON_BYTES:
                    continue
                digest = sha256_path(path)
            except OSError:
                continue
            index.setdefault(digest, {})[label(roots, path)] = path
    return {k: sorted(v.items()) for k, v in index.items()}


def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, check=False
    )


def commit_exists(repo: Path, sha: str) -> bool:
    return git(repo, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0


def repo_blob_by_sha256(repo: Path, rel: str, digest: str) -> str | None:
    """A committed version of repo file `rel` whose bytes hash to `digest`."""
    current = repo / rel
    if current.is_file() and sha256_path(current) == digest:
        return "worktree"
    log = git(repo, "log", "--all", "--format=%H", "--", rel)
    for commit in log.stdout.decode().split():
        shown = git(repo, "show", f"{commit}:{rel}")
        if shown.returncode == 0 and sha256_bytes(shown.stdout) == digest:
            return f"git:{commit}"
    return None


# ------------------------------------------------------------ identity verification
def candidate_as_of(start: dt.datetime, end: dt.datetime) -> Iterator[str]:
    stamp = start.replace(microsecond=0)
    while stamp <= end:
        yield stamp.strftime("%Y-%m-%dT%H:%M:%SZ")
        stamp += dt.timedelta(seconds=SEARCH_SECONDS_PER_STEP)


def recover_as_of(
    row: Mapping, captured_at: str, run_id_for: Callable[[dict], str]
) -> dict:
    """Find the run `as_of` whose identity hashes to the retained run id.

    The run id is a SHA-256 over the whole run identity, so a candidate is accepted only
    when every other identity field is retained and the recomputed id equals it. This is
    verification against a retained hash, never a guess.
    """
    run_id = row["release_id"].split("-", 1)[1]
    created = dt.datetime.fromisoformat(str(row["created_at"]))
    start = dt.datetime.fromisoformat(captured_at.replace("Z", "+00:00"))
    base = {
        "model_manifest_sha256": row["model_manifest_sha256"],
        "revision_manifest_sha256": row["revision_manifest_sha256"],
        "workflow_version": row["workflow_version"],
        "grading_policy_sha256": row["grading_policy_sha256"],
        "code_sha": row["code_sha"],
        "config_sha": row["config_sha"],
        "season": 2026,
        "active_week": int(row["active_week"]),
    }
    hits = []
    for as_of in candidate_as_of(start, created):
        for through in (base["active_week"] - 1, base["active_week"]):
            for mode in ("live", "reconstructed"):
                identity = {
                    **base,
                    "through_week": through,
                    "as_of": as_of,
                    "next_week_mode": mode,
                }
                if run_id_for(identity) == run_id:
                    hits.append({"as_of": as_of, "through_week": through, "mode": mode})
    window = {
        "from": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "to": created.isoformat(),
    }
    if len(hits) == 1:
        return {"status": "verified_against_run_id", **hits[0], "window": window}
    return {
        "status": "unrecoverable",
        "hits": hits,
        "window": window,
        "reason": (
            "no identity in the search window hashes to the retained run id"
            if not hits
            else "more than one identity hashes to the retained run id"
        ),
    }


# --------------------------------------------------------------------------- pins
def resolve_pin(
    name: str, ref: Mapping, lake_roots: Sequence[tuple[str, Path]], repo: Path
) -> dict:
    uri, digest = ref["uri"], ref["sha256"]
    entry = {
        "name": name,
        "uri": uri,
        "sha256": digest,
        "outcome_bearing": name in OUTCOME_PIN_NAMES,
    }
    if uri.startswith("conf/"):
        source = repo_blob_by_sha256(repo, uri, digest)
        return {
            **entry,
            "status": "present_verified" if source else "absent",
            "source": source,
        }
    seen_mismatch = None
    for root_name, root in lake_roots:
        path = root / uri
        if path.is_file():
            if sha256_path(path) == digest:
                return {
                    **entry,
                    "status": "present_verified",
                    "source": f"{root_name}:{uri}",
                }
            seen_mismatch = f"{root_name}:{uri}"
    if seen_mismatch:
        return {**entry, "status": "present_sha_mismatch", "source": seen_mismatch}
    return {**entry, "status": "absent", "source": None}


def pin_gaps(owner: str, pins: Sequence[dict]) -> list[str]:
    return [
        f"{owner} pin '{p['name']}' bytes {p['status'].replace('_', ' ')}: "
        f"{p['uri']} (sha256 {p['sha256']})"
        for p in pins
        if p["status"] != "present_verified"
    ]


def quote_snapshot_timestamps(
    pin: dict, lake_roots: Sequence[tuple[str, Path]]
) -> dict:
    version = re.search(r"version=([^/]+)", pin["uri"])
    base = {
        "quote_version": version.group(1) if version else None,
        "quote_sha256": pin["sha256"],
    }
    if pin["status"] != "present_verified":
        return {**base, "captured_at_range": None}
    root_name, _, rel = pin["source"].partition(":")
    root = dict(lake_roots)[root_name]
    column = pd.read_parquet(root / rel, columns=["captured_at"]).captured_at
    stamps = pd.to_datetime(column, utc=True)
    return {
        **base,
        "captured_at_range": [stamps.min().isoformat(), stamps.max().isoformat()],
    }


# ------------------------------------------------------------------ code inspection
def code_inspection(repo: Path, sha: str) -> dict:
    if not commit_exists(repo, sha):
        return {"commit_in_git": False}
    modules = {}
    for name in CODE_MODULES:
        rel = f"src/cks_picks_cfb/season/{name}.py"
        then = git(repo, "rev-parse", f"{sha}:{rel}")
        now = git(repo, "rev-parse", f"HEAD:{rel}")
        modules[name] = (
            "same_blob_as_head"
            if then.returncode == 0 and then.stdout == now.stdout
            else "differs_from_head"
            if then.returncode == 0
            else "absent_at_commit"
        )
    prepare = git(repo, "show", f"{sha}:src/cks_picks_cfb/season/prepare.py")
    text = prepare.stdout.decode() if prepare.returncode == 0 else ""
    return {
        "commit_in_git": True,
        "season_modules_vs_head": modules,
        "prepare_calls_grade_predictions_with_inputs_finals": (
            "grade_predictions(" in text and "inputs.finals" in text
        ),
    }


# --------------------------------------------------------------- stage 6a inventory
def release_inventory(
    short: str,
    *,
    export: Mapping,
    audit: Mapping,
    manifests: Mapping[str, list[tuple[str, Path]]],
    lake_roots: Sequence[tuple[str, Path]],
    run_roots: Sequence[Path],
    repo: Path,
    run_id_for: Callable[[dict], str],
    as_of_search: bool = True,
) -> dict:
    gaps: list[str] = []
    rows = [
        r
        for r in export["production"]["season_releases"]
        if r["release_id"].split("-")[-1].startswith(short)
    ]
    if len(rows) != 1:
        return {
            "release": short,
            "complete": False,
            "required_gaps": [f"retained season_releases row for {short} not found"],
        }
    row = rows[0]
    missing_fields = [f for f in RETAINED_FIELDS if row.get(f) in (None, "")]
    gaps += [f"retained season_releases field '{f}' missing" for f in missing_fields]
    registered = next(
        (
            r
            for r in audit["registered_digests"]["releases"]
            if r["release"] == short and r["environment"] == "production"
        ),
        None,
    )
    if registered is None:
        gaps.append("registered production predictions digest absent from audit")
    digest = registered and {
        "rows": registered["predictions"]["rows"],
        "sha256": registered["predictions"]["sha256"],
        "authenticated": registered["authenticated"],
    }
    # Revision and model manifests, found by content hash.
    revision_sha = row.get("revision_manifest_sha256")
    revision_hits = manifests.get(revision_sha, [])
    revision = json.loads(revision_hits[0][1].read_text()) if revision_hits else None
    revision_info = {"sha256": revision_sha, "found_at": [h[0] for h in revision_hits]}
    pins: list[dict] = []
    if revision is None:
        gaps.append(
            f"revision manifest with sha256 {revision_sha} not found in any search root"
        )
    else:
        refs = dict(revision["inputs"])
        if "score_reconciliation_exceptions" in revision:
            refs["score_reconciliation_exceptions"] = revision[
                "score_reconciliation_exceptions"
            ]
        pins = [
            resolve_pin(name, ref, lake_roots, repo)
            for name, ref in sorted(refs.items())
        ]
        gaps += pin_gaps("revision", pins)
    model_sha = row.get("model_manifest_sha256")
    model_hits = manifests.get(model_sha, [])
    model_pins: list[dict] = []
    if not model_hits:
        gaps.append(
            f"model manifest with sha256 {model_sha} not found in any search root"
        )
    else:
        model = json.loads(model_hits[0][1].read_text())
        model_pins = [
            resolve_pin(name, ref, lake_roots, repo)
            for name, ref in sorted(model["inputs"].items())
        ]
        gaps += pin_gaps("model", model_pins)
    # Market quote version and snapshot timestamps.
    quote_pin = next((p for p in pins if p["name"] == "market_quotes"), None)
    market = None
    if quote_pin is not None:
        market = quote_snapshot_timestamps(quote_pin, lake_roots)
        if market["captured_at_range"] is None:
            gaps.append(
                "market snapshot captured_at timestamps unreadable: market_quotes "
                f"version {market['quote_version']} bytes not present"
            )
    elif revision is not None:
        gaps.append("revision pins no market_quotes input")
    # as_of / through_week / mode.
    identity = {"status": "unrecoverable", "reason": "revision manifest unavailable"}
    if revision is not None and not missing_fields and as_of_search:
        identity = recover_as_of(row, revision["captured_at"], run_id_for)
    if identity["status"] != "verified_against_run_id":
        gaps.append(
            "run as_of / through_week / next_week_mode not verified against the "
            f"retained run id: {identity.get('reason', identity['status'])}"
        )
    run_id = row["release_id"].split("-", 1)[1]
    code_sha = row.get("code_sha") or ""
    inspected = (
        code_inspection(repo, code_sha) if code_sha else {"commit_in_git": False}
    )
    if not inspected["commit_in_git"]:
        gaps.append(f"code_sha {code_sha} is not a commit in the local git repository")
    run_dirs = sorted(
        {
            f"{root.name}/{d.name}"
            for root in run_roots
            if root.is_dir()
            for d in root.glob(f"*/{run_id}")
            if d.is_dir()
        }
    )
    return {
        "release": short,
        "week": RELEASES[short],
        "retained_row": {
            "fields": {f: row.get(f) for f in RETAINED_FIELDS},
            "missing_fields": missing_fields,
        },
        "registered_predictions_digest": digest,
        "revision_manifest": revision_info,
        "revision_pins": pins,
        "model_manifest": {"sha256": model_sha, "found_at": [h[0] for h in model_hits]},
        "model_pins": model_pins,
        "market": market,
        "identity_recovery": identity,
        "code": {"sha": code_sha, **inspected},
        "run_artifacts": {
            "run_id": run_id,
            "run_manifest_uri": row.get("run_manifest_uri"),
            "local_dirs": run_dirs,
            "required_for_rebuild": False,
            "note": (
                "serving-projections.json would hold the prediction rows directly"
                if run_dirs
                else f"season-run:{run_id}/ artifacts absent under local run roots"
            ),
        },
        "required_gaps": sorted(set(gaps)),
        "complete": not gaps,
    }


def build_inventory(
    *,
    repo_main: Path,
    lab_root: Path,
    releases: Sequence[str] = tuple(RELEASES),
    repo: Path = REPO,
    run_id_for: Callable[[dict], str] | None = None,
) -> dict:
    if run_id_for is None:
        from cks_picks_cfb.season.verification import run_id_for as run_id_for
    export = json.loads((repo / PRUNE_EXPORT).read_text())
    audit = json.loads((repo / DIGEST_AUDIT).read_text())
    roots = [
        ("repo", repo),
        ("main", repo_main),
        ("lab", lab_root),
    ]
    manifest_roots = [
        ("repo-conf", repo / "conf"),
        ("main-conf", repo_main / "conf"),
        ("main-season-artifacts", repo_main / "artifacts" / "season"),
        ("lab-output", lab_root / "output"),
    ]
    lake_roots = [
        *roots,
        ("lab-source", lab_root / "source"),
        ("main-artifacts", repo_main / "artifacts"),
        *(
            (f"lab-source/{d.name}", d)
            for d in sorted((lab_root / "source").glob("*"))
            if d.is_dir()
        ),
    ]
    manifests = json_sha_index(manifest_roots)
    run_roots = [repo_main / "artifacts" / "season" / "2026"]
    inventory = {
        name: release_inventory(
            name,
            export=export,
            audit=audit,
            manifests=manifests,
            lake_roots=lake_roots,
            run_roots=run_roots,
            repo=repo,
            run_id_for=run_id_for,
        )
        for name in releases
    }
    return {
        "schema": SCHEMA,
        "stage": "6a_inventory",
        "outcome_blind": "no finals, outcome or grade bytes were opened; pins are only hashed",
        "recoverability": [
            {
                "release": name,
                "week": RELEASES[name],
                "complete": inv["complete"],
                "missing": inv["required_gaps"],
            }
            for name, inv in inventory.items()
        ],
        "releases": inventory,
    }


# ---------------------------------------------------------- stage 6b: outcome guards
class OutcomeAccessError(RuntimeError):
    """A rebuild path touched evaluation labels."""


class OutcomeBlindReader:
    """Reader wrapper that raises on any finals/outcome pin (bytes or metadata)."""

    def __init__(self, reader, outcome_uris: set[str]) -> None:
        self._reader = reader
        self.outcome_uris = set(outcome_uris)
        self.read: list[str] = []

    def _check(self, uri: str) -> None:
        if uri in self.outcome_uris or "dataset=game_outcomes" in uri:
            raise OutcomeAccessError(f"outcome pin is unreachable in a rebuild: {uri}")

    def read_bytes(self, uri: str) -> bytes:
        self._check(uri)
        self.read.append(uri)
        return self._reader.read_bytes(uri)

    def object_metadata(self, uri: str):
        self._check(uri)
        return self._reader.object_metadata(uri)


def outcome_uris_of(revision: Mapping) -> set[str]:
    return {
        ref["uri"]
        for name, ref in revision["inputs"].items()
        if name in OUTCOME_PIN_NAMES
    }


def no_outcomes() -> pd.DataFrame:
    return pd.DataFrame(columns=["season", "game_id", "home_points", "away_points"])


def blind_grade_predictions(grade: Callable) -> Callable:
    """`grade_predictions` that is handed no outcome rows, so nothing can settle.

    Quote selection (side, point, snapshot, quote ids) never reads finals; only
    `result` and `units` do, and those are absent from season_release_predictions.
    """

    def blind(predictions, schedule, finals, retained, fallback, **kwargs):
        return grade(predictions, schedule, no_outcomes(), retained, fallback, **kwargs)

    return blind


@contextlib.contextmanager
def outcome_blind_prepare(prepare_module) -> Iterator[None]:
    """Route `prepare.compute`'s grading through the label-free wrapper."""
    original = prepare_module.grade_predictions
    prepare_module.grade_predictions = blind_grade_predictions(original)
    try:
        yield
    finally:
        prepare_module.grade_predictions = original


def classify_rebuild(rows: list[dict], registered: Mapping, projection_check) -> dict:
    """Compare a rebuilt full predictions row set with the registered digest."""
    rebuilt = projection_check(rows)
    row_hash = rebuilt["sha256"]
    if rebuilt == {"rows": registered["rows"], "sha256": registered["sha256"]}:
        return {
            "status": "tier3_reconstructed_verified",
            "rebuilt_row_hash": row_hash,
            "rows": rebuilt["rows"],
        }
    return {
        "status": "unresolved",
        "confirmed": {
            "rebuilt": rebuilt,
            "registered": {"rows": registered["rows"], "sha256": registered["sha256"]},
            "row_count_equal": rebuilt["rows"] == registered["rows"],
            "digest_equal": False,
        },
        "suspected_causes": [
            "unknown: a digest mismatch alone cannot identify the first differing field "
            "without independent reference rows"
        ],
    }


def rebuild_decision(inv: Mapping) -> dict:
    """Stage 6b gate for one release: UNRESOLVED unless 6a is complete and faithful."""
    if not inv.get("complete"):
        return {
            "release": inv["release"],
            "status": "unresolved",
            "reason": "stage 6a inventory is incomplete; no rebuild attempted",
            "missing": inv.get("required_gaps", []),
        }
    modules = inv["code"]["season_modules_vs_head"]
    differing = sorted(k for k, v in modules.items() if v != "same_blob_as_head")
    if differing:
        return {
            "release": inv["release"],
            "status": "unresolved",
            "reason": "season modules at code_sha differ from HEAD and need a "
            "per-sha outcome-blind path review",
            "differing_modules": differing,
        }
    return {
        "release": inv["release"],
        "status": "ready_unexecuted",
        "reason": "inventory complete; the guarded executor must run in a scratch "
        "worktree at code_sha (not wired in this spike)",
    }


def scratch_worktree(repo: Path, scratch: Path, short: str, sha: str) -> Path:
    path = scratch / f"rebuild-{short}"
    result = git(repo, "worktree", "add", "--detach", str(path), sha)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode())
    return path


# -------------------------------------------------------------------------- CLI
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--repo-main", type=Path, default=os.environ.get("CFB_REPO_MAIN")
    )
    parser.add_argument("--lab-root", type=Path, default=os.environ.get("CFB_LAB_ROOT"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--releases", nargs="+", default=list(RELEASES), choices=RELEASES
    )
    parser.add_argument("--rebuild", action="store_true")
    parser.add_argument("--scratch-dir", type=Path)
    args = parser.parse_args(argv)
    if args.repo_main is None or args.lab_root is None:
        parser.error("--repo-main/--lab-root or CFB_REPO_MAIN/CFB_LAB_ROOT required")
    inventory = build_inventory(
        repo_main=Path(args.repo_main),
        lab_root=Path(args.lab_root),
        releases=args.releases,
    )
    if args.rebuild:
        if args.scratch_dir is None:
            parser.error("--rebuild requires --scratch-dir")
        inventory["stage"] = "6b_rebuild"
        inventory["rebuild"] = [
            rebuild_decision(inv) for inv in inventory["releases"].values()
        ]
    digest = write_canonical(inventory, args.output)
    print(
        json.dumps(
            {
                "output_sha256": digest,
                "recoverability": [
                    {k: r[k] for k in ("release", "week", "complete")}
                    | {"gaps": len(r["missing"])}
                    for r in inventory["recoverability"]
                ],
            },
            indent=1,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
