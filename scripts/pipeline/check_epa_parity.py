#!/usr/bin/env python3
"""Parity proof of the EPA migration: a prepared ``resume_v2`` candidate against
the active ``resume_v1`` Preview release (the certified final close).

    uv run python -m scripts.pipeline.check_epa_parity \\
        --candidate-dir artifacts/season/2026/epa-candidate/<run id> --report <path>

Run before the candidate is released to Preview; ``DATABASE_URL`` is the Preview
database, used read-only. It fails closed unless:

* the active release is ``resume_v1`` and was built from the manifest the
  candidate's revision names in ``derived_from``;
* every table both sets carry holds the same rows on the same keys, exact for text
  and integers and within 1e-9 for floats. As in ``check_release_parity`` (whose
  row comparison this reuses), run ids, hashes, ``source_ref``, manifest
  hashes/URIs and audit stamps never count as differences;
* the PPA rows (``projection_common.PPA_ROWS``) are absent from the candidate and
  its ``team_game_stats`` EPA columns are NULL;
* ``matchup_data_publications.row_counts`` matches the candidate's own rows;
* ``team_game_epa`` and ``team_epa_snapshots`` are new and non-empty;
* the measurement outputs are unchanged. ``measurement_identity`` hashes the
  revision manifest SHA, which necessarily differs, so the candidate's outputs are
  re-identified under the base revision and compared with the active release's.

The report holds only table names, counts, keys and column names.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from cks_picks_cfb.season.projection_charts import PPA_GAME_COLUMNS
from cks_picks_cfb.season.projection_common import (
    EPA_TABLES,
    PPA_ROWS,
    PROJECTION_SETS,
    measurement_identity,
)
from scripts.pipeline.check_release_parity import (
    Tables,
    compare_rows,
    load_candidate,
    read_active_preview,
)

BASE_SET, CANDIDATE_SET = "resume_v1", "resume_v2"


def compare_epa_release(
    base: Tables,
    candidate: Tables,
    *,
    base_revision_sha: str,
    output_shas: dict[str, str],
) -> dict[str, Any]:
    """Pure parity decision. ``output_shas`` are the candidate run's output SHA-256s."""
    failures = [
        f"{name} is not exactly {projection_set}: differs in "
        f"{sorted(set(tables) ^ set(PROJECTION_SETS[projection_set]))}"
        for name, tables, projection_set in (
            ("active release", base, BASE_SET),
            ("candidate", candidate, CANDIDATE_SET),
        )
        if set(tables) != set(PROJECTION_SETS[projection_set])
    ]
    report: dict[str, Any] = {
        "passed": False,
        "failures": failures,
        "rows_compared": {},
        "ppa_rows_removed": {},
        "new_rows": {},
    }
    if failures:
        return report

    for table in sorted(set(base) & set(candidate)):
        old, new = base[table], candidate[table]
        ignore: frozenset[str] = frozenset()
        if table in PPA_ROWS:
            column, ids = PPA_ROWS[table]
            kept = [row for row in old if row[column] not in ids]
            report["ppa_rows_removed"][table] = len(old) - len(kept)
            if present := sum(row[column] in ids for row in new):
                failures.append(f"{table}: candidate carries {present} PPA rows")
            old, new = kept, [row for row in new if row[column] not in ids]
        elif table == "team_game_stats":
            ignore = frozenset(PPA_GAME_COLUMNS)
            if any(row.get(c) is not None for row in new for c in ignore):
                failures.append(f"{table}: candidate EPA columns are not NULL")
        elif table == "matchup_data_publications":
            ignore = frozenset({"row_counts"})
            if any(
                count != len(candidate.get(name, []))
                for row in new
                for name, count in row["row_counts"].items()
            ):
                failures.append(f"{table}: row_counts differ from the candidate rows")
        report["rows_compared"][table] = len(old)
        failures += compare_rows(table, old, new, ignore=ignore)

    for table in EPA_TABLES:
        report["new_rows"][table] = len(candidate[table])
        if not candidate[table]:
            failures.append(f"{table}: candidate has no rows")

    expected = measurement_identity(
        revision_sha=base_revision_sha, output_shas=output_shas
    )
    held = {r["measurement_manifest_sha256"] for r in base["matchup_data_publications"]}
    if held != {expected}:
        failures.append("measurement outputs differ from the active release's")
    report["passed"] = not failures
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--candidate-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)
    url = os.environ.get("DATABASE_URL")
    if not url:
        print("DATABASE_URL is required (Preview database, read-only use)")
        return 2

    def read(name: str) -> dict:
        return json.loads((args.candidate_dir / name).read_text())

    derived_from = read("revision-manifest.json").get("derived_from")
    if not derived_from:
        print("candidate revision has no derived_from; it is not an EPA candidate")
        return 2
    output_shas = {
        name: ref["sha256"]
        for name, ref in read("run-manifest.json")["output_refs"].items()
    }
    import psycopg

    with psycopg.connect(url) as conn:
        conn.read_only = True
        active = conn.execute(
            "SELECT revision_manifest_sha256 FROM season_releases "
            "WHERE environment = 'preview' AND status = 'active' "
            "ORDER BY season DESC LIMIT 1"
        ).fetchone()
        base = read_active_preview(conn)
    report = compare_epa_release(
        base,
        load_candidate(args.candidate_dir),
        base_revision_sha=derived_from["sha256"],
        output_shas=output_shas,
    )
    if active[0] != derived_from["sha256"]:
        report["passed"] = False
        report["failures"].insert(
            0, "active release was not built from the candidate's derived_from manifest"
        )
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2, sort_keys=True))
    print(f"epa parity {'PASS' if report['passed'] else 'FAIL'}")
    for failure in report["failures"][:50]:
        print(f"  {failure}")
    if len(report["failures"]) > 50:
        print(f"  ... {len(report['failures']) - 50} more in the report")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
