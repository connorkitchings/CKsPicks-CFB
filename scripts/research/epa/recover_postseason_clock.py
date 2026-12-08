"""Recover postseason play clocks from the raw Preview Bronze captures.

In each pinned season exactly one Silver ``plays`` capture (the postseason one)
has every clock null: its raw records hold ``clock`` as dict text that the
Silver builder drops. This script reads that raw capture read-only from Preview,
verifies its object SHA-256 against the lake observation, parses each clock and
writes one create-once table plus receipt per season under
``$CFB_LAB_LOCAL_ROOT/source/clock-recovery/``. Every check runs before the
first write. It then writes the pin and the evidence files in the repository.

Run: ``uv run python -m scripts.research.epa.recover_postseason_clock`` with the
five ``CFB_R2_PREVIEW_*`` variables and ``CFB_LAB_LOCAL_ROOT`` set.
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from cks_picks_cfb.data.history import _capture_from_observation
from cks_picks_cfb.data.lake import read_source_capture
from cks_picks_cfb.epa.clock import (
    CLOCK,
    CLOCK_PIN_PATH,
    KEYS,
    apply_recovered_clock,
    parse_clock_literal,
)
from scripts.research import simple_benchmarks as benchmarks
from scripts.research.epa.input_audit import EVIDENCE, SEASONS
from scripts.research.epa.preview_completion import (
    lab_root,
    preview_source,
    read_manifest,
    require_env,
)

BRONZE_PREFIX = "lake/bronze/provider=cfbd/entity=data_first_plays/"
OUTPUT_DIR = "source/clock-recovery"
SCHEMA = pa.schema(
    [
        ("season", pa.int64()),
        ("game_id", pa.int64()),
        ("play_id", pa.string()),
        ("clock_minutes", pa.int64()),
        ("clock_seconds", pa.int64()),
    ]
)
MODULES = (
    "scripts/research/epa/recover_postseason_clock.py",
    "src/cks_picks_cfb/epa/clock.py",
)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ------------------------------------------------------------------ inputs
def silver_pins() -> dict[int, dict]:
    """Per-season Silver plays pins from the Preview completion evidence."""
    plays = json.loads((EVIDENCE / "preview-completion.json").read_text())["plays"]
    return {season: plays[str(season)] for season in SEASONS}


def read_silver(root: Path, pin: dict) -> pd.DataFrame:
    raw = (root / pin["mirror"]).read_bytes()
    if sha256(raw) != pin["content_sha"]:
        raise ValueError(f"Silver mirror {pin['mirror']} differs from its pin")
    return pd.read_parquet(io.BytesIO(raw))


def null_clock_captures(silver: pd.DataFrame) -> pd.DataFrame:
    """Rows and null-clock rows per capture."""
    null = silver[CLOCK].isna().any(axis=1)
    return (
        pd.DataFrame({"capture": silver["__capture_id"], "null": null})
        .groupby("capture")["null"]
        .agg(rows="size", null="sum")
    )


def find_observations(source, capture_ids: set[str]) -> dict[str, str]:
    """Observation key per capture ID, listed read-only under the Bronze prefix."""
    # ReadOnlySource exposes no listing; list through the same read-only client.
    paginator = source._store.client.get_paginator("list_objects_v2")
    found: dict[str, list[str]] = {cid: [] for cid in capture_ids}
    for page in paginator.paginate(Bucket=source._store.bucket, Prefix=BRONZE_PREFIX):
        for item in page.get("Contents", []):
            key = item["Key"]
            name = key.rsplit("/", 1)[-1].removesuffix(".json")
            if "/observations/" in key and name in found:
                found[name].append(key)
    if bad := {cid: keys for cid, keys in found.items() if len(keys) != 1}:
        raise LookupError(f"Captures without exactly one observation: {bad}")
    return {cid: keys[0] for cid, keys in found.items()}


def read_capture(source, key: str, capture_id: str, season: int):
    """Raw capture frame (object SHA verified) and its observation."""
    observation = json.loads(source.read_bytes(key))
    capture = _capture_from_observation(observation)
    expected_uri = key.split("/observations/")[0] + "/data.parquet"
    parameters = capture.request.get("parameters", {})
    if (
        capture.capture_id != capture_id
        or capture.uri != expected_uri
        or parameters.get("year") != season
        or parameters.get("season_type") != "postseason"
    ):
        raise ValueError(f"Observation {key} does not match {season} postseason")
    frame = read_source_capture(source, capture)  # verifies object_sha
    if len(frame) != capture.row_count:
        raise ValueError(f"{capture_id} row count differs from its observation")
    return frame, {
        "capture_id": capture_id,
        "observation_key": key,
        "uri": capture.uri,
        "object_sha256": capture.object_sha,
        "content_sha": capture.content_sha,
        "row_count": capture.row_count,
        "request": capture.request,
        "captured_at": observation["captured_at"],
    }


# ------------------------------------------------------------------ recovery
def recover(raw: pd.DataFrame, season: int) -> tuple[pd.DataFrame, dict]:
    """Parsed clock per raw play; null and unparseable clocks stay null."""
    counts = {"raw_clock_null": 0, "parse_failures": 0}
    failures: list[str] = []
    minutes, seconds = [], []
    texts = raw["clock"] if "clock" in raw else pd.Series([None] * len(raw))
    for text in texts:
        value = (None, None)
        if text is None or (isinstance(text, float) and pd.isna(text)):
            counts["raw_clock_null"] += 1
        else:
            try:
                value = parse_clock_literal(text)
            except ValueError:
                counts["parse_failures"] += 1
                failures.append(str(text)[:80])
        minutes.append(value[0])
        seconds.append(value[1])
    table = pd.DataFrame(
        {
            "season": season,
            "game_id": raw["gameId"].astype("int64").to_numpy(),
            "play_id": raw["id"].astype(str).to_numpy(),
            "clock_minutes": pd.array(minutes, dtype="Int64"),
            "clock_seconds": pd.array(seconds, dtype="Int64"),
        }
    )
    if table.duplicated(KEYS).any():
        raise ValueError(f"{season} raw capture has duplicate play keys")
    table = table.sort_values(KEYS, kind="stable").reset_index(drop=True)
    present = table["clock_minutes"].notna()
    m = table.loc[present, "clock_minutes"]
    s = table.loc[present, "clock_seconds"]
    out_of_range = {
        "minutes_outside_0_15": int((~m.between(0, 15)).sum()),
        "seconds_outside_0_59": int((~s.between(0, 59)).sum()),
        "total_over_900": int((m * 60 + s > 900).sum()),
    }
    out_of_range["rows"] = int(
        ((~m.between(0, 15)) | (~s.between(0, 59)) | (m * 60 + s > 900)).sum()
    )
    stats = {
        "clock_column_present": "clock" in raw,
        "rows": len(table),
        "recovered": int(present.sum()),
        "still_null": int((~present).sum()),
        **counts,
        "parse_failure_examples": sorted(set(failures))[:5],
        "out_of_range": out_of_range,
    }
    return table, stats


def join_coverage(silver: pd.DataFrame, table: pd.DataFrame, capture_id: str) -> dict:
    keys = silver[KEYS].assign(
        play_id=silver["play_id"].astype(str),
        _capture=silver["__capture_id"].to_numpy(),
    )
    merged = keys.merge(table[KEYS], on=KEYS, how="outer", indicator=True)
    both = merged["_merge"].eq("both")
    in_capture = merged["_capture"].eq(capture_id)
    filled = apply_recovered_clock(silver, table)  # raises on any conflict
    return {
        "one_to_one": not keys.duplicated(KEYS).any(),
        "matched": int(both.sum()),
        "matched_outside_capture": int((both & ~in_capture).sum()),
        "recovered_unmatched": int(merged["_merge"].eq("right_only").sum()),
        "silver_capture_rows": int(in_capture.sum()),
        "silver_capture_unmatched": int((in_capture & ~both).sum()),
        "after_fill": {
            "clock_source": {
                str(k): int(v)
                for k, v in filled["clock_source"]
                .value_counts(dropna=False)
                .sort_index()
                .items()
            },
            "still_null": int(filled["clock_minutes"].isna().sum()),
        },
    }


def season_recovery(root: Path, source, season: int, pin: dict) -> dict:
    silver = read_silver(root, pin)
    manifest = read_manifest(source, "plays", pin["version_id"])
    per_capture = null_clock_captures(silver)
    all_null = per_capture[per_capture["null"] == per_capture["rows"]]
    if len(all_null) != 1:
        raise ValueError(f"{season}: {len(all_null)} all-null-clock captures, not 1")
    capture_id = str(all_null.index[0])
    if capture_id not in manifest["source_capture_ids"]:
        raise ValueError(f"{season}: {capture_id} is not a parent of the plays pin")
    (key,) = find_observations(source, {capture_id}).values()
    raw, capture = read_capture(source, key, capture_id, season)
    table, stats = recover(raw, season)
    others = per_capture.drop(index=capture_id)
    gates = []
    if not stats["clock_column_present"] or stats["raw_clock_null"]:
        gates.append(
            f"{season}: provider gap, raw clock null on {stats['still_null']} rows"
        )
    if stats["parse_failures"]:
        gates.append(f"{season}: {stats['parse_failures']} unparseable raw clocks")
    return {
        "table": table,
        "silver_plays": {
            k: pin[k]
            for k in ("version_id", "uri", "content_sha", "mirror", "row_count")
        },
        "capture": capture,
        "stats": stats,
        "join": join_coverage(silver, table, capture_id),
        "regular_captures": {
            "captures": len(others),
            "rows": int(others["rows"].sum()),
            "null_clock_rows": int(others["null"].sum()),
        },
        "gates": gates,
    }


# ------------------------------------------------------------------ writes
def table_bytes(table: pd.DataFrame) -> bytes:
    sink = io.BytesIO()
    pq.write_table(
        pa.Table.from_pandas(table, schema=SCHEMA, preserve_index=False),
        sink,
        compression="snappy",
    )
    return sink.getvalue()


def create_once(path: Path, data: bytes) -> None:
    """Write new bytes; accept identical existing bytes; refuse anything else."""
    if path.exists():
        if path.read_bytes() != data:
            raise SystemExit(f"Refusing to overwrite {path.name}: bytes differ")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)


def write_receipt(path: Path, recovery: dict, code: dict) -> bytes:
    """Create-once receipt; an existing one is reused when its recovery body matches.

    The code section differs between commits, so a rerun from a later commit
    keeps the receipt of the run that created the table.
    """
    if path.exists():
        existing = path.read_bytes()
        if json.loads(existing)["recovery"] != recovery:
            raise SystemExit(f"Refusing to overwrite {path.name}: recovery differs")
        return existing
    data = _json({"recovery": recovery, "code": code}).encode()
    create_once(path, data)
    return data


def _json(value) -> str:
    return json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n"


def repository_state() -> dict:
    return {
        "code_sha": benchmarks._git("rev-parse", "HEAD").decode().strip(),
        "tree_clean": not benchmarks._git(
            "status", "--porcelain", "--untracked-files=all"
        ).strip(),
        "modules": {
            path: benchmarks._file_sha256(benchmarks.ledger.REPO_ROOT / path)
            for path in MODULES
        },
    }


def run(root: Path, source) -> tuple[dict, dict]:
    code = repository_state()
    results = {
        season: season_recovery(root, source, season, pin)
        for season, pin in silver_pins().items()
    }
    # Every check has run; local writes start here.
    pin_seasons, evidence = {}, {}
    for season, result in results.items():
        capture_id = result["capture"]["capture_id"]
        relative = f"{OUTPUT_DIR}/{season}-{capture_id}.parquet"
        data = table_bytes(result.pop("table"))
        create_once(root / relative, data)
        output = {
            "path": relative,
            "sha256": sha256(data),
            "rows": result["stats"]["rows"],
            "recovered": result["stats"]["recovered"],
            "still_null": result["stats"]["still_null"],
        }
        receipt_path = relative.removesuffix(".parquet") + ".receipt.json"
        recovery = {
            "season": season,
            "silver_plays": result["silver_plays"],
            "capture": result["capture"],
            "output": output,
            "stats": result["stats"],
            "join": result["join"],
        }
        receipt = write_receipt(root / receipt_path, recovery, code)
        pin_seasons[str(season)] = {
            "silver_plays": result["silver_plays"],
            "capture": {
                k: result["capture"][k]
                for k in (
                    "capture_id",
                    "observation_key",
                    "uri",
                    "object_sha256",
                    "row_count",
                )
            },
            "output": output,
            "receipt": {"path": receipt_path, "sha256": sha256(receipt)},
        }
        evidence[str(season)] = {
            **recovery,
            "regular_captures": result["regular_captures"],
        }
    gates = [g for r in results.values() for g in r["gates"]]
    pin = {
        "schema_version": "epa_postseason_clock_recovery_v1",
        "lab_root_env": "CFB_LAB_LOCAL_ROOT",
        "keys": KEYS,
        "columns": {f.name: str(f.type) for f in SCHEMA},
        "seasons": pin_seasons,
    }
    data = {
        "schema_version": "epa_postseason_clock_recovery_evidence_v1",
        "status": "stop_gate" if gates else "recovered",
        "stop_gates": gates,
        "repository": code,
        "seasons": evidence,
    }
    return pin, data


# ------------------------------------------------------------------ report
def report(data: dict) -> str:
    code = data["repository"]
    lines = [
        "# Postseason clock recovery",
        "",
        "Silver `plays` lost every clock in the postseason capture of each mirrored season: the raw CFBD records stored `clock` as dict text (`\"{'minutes': 7, 'seconds': 0}\"`), which the Silver builder drops. "
        "The clocks below were parsed from the raw Preview Bronze captures (read-only, object SHA-256 verified against the lake observation) with `ast.literal_eval`, accepting only a dict with exactly integer `minutes` and `seconds`. "
        "They are provider values, not imputations. Tables are pinned in `conf/research/epa/postseason_clock_recovery.json` and load with `cks_picks_cfb.epa.clock.load_recovered_clock(season)`.",
        "",
        f"Status: **{data['status']}**. Stop gates: {', '.join(data['stop_gates']) or 'none'}. "
        f"Code `{code['code_sha'][:8]}`, tree clean: {code['tree_clean']}.",
        "",
        "## Recovery",
        "",
        "| Season | Capture | Rows | Recovered | Still null | Raw null | Parse failures | Out of range (min / sec / >900) |",
        "|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for season, entry in data["seasons"].items():
        st, oor = entry["stats"], entry["stats"]["out_of_range"]
        lines.append(
            f"| {season} | `{entry['capture']['capture_id']}` | {st['rows']:,} | {st['recovered']:,} | {st['still_null']:,} "
            f"| {st['raw_clock_null']:,} | {st['parse_failures']:,} "
            f"| {oor['rows']} ({oor['minutes_outside_0_15']} / {oor['seconds_outside_0_59']} / {oor['total_over_900']}) |"
        )
    lines += [
        "",
        "## Join to Silver plays on (season, game_id, play_id)",
        "",
        "| Season | Matched | Recovered unmatched | Silver capture rows | Silver capture unmatched | Matched outside capture | Silver null clocks after fill | Sources after fill |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for season, entry in data["seasons"].items():
        j = entry["join"]
        sources = ", ".join(
            f"{k} {v:,}" for k, v in j["after_fill"]["clock_source"].items()
        )
        lines.append(
            f"| {season} | {j['matched']:,} | {j['recovered_unmatched']:,} | {j['silver_capture_rows']:,} "
            f"| {j['silver_capture_unmatched']:,} | {j['matched_outside_capture']:,} | {j['after_fill']['still_null']:,} | {sources} |"
        )
    lines += [
        "",
        "## Regular-season captures",
        "",
        "| Season | Captures | Rows | Null-clock rows |",
        "|---|---:|---:|---:|",
    ]
    for season, entry in data["seasons"].items():
        r = entry["regular_captures"]
        lines.append(
            f"| {season} | {r['captures']} | {r['rows']:,} | {r['null_clock_rows']:,} |"
        )
    lines += [
        "",
        "## Inputs and outputs",
        "",
        "| Season | Silver plays version | Raw capture object | Object SHA-256 | Output (under the lab root) | Output SHA-256 |",
        "|---|---|---|---|---|---|",
    ]
    for season, entry in data["seasons"].items():
        c, o = entry["capture"], entry["output"]
        lines.append(
            f"| {season} | `{entry['silver_plays']['version_id']}` | `{c['uri']}` | `{c['object_sha256']}` | `{o['path']}` | `{o['sha256']}` |"
        )
    lines += [
        "",
        "Reproduce with `uv run python -m scripts.research.epa.recover_postseason_clock` (needs the five `CFB_R2_PREVIEW_*` variables and `CFB_LAB_LOCAL_ROOT`). Outputs are create-once: a rerun accepts identical bytes and refuses different ones.",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    require_env()
    pin, data = run(lab_root(), preview_source())
    Path(CLOCK_PIN_PATH).write_text(_json(pin))
    (EVIDENCE / "clock-recovery.json").write_text(_json(data))
    (EVIDENCE / "clock-recovery.md").write_text(report(data))
    print(
        json.dumps(
            {
                "status": data["status"],
                "stop_gates": data["stop_gates"],
                "outputs": {s: p["output"] for s, p in pin["seasons"].items()},
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
