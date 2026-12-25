#!/usr/bin/env python3
"""Production entry point of the outcome manifest load (see ``history_outcomes_load.py``).

``DATABASE_URL`` must be the ``cks_prod_pipeline`` URL of the pinned Production target.
The database must pass ``check_history_state`` (ownership, fingerprint, views, grants and
privileges, no web-role access), show the pinned active release and the serving and
activation digest committed at the Track L G3 load. There is no owner or migration path.
Receipts are named ``production-*``.
"""

from __future__ import annotations

import dataclasses
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.append(str(Path(__file__).resolve().parent))  # sibling scripts

# ruff: noqa: E402 -- the loader checks the credential scope before any other import
import history_outcomes_load as loader

from cks_picks_cfb.db import production_history as guard

TRACK_L_G3 = loader.ROOT / "docs/plans/2026-12-23/evidence/track-l-g3"
ACTIVE_RELEASE = "production-season-2026-85c47f754f2351405181a679"


def pinned() -> loader.Expected:
    receipt = loader._read_json(TRACK_L_G3 / "preflight-pipeline-before-migration.json")
    return dataclasses.replace(
        loader.pinned(receipt["serving_digest"]), active_release=ACTIVE_RELEASE
    )


def check_schema(conn: Any, expected: loader.Expected) -> dict[str, Any]:
    guard.check_history_state(conn)
    release = guard.active_production_release(conn)
    loader.require(
        release == expected.active_release,
        "active Production release differs from the expected one",
    )
    return {"active_release": release}


TARGET = loader.Target(
    name="Production",
    role=guard.PIPELINE_ROLE,
    prefix="production-",
    check_url=lambda url, environ: guard.check_production_url(url, environ),
    check_schema=check_schema,
)


def main(argv: list[str] | None = None, expected: loader.Expected | None = None) -> int:
    return loader.main(TARGET, argv, (lambda: expected) if expected else pinned)


if __name__ == "__main__":
    sys.exit(main())
