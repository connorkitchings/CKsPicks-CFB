#!/usr/bin/env python3
"""Independent, stdlib-only verifier for a legacy forecast export directory.

Deliberately imports nothing from this project (and no database driver) so it can run
against bytes restored from R2 by anyone with a plain Python 3. It re-derives, from the
Postgres text-format COPY blobs alone, the counts the export recorded in its metadata
blob, and checks digests, sizes, row counts and the commit marker. It prints counts and
digests only, never row values.

Usage: python scripts/ops/verify_legacy_forecast_archive.py EXPORT_DIR [--report-out PATH]

Exit status: 0 when every check passes, 1 on any mismatch, 2 when the directory cannot be
read as an export at all.

Point forecasts (mean) and uncertainty estimates (standard deviation) are reported as
separate presence counts per run group: a run with predicted_spread but no
predicted_spread_std_dev has its point forecast, only its uncertainty is missing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

MANIFEST_SCHEMA = "legacy_forecast_manifest_v1"
METADATA_SCHEMA = "legacy_forecast_metadata_v1"
TABLES = ("prediction_runs", "games", "predictions")
PRESENCE_FIELDS = (
    "predicted_spread",
    "predicted_total",
    "predicted_spread_std_dev",
    "predicted_total_std_dev",
)
_SIMPLE = {"b": 8, "f": 12, "n": 10, "r": 13, "t": 9, "v": 11}
_DIGEST = re.compile(r"[0-9a-f]{64}")


class UnreadableError(Exception):
    """The directory is not a readable export (structure, not content, is wrong)."""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def unescape(field: bytes) -> str:
    out = bytearray()
    i = 0
    while i < len(field):
        byte = field[i]
        i += 1
        if byte != 0x5C:
            out.append(byte)
            continue
        if i >= len(field):
            raise UnreadableError("COPY field ends with a lone backslash")
        ch = chr(field[i])
        if ch in _SIMPLE:
            out.append(_SIMPLE[ch])
            i += 1
        elif ch in "01234567":
            digits = re.match(rb"[0-7]{1,3}", field[i:]).group()
            out.append(int(digits, 8) & 0xFF)
            i += len(digits)
        elif ch == "x" and re.match(rb"[0-9A-Fa-f]", field[i + 1 : i + 2]):
            digits = re.match(rb"[0-9A-Fa-f]{1,2}", field[i + 1 :]).group()
            out.append(int(digits, 16))
            i += 1 + len(digits)
        else:
            out.append(field[i])
            i += 1
    return out.decode("utf-8")


def parse_copy(blob: bytes, columns: list[str]) -> list[dict[str, str | None]]:
    if blob and not blob.endswith(b"\n"):
        raise UnreadableError("COPY blob does not end with a newline")
    rows = []
    for line in blob.split(b"\n")[:-1]:
        fields = line.split(b"\t")
        if len(fields) != len(columns):
            raise UnreadableError("COPY row has an unexpected column count")
        rows.append(
            dict(zip(columns, (None if f == b"\\N" else unescape(f) for f in fields)))
        )
    return rows


def read_export(export_dir: Path, problems: list[str]) -> tuple[dict, dict, dict]:
    """Return (manifest, metadata, parsed tables); append content mismatches."""
    try:
        manifest_bytes = (export_dir / "manifest.json").read_bytes()
        marker = (export_dir / "manifest.json.sha256").read_bytes()
        manifest = json.loads(manifest_bytes)
        entries = {t: manifest["tables"][t] for t in TABLES}
        meta_entry = manifest["metadata"]
    except (OSError, ValueError, KeyError, TypeError) as err:
        raise UnreadableError(
            f"manifest or marker unreadable: {type(err).__name__}"
        ) from err
    expected_marker = f"{sha256(manifest_bytes)}  manifest.json\n".encode("ascii")
    if marker != expected_marker:
        problems.append("commit marker differs from sha256(manifest.json)")
    if manifest.get("schema") != MANIFEST_SCHEMA:
        problems.append("manifest has an unexpected schema")

    def blob(item: dict, label: str) -> bytes | None:
        digest = item.get("sha256", "")
        if not _DIGEST.fullmatch(digest):
            problems.append(f"{label}: manifest digest malformed")
            return None
        try:
            data = (export_dir / "blobs" / "sha256" / digest).read_bytes()
        except OSError:
            problems.append(f"{label}: blob missing")
            return None
        if len(data) != item.get("size_bytes"):
            problems.append(f"{label}: size differs from manifest")
        if sha256(data) != digest:
            problems.append(f"{label}: digest differs from manifest")
        return data

    meta_bytes = blob(meta_entry, "metadata")
    if meta_bytes is None:
        raise UnreadableError("metadata blob missing")
    try:
        metadata = json.loads(meta_bytes)
    except ValueError as err:
        raise UnreadableError("metadata blob is not JSON") from err
    if metadata.get("schema") != METADATA_SCHEMA:
        problems.append("metadata has an unexpected schema")
    tables = {}
    for table, entry in entries.items():
        data = blob(entry, table)
        if data is None:
            raise UnreadableError(f"{table} blob missing")
        rows = parse_copy(data, entry["columns"])
        if len(rows) != entry.get("row_count"):
            problems.append(f"{table}: row count differs from manifest")
        if len(rows) != metadata.get("counts", {}).get("physical_rows", {}).get(table):
            problems.append(f"{table}: row count differs from metadata")
        tables[table] = rows
    return manifest, metadata, tables


def recompute(tables: dict) -> dict:
    """Counts derived from the COPY text alone (the four independent counts + presence)."""
    runs = {r["run_id"]: r for r in tables["prediction_runs"]}
    per_run = defaultdict(lambda: [0, 0, 0])  # rows, spread targets, total targets
    games_by_group, games_by_model, games_by_season = {}, {}, {}
    presence = {}
    for p in tables["predictions"]:
        counts = per_run[p["run_id"]]
        counts[0] += 1
        counts[1] += p["predicted_spread"] is not None and (
            p["predicted_spread_std_dev"] is not None
        )
        counts[2] += p["predicted_total"] is not None and (
            p["predicted_total_std_dev"] is not None
        )
        run = runs.get(p["run_id"])
        if run is None:
            continue
        group = (run["model_id"], int(run["season"]))
        for index, key in (
            (games_by_group, group),
            (games_by_model, run["model_id"]),
            (games_by_season, int(run["season"])),
        ):
            index.setdefault(key, set()).add(p["game_id"])
        entry = presence.setdefault(group, dict.fromkeys(("rows", *PRESENCE_FIELDS), 0))
        entry["rows"] += 1
        for field in PRESENCE_FIELDS:
            entry[field] += p[field] is not None
    forecast_runs = [
        {
            "run_id": rid,
            "season": int(r["season"]),
            "model_id": r["model_id"],
            "system_name": r["system_name"],
            "evidence_class": r["evidence_class"],
            "state": r["state"],
            "rows": per_run[rid][0],
            "spread_targets": per_run[rid][1],
            "total_targets": per_run[rid][2],
        }
        for rid, r in sorted(runs.items())
    ]
    groups = {}
    for run in forecast_runs:
        key = (run["model_id"], run["season"])
        g = groups.setdefault(
            key,
            {
                "model_id": key[0],
                "season": key[1],
                "unique_games": len(games_by_group.get(key, ())),
                "runs": 0,
                "rows": 0,
                "spread_targets": 0,
                "total_targets": 0,
            },
        )
        g["runs"] += 1
        for field in ("rows", "spread_targets", "total_targets"):
            g[field] += run[field]
    return {
        "physical_rows": {t: len(rows) for t, rows in tables.items()},
        "forecast_runs": forecast_runs,
        "run_groups": groups,
        "total_distinct": len({p["game_id"] for p in tables["predictions"]}),
        "by_model": {k: len(v) for k, v in games_by_model.items()},
        "by_season": {k: len(v) for k, v in games_by_season.items()},
        "presence": presence,
    }


def compare(recorded: dict, found: dict, problems: list[str]) -> None:
    if recorded.get("physical_rows") != found["physical_rows"]:
        problems.append("physical row counts differ from metadata")
    if recorded.get("forecast_runs") != found["forecast_runs"]:
        problems.append("forecast runs (identity or targets) differ from metadata")
    rec_groups = {
        (g["model_id"], g["season"]): g for g in recorded.get("run_groups", [])
    }
    if rec_groups != found["run_groups"]:
        problems.append("run-group counts differ from metadata")
    unique = recorded.get("unique_games", {})
    if unique.get("total_distinct") != found["total_distinct"]:
        problems.append("total distinct games differs from metadata")
    if {r["model_id"]: r["unique_games"] for r in unique.get("by_model", [])} != found[
        "by_model"
    ]:
        problems.append("unique games by model differ from metadata")
    if {r["season"]: r["unique_games"] for r in unique.get("by_season", [])} != found[
        "by_season"
    ]:
        problems.append("unique games by season differ from metadata")


def presence_report(found: dict) -> list[dict]:
    out = []
    for (model, season), p in sorted(
        found["presence"].items(), key=lambda kv: (kv[0][0] or "", kv[0][1])
    ):
        out.append(
            {
                "model_id": model,
                "season": season,
                "rows": p["rows"],
                "point_forecast_presence": {
                    "predicted_spread": p["predicted_spread"],
                    "predicted_total": p["predicted_total"],
                },
                "uncertainty_presence": {
                    "predicted_spread_std_dev": p["predicted_spread_std_dev"],
                    "predicted_total_std_dev": p["predicted_total_std_dev"],
                },
            }
        )
    return out


def verify(export_dir: Path) -> tuple[dict, int]:
    problems: list[str] = []
    try:
        manifest, metadata, tables = read_export(export_dir, problems)
    except UnreadableError as err:
        return {"ok": False, "problems": [*problems, str(err)]}, 2
    found = recompute(tables)
    compare(metadata.get("counts", {}), found, problems)
    report = {
        "ok": not problems,
        "export_id": manifest.get("export_id"),
        "manifest_sha256": sha256((export_dir / "manifest.json").read_bytes()),
        "digests": {
            **{t: manifest["tables"][t]["sha256"] for t in TABLES},
            "metadata": manifest["metadata"]["sha256"],
        },
        "physical_rows": found["physical_rows"],
        "forecast_runs": len(found["forecast_runs"]),
        "total_distinct_games": found["total_distinct"],
        "run_groups": [
            g
            for _, g in sorted(
                found["run_groups"].items(), key=lambda kv: (kv[0][0] or "", kv[0][1])
            )
        ],
        "presence_by_run_group": presence_report(found),
        "problems": problems,
    }
    return report, (0 if not problems else 1)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("export_dir", type=Path)
    parser.add_argument("--report-out", type=Path, default=None)
    args = parser.parse_args(argv)
    report, status = verify(args.export_dir)
    text = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.report_out is not None:
        args.report_out.parent.mkdir(parents=True, exist_ok=True)
        args.report_out.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
