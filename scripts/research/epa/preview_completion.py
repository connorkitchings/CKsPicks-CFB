"""Complete the EPA input audit with read-only Preview reads of pinned Silver plays.

Every lineage and checksum check runs before the first local write: an exception
aborts with nothing written. Diagnostic failures are recorded as stop gates.
Writes go only under CFB_LAB_LOCAL_ROOT (create-once mirrors and one lab stage)
and to the evidence files in docs/plans.
"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

from cks_picks_cfb.data import lake
from cks_picks_cfb.data.lake import DatasetRef, parquet_bytes, read_dataset
from cks_picks_cfb.data.play_filters import scrimmage_play_mask
from cks_picks_cfb.data.play_identity import BYPLAY_V2
from cks_picks_cfb.data.schema_contracts import schema_for, validate_frame
from cks_picks_cfb.data.silver.contracts import silver_contract
from cks_picks_cfb.features.byplay.enrichment import allplays_to_byplay
from cks_picks_cfb.ratings_lab.artifacts import (
    R2LabStore,
    ReadOnlySource,
    canonical_json,
    sha256,
)
from scripts.analysis.play_identity_impact import source_play_ids
from scripts.research import repeatable_signals as screen
from scripts.research import simple_benchmarks as benchmarks
from scripts.research.epa.input_audit import CENSUS, EVIDENCE, SEASONS

PREVIEW_ENV = tuple(
    f"CFB_R2_PREVIEW_{name}"
    for name in ("BUCKET", "ACCOUNT_ID", "ACCESS_KEY", "SECRET_KEY")
)
COLLISION_GAME = 401310699
CORRECTIONS = "data_corrections"
STAGE = "epa-byplay"
SEQUENCE = ["season", "game_id", "drive_number", "play_number"]
JOIN_KEY = ["season", "game_id", "source_play_id"]
MATCH = ["play_text", "yards_gained", "ppa", "play_type"]
MODULES = (
    "scripts/research/epa/preview_completion.py",
    "src/cks_picks_cfb/features/byplay/enrichment.py",
    "src/cks_picks_cfb/features/byplay/corrections.py",
    "src/cks_picks_cfb/data/play_identity.py",
    "src/cks_picks_cfb/data/play_order.py",
)
# Canonical name -> accepted Silver plays spellings, first match wins.
RAW = {
    "play_id": ("play_id", "id"),
    "play_type": ("play_type",),
    "period": ("period", "quarter"),
    "clock_minutes": ("clock_minutes",),
    "clock_seconds": ("clock_seconds",),
    "down": ("down",),
    "distance": ("distance", "yards_to_first"),
    "yards_to_goal": ("yards_to_goal",),
    "offense_score": ("offense_score",),
    "defense_score": ("defense_score",),
}
STATE = ["down", "distance", "yards_to_goal", "offense_score", "defense_score"]
CLOCK = ["clock_minutes", "clock_seconds"]


class CachedSource:
    """Read each Preview object once, so verified bytes are the bytes mirrored."""

    def __init__(self, source):
        self._source = source
        self._cache: dict[str, bytes] = {}

    def read_bytes(self, key: str) -> bytes:
        if key not in self._cache:
            self._cache[key] = self._source.read_bytes(key)
        return self._cache[key]


def require_env() -> None:
    """Exit naming only the unset variables, never any value."""
    names = (*PREVIEW_ENV, "CFB_LAB_LOCAL_ROOT")
    if missing := [name for name in names if not os.environ.get(name)]:
        raise SystemExit("Missing environment variables: " + ", ".join(missing))


def preview_source() -> ReadOnlySource:
    """Read-only Preview source from exactly five variables."""
    bucket, account, access, secret = (os.environ[name] for name in PREVIEW_ENV)
    return ReadOnlySource(
        R2LabStore(
            bucket=bucket,
            account=account,
            access=access,
            secret=secret,
            endpoint=os.getenv("CFB_R2_PREVIEW_ENDPOINT"),
        )
    )


def lab_root() -> Path:
    root = Path(os.environ["CFB_LAB_LOCAL_ROOT"]).expanduser()
    if not root.is_dir():
        raise SystemExit("CFB_LAB_LOCAL_ROOT is not a mounted directory")
    return root


def gate(name: str, detail: str) -> dict[str, str]:
    return {"gate": name, "detail": detail}


# ------------------------------------------------------------------ pins
def lake_key(dataset: str, version: str, name: str) -> str:
    return f"lake/silver/dataset={dataset}/version={version}/{name}"


def read_manifest(source, dataset: str, version: str) -> dict:
    manifest = json.loads(
        source.read_bytes(lake_key(dataset, version, "manifest.json"))
    )
    if manifest.get("dataset") != dataset:
        raise ValueError(
            f"Parent {version} is {manifest.get('dataset')!r}, not {dataset!r}"
        )
    expected = {
        "version_id": version,
        "uri": lake_key(dataset, version, "data.parquet"),
    }
    if wrong := sorted(k for k, v in expected.items() if manifest.get(k) != v):
        raise ValueError(f"{dataset}/{version} manifest lineage mismatch: {wrong}")
    return manifest


def version_recomputed(manifest: dict) -> bool | None:
    """Recompute the lake version ID; None when parents are not in the manifest."""
    if manifest.get("parent_versions"):
        return None
    identity = {
        "dataset": manifest["dataset"],
        "tier": manifest.get("tier"),
        "schema_version": manifest["schema_version"],
        "content_sha": manifest["content_sha"],
        "parents": [],
        "source_captures": list(manifest.get("source_capture_ids", ())),
        "code_sha": manifest.get("code_sha"),
        "config_sha": manifest.get("config_sha"),
    }
    if manifest.get("identity_version", "v1") == "dataset_identity_v2":
        identity.update(
            identity_version="dataset_identity_v2",
            as_of=manifest["as_of"],
            partitions=manifest.get("partitions", {}),
            schema_sha=manifest.get("schema_sha"),
        )
    digest = sha256(lake._canonical_json(identity))[:24]
    return digest == manifest["version_id"]


def read_pinned(source, manifest: dict) -> tuple[pd.DataFrame, dict]:
    ref = DatasetRef(
        manifest["dataset"],
        manifest["version_id"],
        manifest["schema_version"],
        manifest["content_sha"],
        manifest["uri"],
    )
    frame = read_dataset(source, ref)  # verifies the content SHA before decoding
    if len(frame) != manifest["row_count"]:
        raise ValueError(f"{ref.dataset}/{ref.version_id} row count differs")
    return frame, {
        "dataset": ref.dataset,
        "uri": ref.uri,
        "version_id": ref.version_id,
        "content_sha": ref.content_sha,
        "file_sha256": sha256(source.read_bytes(ref.uri)),
        "row_count": len(frame),
        "schema_version": ref.schema_version,
        "source_capture_count": len(manifest.get("source_capture_ids", ())),
        "code_sha": manifest.get("code_sha"),
        "version_id_recomputed": version_recomputed(manifest),
    }


def census_check(pin: dict, candidate: dict) -> dict:
    return {
        "candidate_uri": candidate["ref_uri"],
        "candidate_sha256": candidate["ref_sha256"],
        "candidate_rows": int(candidate["rows"]),
        "uri_matches": candidate["ref_uri"] == pin["uri"],
        "version_matches": f"version={pin['version_id']}/" in candidate["ref_uri"],
        "rows_match": int(candidate["rows"]) == pin["row_count"],
        "sha256_matches_content_sha": candidate["ref_sha256"] == pin["content_sha"],
        "sha256_matches_file": candidate["ref_sha256"] == pin["file_sha256"],
    }


def pin_season(
    source, season: int, entry: dict, objects: dict, candidate: dict
) -> tuple[pd.DataFrame, dict, list[dict]]:
    """Silver plays for one season via the 6A byplay manifest's first parent."""
    if season not in SEASONS:
        raise ValueError(f"Season {season} outside 2015-2019 and 2021 refused")
    byplay = entry["datasets"]["byplay"]
    key = byplay["keys"][1]
    raw = source.read_bytes(key)
    if sha256(raw) != byplay["manifest_sha256"] or objects.get(key) != sha256(raw):
        raise ValueError(f"{season} byplay manifest SHA mismatch")
    manifest = json.loads(raw)
    if (
        list(manifest.get("parent_versions", ())) != list(entry["parents"])
        or manifest.get("schema_version") != "byplay_v1"
        or manifest.get("content_sha") != byplay["ref"]["content_sha"]
    ):
        raise ValueError(f"{season} byplay manifest lineage differs from the summary")
    plays, pin = read_pinned(
        source, read_manifest(source, "plays", entry["parents"][0])
    )
    if set(plays["season"].astype(int)) != {season}:
        raise ValueError(f"{season} plays partition holds other seasons")
    pin["byplay_v1_manifest"] = {
        "key": key,
        "sha256": byplay["manifest_sha256"],
        "code_sha": manifest.get("code_sha"),
    }
    pin["census"] = census_check(pin, candidate)
    gates = [
        gate("census_mismatch", f"{season} {name}")
        for name in ("uri_matches", "version_matches", "rows_match")
        if not pin["census"][name]
    ]
    if not (
        pin["census"]["sha256_matches_content_sha"]
        or pin["census"]["sha256_matches_file"]
    ):
        gates.append(gate("census_mismatch", f"{season} sha256"))
    if pin["version_id_recomputed"] is False:
        gates.append(gate("version_id_not_recomputed", f"{season} plays"))
    return plays, pin, gates


