#!/usr/bin/env python3
"""Build the 2026 EPA candidate: ``byplay_v2`` and ``byplay_epa_v1`` refs plus a derived manifest.

    uv run python -m scripts.pipeline.build_epa_candidate --season 2026 \\
        --base-manifest conf/season/2026/revision_manifest_w16_v1.json --confirm-lake-write

Stop gates, all evaluated before the first write:

1. The base manifest's SHA-256 must equal the active Production release's
   ``revision_manifest_sha256`` (the certified final close).
2. Every input read is checked against the manifest's SHA-256s. ``games`` and ``teams`` come
   from the manifest's ``schedule`` and ``teams`` refs; ``plays`` is the Silver parent recorded
   in the base ``byplay`` version's sealed manifest (the revision manifest does not list it).
3. In-scope games (regular season, through week 15) must have a clock in every capture.
4. ``byplay_v2`` built from the in-scope plays must equal the base ``byplay`` on every shared
   column and sequence.

Then both datasets are written to the Preview lake as content-addressed refs (only with
``--confirm-lake-write``) and ``revision_manifest_w<N>_epa_v<k>.json`` is written next to
the base manifest, with ``revision_id`` suffix ``-epa-v<k>``. ``k`` is one past the highest
existing version; an existing version that already holds exactly what would be written for
it is reused instead (status ``unchanged``). No file is ever overwritten, the base manifest
is never modified, and the derived name never matches the committed
``revision_manifest_w<N>_v<k>.json`` pattern.

``byplay_epa`` retypes ``Fumble`` rows from their play text (``cks_picks_cfb.epa.fumble``);
the summary reports the rule counts over the in-scope plays.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from cks_picks_cfb.data.lake import (
    BuildRequest,
    DatasetRef,
    build_dataset_version,
    read_dataset,
)
from cks_picks_cfb.data.play_identity import BYPLAY_EPA_V1, BYPLAY_V2
from cks_picks_cfb.data.silver.contracts import SILVER_CONTRACTS
from cks_picks_cfb.data.storage.base import StorageError
from cks_picks_cfb.epa import EPModel, FGModel, build_byplay_epa
from cks_picks_cfb.epa.candidate import (
    THROUGH_WEEK,
    CandidateError,
    derived_manifest,
    derived_name,
    in_scope_game_ids,
    manifest_bytes,
    require_active_manifest,
    require_clocks_on_scope,
    require_v2_matches_v1,
)
from cks_picks_cfb.epa.fumble import fumble_engine_types, fumble_rule_counts
from cks_picks_cfb.features.byplay.enrichment import allplays_to_byplay
from cks_picks_cfb.season.manifest import validate_revision

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG = {
    "nullable_ppa": True,
    "play_identity": BYPLAY_V2,
    "scope": "regular_season",
    "through_week": THROUGH_WEEK,
}


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _input_ref(
    dataset: str, entry: dict, schema_version: str | None = None
) -> DatasetRef:
    version = entry["uri"].split("version=", 1)[1].split("/", 1)[0]
    return DatasetRef(
        dataset=dataset,
        version_id=version,
        schema_version=schema_version or SILVER_CONTRACTS[dataset].schema_version,
        content_sha=entry["sha256"],
        uri=entry["uri"],
    )


def plays_ref(reader, byplay: DatasetRef, parents: dict[str, DatasetRef]) -> DatasetRef:
    """The ``plays`` Silver parent recorded by the base ``byplay`` version.

    The base ``games`` and ``teams`` refs must be among the same parents, so the three inputs
    are one lineage.
    """
    sealed = json.loads(
        reader.read_bytes(byplay.uri.rsplit("/", 1)[0] + "/manifest.json")
    )
    versions = list(sealed.get("parent_versions") or ())
    if missing := [n for n, ref in parents.items() if ref.version_id not in versions]:
        raise CandidateError(f"base byplay lineage does not include {missing}")
    for version in versions:
        uri = f"lake/silver/dataset=plays/version={version}/manifest.json"
        if not reader.exists(uri):
            continue
        manifest = json.loads(reader.read_bytes(uri))
        if manifest.get("dataset") == "plays" and manifest.get("version_id") == version:
            return DatasetRef(
                dataset="plays",
                version_id=version,
                schema_version=manifest["schema_version"],
                content_sha=manifest["content_sha"],
                uri=manifest["uri"],
            )
    raise CandidateError("base byplay lineage has no resolvable plays parent")


def _write(writer, *, dataset, schema_version, parents, frame, as_of, code_sha, season):
    config_sha = _sha(
        json.dumps(CONFIG, sort_keys=True, separators=(",", ":")).encode()
    )
    ref, _ = build_dataset_version(
        writer,
        build=BuildRequest(
            dataset=dataset,
            parent_refs=tuple(parents),
            code_sha=code_sha,
            config_sha=config_sha,
            as_of=as_of,
            schema_version=schema_version,
            tier="silver",
        ),
        records=frame.to_dict("records"),
        partitions={"seasons": [season]},
    )
    return {"uri": ref.uri, "sha256": ref.content_sha}


def _write_manifest(
    base_path: Path, render: Callable[[int], bytes]
) -> tuple[Path, bytes, str]:
    """Reuse the ``epa_v<k>`` file equal to ``render(k)``, else create the next version."""
    prefix = derived_name(base_path.name).removesuffix("1.json")
    pattern = re.compile(rf"{re.escape(prefix)}(\d+)\.json")
    versions = [
        int(match.group(1))
        for path in base_path.parent.iterdir()
        if (match := pattern.fullmatch(path.name))
    ]
    for version in sorted(versions):
        path = base_path.parent / derived_name(base_path.name, version)
        if path.read_bytes() == (payload := render(version)):
            return path, payload, "unchanged"
    version = max(versions, default=0) + 1
    path = base_path.parent / derived_name(base_path.name, version)
    payload = render(version)
    with path.open("xb") as stream:
        stream.write(payload)
    return path, payload, "written"


def build_candidate(
    *,
    season: int,
    base_manifest: Path,
    reader,
    writer,
    active_manifest_sha: Callable[[], str | None],
    code_sha: str,
    repo_root: Path = REPO_ROOT,
    ep: EPModel | None = None,
    fg: FGModel | None = None,
) -> dict:
    """Run every gate, then write the lake refs and the derived manifest. Returns a summary."""
    base_path = (
        base_manifest if base_manifest.is_absolute() else repo_root / base_manifest
    )
    raw = base_path.read_bytes()
    base_sha = _sha(raw)
    require_active_manifest(base_sha, active_manifest_sha())
    base = json.loads(raw)
    if base.get("season") != season:
        raise CandidateError(f"{base_path.name} is not a {season} revision")
    derived_name(base_path.name)  # refuse a non-base manifest name before any write

    inputs = base["inputs"]
    games_ref = _input_ref("games", inputs["schedule"])
    teams_ref = _input_ref("teams", inputs["teams"])
    byplay_ref = _input_ref("byplay", inputs["byplay"])
    try:
        plays_parent = plays_ref(
            reader, byplay_ref, {"games": games_ref, "teams": teams_ref}
        )
        games = read_dataset(reader, games_ref)
        read_dataset(reader, teams_ref)  # verified parent; bytes otherwise unused
        v1 = read_dataset(reader, byplay_ref)
        plays = read_dataset(reader, plays_parent)
    except (StorageError, FileNotFoundError, KeyError) as error:
        raise CandidateError(f"cannot read verified inputs: {error}") from error

    scope = in_scope_game_ids(games, THROUGH_WEEK)
    plays = plays[plays["game_id"].astype("int64").isin(scope)].reset_index(drop=True)
    if plays.empty:
        raise CandidateError("no plays for the in-scope games")
    require_clocks_on_scope(plays)
    try:
        v2 = allplays_to_byplay(plays, nullable_ppa=True, play_identity=BYPLAY_V2)
    except ValueError as error:
        raise CandidateError(f"byplay_v2 build blocked: {error}") from error
    v1 = v1[v1["game_id"].astype("int64").isin(scope)].reset_index(drop=True)
    require_v2_matches_v1(v1, v2)
    ep, fg = ep or EPModel.load(), fg or FGModel.load()
    try:
        epa = build_byplay_epa(
            v2, plays, season=season, ep=ep, fg=fg, recovered_clock=None
        )
    except ValueError as error:
        raise CandidateError(f"byplay_epa build blocked: {error}") from error

    as_of = datetime.fromisoformat(base["captured_at"].replace("Z", "+00:00"))
    common = {"as_of": as_of, "code_sha": code_sha, "season": season}
    v2_input = _write(
        writer,
        dataset="byplay",
        schema_version=BYPLAY_V2,
        parents=(plays_parent, games_ref, teams_ref),
        frame=v2,
        **common,
    )
    v2_parent = _input_ref("byplay", v2_input, schema_version=BYPLAY_V2)
    epa_input = _write(
        writer,
        dataset="byplay_epa",
        schema_version=BYPLAY_EPA_V1,
        parents=(v2_parent,),
        frame=epa,
        **common,
    )
    try:
        relative = base_path.relative_to(repo_root)
    except ValueError:
        relative = base_path

    def render(version: int) -> bytes:
        manifest = derived_manifest(
            base,
            base_path=relative.as_posix(),
            base_sha=base_sha,
            byplay_v2=v2_input,
            byplay_epa=epa_input,
            code_sha=code_sha,
            version=version,
        )
        validate_revision(manifest)
        return manifest_bytes(manifest)

    output, payload, status = _write_manifest(base_path, render)
    return {
        "status": status,
        "manifest": str(output),
        "manifest_sha256": _sha(payload),
        "byplay_v2": v2_input,
        "byplay_epa": epa_input,
        "rows": {"byplay_v2": len(v2), "byplay_epa": len(epa)},
        "games": len(scope),
        "fumble_rule": fumble_rule_counts(fumble_engine_types(plays)),
    }


def real_lake_writer(confirm: bool):
    """The Preview lake backend; refuses unless the write was explicitly confirmed."""
    if not confirm:
        raise CandidateError(
            "refusing to write to the Preview lake without --confirm-lake-write"
        )
    from dotenv import load_dotenv

    from cks_picks_cfb.data.storage import get_storage

    load_dotenv()
    return get_storage(environment="preview")


def production_active_manifest_sha(season: int) -> str | None:
    """``revision_manifest_sha256`` of the active Production release (read-only query)."""
    import psycopg

    from cks_picks_cfb.data.runtime import resolve_runtime_target

    url = resolve_runtime_target("production").database_url
    with psycopg.connect(url) as conn:
        rows = conn.execute(
            "SELECT revision_manifest_sha256 FROM season_releases "
            "WHERE environment = 'production' AND season = %s AND status = 'active'",
            (season,),
        ).fetchall()
    if len(rows) > 1:
        raise CandidateError(
            f"expected one active Production release, found {len(rows)}"
        )
    return rows[0][0] if rows else None


def _git_sha() -> str:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=False
    )
    if result.returncode:
        raise CandidateError("cannot read the code SHA")
    return result.stdout.strip()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--season", type=int, choices=(2026,), required=True)
    parser.add_argument("--base-manifest", type=Path, required=True)
    parser.add_argument("--confirm-lake-write", action="store_true")
    args = parser.parse_args(argv)
    try:
        writer = real_lake_writer(args.confirm_lake_write)
        result = build_candidate(
            season=args.season,
            base_manifest=args.base_manifest,
            reader=writer,
            writer=writer,
            active_manifest_sha=lambda: production_active_manifest_sha(args.season),
            code_sha=_git_sha(),
        )
    except CandidateError as error:
        raise SystemExit(f"STOP: {error}") from error
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