def pin_corrections(source, entries: dict) -> tuple[pd.DataFrame, dict]:
    versions = {entry["parents"][-1] for entry in entries.values()}
    if len(versions) != 1:
        raise ValueError(f"Seasons disagree on the last parent: {sorted(versions)}")
    (version,) = versions
    return read_pinned(source, read_manifest(source, CORRECTIONS, version))


# ------------------------------------------------------------------ coverage
def raw_view(plays: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Canonical-named raw columns, read before any fill; plus missing names."""
    found = {
        name: next((c for c in options if c in plays), None)
        for name, options in RAW.items()
    }
    view = pd.DataFrame(
        {name: plays[column].to_numpy() for name, column in found.items() if column}
    )
    for column in ("game_id", "drive_number", "play_number"):
        view[column] = plays[column].to_numpy()
    return view, sorted(name for name, column in found.items() if column is None)


def _number(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce")


def clock_flags(view: pd.DataFrame) -> pd.DataFrame:
    """Per-row clock diagnostics over the full game stream, before any type split."""
    minutes, seconds = _number(view.clock_minutes), _number(view.clock_seconds)
    remaining = minutes * 60 + seconds
    ordered = view.assign(remaining=remaining).sort_values(
        ["game_id", "period", "drive_number", "play_number"], kind="mergesort"
    )
    delta = ordered.groupby(["game_id", "period"], sort=False, dropna=False)[
        "remaining"
    ].diff()
    return pd.DataFrame(
        {
            "minutes_out_of_range": minutes.lt(0) | minutes.gt(15),
            "seconds_out_of_range": seconds.lt(0) | seconds.gt(59),
            "total_over_900": remaining.gt(900),
            "clock_compared": delta.notna(),
            "clock_increase": delta.gt(0),
        },
        index=view.index,
    )


def _rate(count: int, rows: int) -> float | None:
    return round(count / rows, 8) if rows else None


def _label(value) -> str:
    if pd.isna(value):
        return "null"
    if isinstance(value, (float, np.floating)) and float(value).is_integer():
        return str(int(value))
    return str(value)


def coverage(view: pd.DataFrame, flags: pd.DataFrame | None) -> dict:
    rows = len(view)
    fields = [name for name in [*CLOCK, *STATE] if name in view]
    nulls = {name: int(view[name].isna().sum()) for name in fields}
    out = {
        "rows": rows,
        "null": nulls,
        "null_rate": {name: _rate(count, rows) for name, count in nulls.items()},
        "non_numeric": {
            name: int(_number(view[name]).isna().sum()) - nulls[name] for name in fields
        },
    }
    if "period" in view:
        period = _number(view.period)
        out["period_counts"] = {
            _label(k): int(v) for k, v in view.period.value_counts(dropna=False).items()
        }
        out["overtime"] = int(period.gt(4).sum())
    if flags is not None:
        counts = {name: int(flags[name].sum()) for name in flags}
        out["clock"] = {
            **counts,
            "clock_increase_rate": _rate(
                counts["clock_increase"], counts["clock_compared"]
            ),
        }
    return out


def profile_plays(plays: pd.DataFrame) -> dict:
    view, missing = raw_view(plays)
    flags = None if {*CLOCK, "period"} - set(view) else clock_flags(view)
    types = view.play_type.fillna("null") if "play_type" in view else None
    by_type = {}
    if types is not None:
        for kind, group in view.groupby(types, sort=True):
            by_type[str(kind)] = coverage(
                group, None if flags is None else flags.loc[group.index]
            )
    return {
        "missing_columns": missing,
        "all": coverage(view, flags),
        "play_types": by_type,
    }


# ------------------------------------------------------------------ comparisons
def same_cells(left: pd.Series, right: pd.Series) -> np.ndarray:
    """Elementwise equality where two nulls are equal; dtypes are not compared."""
    left_na, right_na = left.isna().to_numpy(), right.isna().to_numpy()
    a, b = left.to_numpy(dtype=object), right.to_numpy(dtype=object)
    same = left_na & right_na
    both = ~left_na & ~right_na
    same[both] = (a[both] == b[both]).astype(bool)
    return same


def frame_differences(left: pd.DataFrame, right: pd.DataFrame, keys: list[str]) -> dict:
    """Rows matched on unique keys, then cell-by-cell; dtype differences are reported."""
    shared = [c for c in left.columns if c in right.columns]
    out = {
        "rows": [len(left), len(right)],
        "only_left_columns": sorted(set(left) - set(right)),
        "only_right_columns": sorted(set(right) - set(left)),
        "dtype_differences": {
            c: [str(left[c].dtype), str(right[c].dtype)]
            for c in shared
            if left[c].dtype != right[c].dtype
        },
        "duplicate_keys": [
            int(left.duplicated(keys).sum()),
            int(right.duplicated(keys).sum()),
        ],
    }
    if any(out["duplicate_keys"]):
        return {**out, "differing_cells": None, "equal": False}
    norm = {k: "int64" for k in keys}
    merged = (
        left[shared]
        .astype(norm)
        .merge(
            right[shared].astype(norm),
            on=keys,
            how="outer",
            suffixes=("_left", "_right"),
            indicator=True,
            sort=True,
        )
    )
    side = merged.pop("_merge")
    for name, label in (
        ("only_left_rows", "left_only"),
        ("only_right_rows", "right_only"),
    ):
        rows = merged.loc[side.eq(label), keys]
        out[name] = {"count": len(rows), "sample": rows.head(10).values.tolist()}
    matched = merged.loc[side.eq("both")]
    cells = {}
    for column in shared:
        if column not in keys:
            same = same_cells(matched[f"{column}_left"], matched[f"{column}_right"])
            if differing := int((~same).sum()):
                cells[column] = differing
    out["differing_cells"] = cells
    out["equal"] = not (
        cells
        or out["only_left_columns"]
        or out["only_right_columns"]
        or out["only_left_rows"]["count"]
        or out["only_right_rows"]["count"]
    )
    return out


def _records(frame: pd.DataFrame) -> list[dict]:
    return frame.astype(object).where(frame.notna(), None).to_dict("records")


def resolve_collision(v1: pd.DataFrame, v2: pd.DataFrame, collision: dict) -> dict:
    """Which provider play the single v1 row is, by play text, yards, PPA and type."""
    game = int(collision["game_id"])
    ids = [str(i) for i in collision["provider_play_ids"]]
    kept = v1.loc[
        v1.game_id.astype(int).eq(game)
        & v1.drive_number.astype(int).eq(int(collision["drive_number"]))
        & v1.play_number.astype(int).eq(int(collision["play_number"]))
    ]
    rows = v2.loc[v2.game_id.astype(int).eq(game) & v2.source_play_id.isin(ids)]
    report = {
        "v1_rows": _records(kept[MATCH]),
        "v2_rows": _records(
            rows[["source_play_id", "drive_number", "play_number", *MATCH]].sort_values(
                "source_play_id"
            )
        ),
        "retained_by_v1": None,
        "dropped_by_v1": None,
    }
    if len(kept) != 1 or len(rows) != len(ids):
        return report
    match = np.ones(len(rows), dtype=bool)
    for column in MATCH:
        reference = pd.Series([kept[column].iloc[0]] * len(rows), dtype=object)
        match &= same_cells(rows[column].reset_index(drop=True), reference)
    if match.sum() == 1:
        retained = rows.source_play_id.to_numpy()[match][0]
        report["retained_by_v1"] = str(retained)
        report["dropped_by_v1"] = sorted(set(ids) - {retained})
    return report


def clock_join(v2: pd.DataFrame, plays: pd.DataFrame) -> dict:
    """Join v2 to Silver plays on exact provider IDs; cardinality and clock coverage."""
    view, _ = raw_view(plays)
    right = pd.DataFrame(
        {
            "season": plays["season"].astype("int64").to_numpy(),
            "game_id": view.game_id.astype("int64"),
            "source_play_id": source_play_ids(view.play_id),
            "source_play_type": view.play_type,
            # A missing column is a recorded stop gate; it joins as all-null here.
            **{name: view.get(name) for name in ("period", *CLOCK)},
        }
    )
    left = v2.astype({"season": "int64", "game_id": "int64"})
    report = {
        "v2_rows": len(left),
        "plays_rows": len(right),
        "v2_duplicate_keys": int(left.duplicated(JOIN_KEY).sum()),
        "plays_duplicate_keys": int(right.duplicated(JOIN_KEY).sum()),
    }
    merged = left.merge(
        right.drop_duplicates(JOIN_KEY), on=JOIN_KEY, how="outer", indicator=True
    )
    side = merged.pop("_merge")
    report["matched"] = int(side.eq("both").sum())
    report["v2_unmatched"] = int(side.eq("left_only").sum())
    report["plays_unmatched"] = int(side.eq("right_only").sum())
    report["plays_unmatched_by_type"] = {
        str(k): int(v)
        for k, v in merged.loc[side.eq("right_only"), "source_play_type"]
        .value_counts()
        .sort_index()
        .items()
    }
    joined = merged.loc[side.eq("both")]
    eligible = joined.loc[scrimmage_play_mask(joined)]
    flags = clock_flags(eligible.reset_index(drop=True))
    clock_null = eligible[CLOCK].isna().any(axis=1)
    report["eligible_scrimmage"] = {
        "rows": len(eligible),
        "clock_null": int(clock_null.sum()),
        "clock_null_rate": _rate(int(clock_null.sum()), len(eligible)),
        "out_of_range": int(
            flags[["minutes_out_of_range", "seconds_out_of_range", "total_over_900"]]
            .any(axis=1)
            .sum()
        ),
        "overtime": int(_number(eligible.period).gt(4).sum()),
    }
    report["one_to_one"] = not (
        report["v2_duplicate_keys"]
        or report["plays_duplicate_keys"]
        or report["v2_unmatched"]
    )
    return report


def validate_v2(frame: pd.DataFrame) -> None:
    """Both v2 contracts; raises before any write."""
    contract = silver_contract("byplay", BYPLAY_V2)
    if missing := sorted(contract.required_columns - set(frame)):
        raise ValueError(f"byplay_v2 lacks contract columns {missing}")
    if frame.duplicated(list(contract.key_columns)).any():
        raise ValueError("byplay_v2 contract key is not unique")
    validate_frame(frame, schema_for("byplay", BYPLAY_V2))


# ------------------------------------------------------------------ run
def load_lineage(root: Path) -> tuple[dict, dict, dict]:
    """Verified 6A root objects, Silver summary entries and pinned v1 refs."""
    refs = screen.silver_refs(root)  # verifies the root manifest and summary hashes
    objects = json.loads(
        screen._verified_file(root, screen.ROOT_MANIFEST).read_bytes()
    )["objects"]
    summary = json.loads(
        screen._verified_file(root, screen.SILVER_SUMMARY).read_bytes()
    )
    config = summary["config"]
    if (
        config.get("corrections_dataset") != CORRECTIONS
        or config.get("nullable_ppa") is not True
    ):
        raise ValueError("6A Silver config differs from corrections plus nullable PPA")
    entries = {
        int(e["season"]): e for e in summary["seasons"] if int(e["season"]) in SEASONS
    }
    return objects, entries, refs


def repository_state() -> dict:
    status = benchmarks._git("status", "--porcelain", "--untracked-files=all")
    return {
        "code_sha": benchmarks._git("rev-parse", "HEAD").decode().strip(),
        "tree_clean": not status.strip(),
        "modules": {
            path: benchmarks._file_sha256(benchmarks.ledger.REPO_ROOT / path)
            for path in MODULES
        },
    }


def lake_form(frame: pd.DataFrame) -> tuple[bytes, pd.DataFrame]:
    """Lake serialization and its decoded frame: what a written dataset would hold."""
    payload = parquet_bytes(frame.to_dict("records"))
    return payload, pd.read_parquet(io.BytesIO(payload))


def mirror_path(dataset: str, content_sha: str) -> str:
    return f"{screen.SILVER_MIRROR}/{dataset}/{content_sha}.parquet"


def run(root: Path, source) -> dict:
    """All checks, then the create-once writes. Returns the evidence payload."""
    source = CachedSource(source)
    code = repository_state()
    objects, entries, refs = load_lineage(root)
    census = {
        int(row["season"]): row for row in json.loads(CENSUS.read_text())["seasons"]
    }
    gates: list[dict] = []
    pins, profiles = {}, {}
    for season in SEASONS:
        plays, pins[season], found = pin_season(
            source, season, entries[season], objects, census[season]
        )
        profiles[season] = profile_plays(plays)
        gates += found
        gates += [
            gate("plays_missing_column", f"{season} {name}")
            for name in profiles[season]["missing_columns"]
        ]
        if season == 2021:
            plays_2021 = plays
    corrections, corrections_pin = pin_corrections(source, entries)
    mirrors = {
        mirror_path(pin["dataset"], pin["content_sha"]): pin
        for pin in [*pins.values(), corrections_pin]
    }
    for path, pin in mirrors.items():
        if (root / path).exists():
            screen._verified_file(root, benchmarks._pin(path, pin["content_sha"]))

    v1 = allplays_to_byplay(
        plays_2021,
        corrections=corrections,
        nullable_ppa=True,
        v1_collision_exceptions=frozenset({COLLISION_GAME}),
    )
    pinned_ref = refs[2021]["byplay"]
    pinned = screen.read_mirrored(root, pinned_ref, 2021)
    v1_bytes, v1 = lake_form(v1)
    reproduction = frame_differences(v1, pinned, SEQUENCE)
    rebuilt_sha = sha256(v1_bytes)
    v2 = allplays_to_byplay(
        plays_2021, corrections=corrections, nullable_ppa=True, play_identity=BYPLAY_V2
    )
    validate_v2(v2)
    v2_bytes, v2 = lake_form(v2)

    shared = [c for c in v1.columns if c in v2.columns]
    outside = frame_differences(
        v1.loc[v1.game_id.astype(int).ne(COLLISION_GAME), shared],
        v2.loc[v2.game_id.astype(int).ne(COLLISION_GAME), shared],
        SEQUENCE,
    )
    (collision,) = census[2021]["sequence_collisions"]
    resolution = resolve_collision(pinned, v2, collision)
    resolution["census_drop_candidates"] = [
        str(row["provider_play_id"])
        for row in census[2021].get("current_sequence_dedup_drop_candidates", [])
    ]
    join = clock_join(v2, plays_2021)

    if not reproduction["equal"]:
        gates.append(gate("v1_not_reproduced", "2021 cell-by-cell"))
    if not outside["equal"]:
        gates.append(gate("v1_v2_differ_outside_collision", "2021"))
    if resolution["retained_by_v1"] is None:
        gates.append(gate("collision_unresolved", str(COLLISION_GAME)))
    if not join["one_to_one"]:
        gates.append(gate("clock_join_not_one_to_one", "2021"))

    # Every check has run; local writes start here.
    storage = benchmarks._local_storage()
    for path, pin in mirrors.items():
        destination = root / path
        if not destination.exists():
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("xb") as stream:
                stream.write(source.read_bytes(pin["uri"]))
        screen._verified_file(root, benchmarks._pin(path, pin["content_sha"]))
    body = {
        "plays": pins[2021],
        "corrections": corrections_pin,
        "code_sha": code["code_sha"],
        "modules": code["modules"],
        "config": {"play_identity": BYPLAY_V2, "nullable_ppa": True},
    }
    identity = f"epa-byplay-v2-2021-{sha256(canonical_json(screen._json(body)))[:12]}"
    child = storage.write(
        key=f"{screen.RUNS}/{identity}/byplay_v2.parquet",
        data=v2_bytes,
    )
    stage = storage.publish_stage(
        stage=STAGE, identity=identity, children=[child], metadata=screen._json(body)
    )
    return screen._json(
        {
            "schema_version": "epa_preview_completion_v1",
            "status": "stopped" if gates else "complete",
            "repository": code,
            "source_manifest": screen.ROOT_MANIFEST,
            "silver_summary": screen.SILVER_SUMMARY,
            "plays": {
                season: {**pin, "mirror": mirror_path("plays", pin["content_sha"])}
                for season, pin in pins.items()
            },
            "corrections": {
                **corrections_pin,
                "mirror": mirror_path(CORRECTIONS, corrections_pin["content_sha"]),
            },
            "coverage": profiles,
            "rebuild_2021": {
                "v1_reproduction": reproduction,
                "v1_bytes": {
                    "rebuilt_sha256": rebuilt_sha,
                    "pinned_sha256": pinned_ref.content_sha,
                    "equal": rebuilt_sha == pinned_ref.content_sha,
                },
                "v2": {
                    "rows": len(v2),
                    "stage_identity": identity,
                    "stage_key": stage.key,
                    "stage_sha256": stage.sha256,
                    "data_key": child.key,
                    "data_sha256": child.sha256,
                },
                "v1_vs_v2_outside_collision": outside,
                "collision": {**collision, **resolution},
            },
            "clock_join": join,
            "stop_gates": gates,
        }
    )


# ------------------------------------------------------------------ report
def _pct(value) -> str:
    return "n/a" if value is None else f"{value:.3%}"


def report(data: dict) -> str:
    repo = data["repository"]
    lines = [
        "# EPA input audit: Preview completion",
        "",
        f"Repository `{repo['code_sha']}` (tree clean: {repo['tree_clean']}). "
        "[JSON evidence](preview-completion.json) holds every count, rates by play type and the full comparison detail. "
        f"Status: **{data['status']}**.",
        "",
        "## Silver plays pins",
        "",
        "| Season | Version | Rows | Content SHA-256 | Schema | Captures | Census URI, rows, SHA |",
        "|---|---|---:|---|---|---:|---|",
    ]
    for season, pin in data["plays"].items():
        c = pin["census"]
        census = ", ".join(
            "yes" if ok else "no"
            for ok in (
                c["uri_matches"],
                c["rows_match"],
                c["sha256_matches_content_sha"] or c["sha256_matches_file"],
            )
        )
        lines.append(
            f"| {season} | `{pin['version_id']}` | {pin['row_count']:,} | `{pin['content_sha'][:16]}…` "
            f"| {pin['schema_version']} | {pin['source_capture_count']} | {census} |"
        )
    pin = data["corrections"]
    lines += [
        "",
        "## Corrections parent",
        "",
        "| Dataset | Version | Rows | Content SHA-256 | Schema |",
        "|---|---|---:|---|---|",
        f"| {CORRECTIONS} | `{pin['version_id']}` | {pin['row_count']:,} | `{pin['content_sha'][:16]}…` | {pin['schema_version']} |",
        "",
        "## Raw clock and state coverage (all rows, before any fill)",
        "",
        "| Season | Plays | Null clock min / sec | Clock out of range | OT plays | Clock increases | Null down | Null distance | Null to goal | Null scores off / def |",
        "|---|---:|---|---:|---:|---|---:|---:|---:|---|",
    ]
    for season, profile in data["coverage"].items():
        group = profile["all"]
        rate = group["null_rate"]
        clock = group.get("clock") or {}
        out = sum(
            clock.get(k, 0)
            for k in ("minutes_out_of_range", "seconds_out_of_range", "total_over_900")
        )
        lines.append(
            f"| {season} | {group['rows']:,} | {_pct(rate.get('clock_minutes'))} / {_pct(rate.get('clock_seconds'))} "
            f"| {out:,} | {group.get('overtime', 0):,} | {clock.get('clock_increase', 0):,} ({_pct(clock.get('clock_increase_rate'))}) "
            f"| {_pct(rate.get('down'))} | {_pct(rate.get('distance'))} | {_pct(rate.get('yards_to_goal'))} "
            f"| {_pct(rate.get('offense_score'))} / {_pct(rate.get('defense_score'))} |"
        )
    rebuild = data["rebuild_2021"]
    rep, outside = rebuild["v1_reproduction"], rebuild["v1_vs_v2_outside_collision"]
    lines += [
        "",
        "Out-of-range counts overlap (minutes outside 0–15, seconds outside 0–59, total above 900). Clock increases are a diagnostic within game and period in play order.",
        "",
        "## 2021 rebuild",
        "",
        "| Comparison | Rows | Rows only left / right | Differing cells | Dtype differences | Equal |",
        "|---|---|---|---|---|---|",
    ]
    for name, diff in (
        ("Rebuilt v1 vs pinned v1", rep),
        ("v1 vs v2 outside the collision game", outside),
    ):
        only = (
            f"{diff['only_left_rows']['count']:,} / {diff['only_right_rows']['count']:,}"
            if "only_left_rows" in diff
            else f"duplicate keys {diff['duplicate_keys']}"
        )
        cells = diff["differing_cells"]
        cells = "n/a" if cells is None else f"{sum(cells.values()):,}"
        lines.append(
            f"| {name} | {diff['rows'][0]:,} / {diff['rows'][1]:,} | {only} "
            f"| {cells} | {len(diff['dtype_differences'])} | {diff['equal']} |"
        )
    v2 = rebuild["v2"]
    lines += [
        "",
        f"Cell equality is the reproduction gate. Byte equality through `lake.parquet_bytes`: {rebuild['v1_bytes']['equal']} (reported only). "
        f"The v2 build ({v2['rows']:,} rows) passed both v2 contracts and is stage `{v2['stage_key']}`.",
        "",
        "## Collision resolution",
        "",
    ]
    col = rebuild["collision"]
    lines += [
        f"Game {col['game_id']}, drive {col['drive_number']}, play {col['play_number']}. "
        f"V1 retains `{col['retained_by_v1']}` and drops `{col['dropped_by_v1']}`. Census drop candidates: `{col['census_drop_candidates']}`.",
        "",
        "| Provider ID | Play type | Yards | PPA | Play text |",
        "|---|---|---:|---:|---|",
        *[
            f"| `{row['source_play_id']}` | {row['play_type']} | {row['yards_gained']} | {row['ppa']} | {row['play_text']} |"
            for row in col["v2_rows"]
        ],
    ]
    join = data["clock_join"]
    eligible = join["eligible_scrimmage"]
    lines += [
        "",
        "## Clock join on (season, game_id, provider ID)",
        "",
        "| v2 rows | Plays rows | Matched | v2 unmatched | Plays unmatched | Duplicate keys v2 / plays | One to one |",
        "|---:|---:|---:|---:|---:|---|---|",
        f"| {join['v2_rows']:,} | {join['plays_rows']:,} | {join['matched']:,} | {join['v2_unmatched']:,} | {join['plays_unmatched']:,} "
        f"| {join['v2_duplicate_keys']} / {join['plays_duplicate_keys']} | {join['one_to_one']} |",
        "",
        f"Eligible scrimmage plays: {eligible['rows']:,}, clock missing on {eligible['clock_null']:,} ({_pct(eligible['clock_null_rate'])}), "
        f"out of range on {eligible['out_of_range']:,}, overtime {eligible['overtime']:,}.",
        "",
        "## Stop gates",
        "",
        *([f"- {g['gate']}: {g['detail']}" for g in data["stop_gates"]] or ["None."]),
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    require_env()
    data = run(lab_root(), preview_source())
    EVIDENCE.mkdir(exist_ok=True)
    payload = json.dumps(data, sort_keys=True, indent=2, allow_nan=False) + "\n"
    (EVIDENCE / "preview-completion.json").write_text(payload)
    (EVIDENCE / "preview-completion.md").write_text(report(data))
    print(
        json.dumps(
            {
                "status": data["status"],
                "stop_gates": data["stop_gates"],
                "stage_key": data["rebuild_2021"]["v2"]["stage_key"],
                "plays": {s: p["content_sha"] for s, p in data["plays"].items()},
                "corrections": data["corrections"]["content_sha"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
