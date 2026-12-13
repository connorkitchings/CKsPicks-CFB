"""The Week 3 readback candidates pass the real gates (no database needed)."""

from __future__ import annotations

import json

import pandas as pd
import pytest

from cks_picks_cfb.charts.adjusted_epa import build_team_adjusted_epa
from cks_picks_cfb.season import projection_charts, release
from cks_picks_cfb.season import verification as v
from cks_picks_cfb.season.manifest import canonical, sha
from tests.season_candidates import payload_for
from tests.season_candidates_week3 import candidate_week3, payload_week3
from tests.test_season_verification import TEAMS, synthetic_payload

WITHOUT_PER_POSSESSION = ("ppp", "epa_per_play")
CANDIDATES = {
    "ppa": ("w3-ppa", {}),
    "ppa-without-per-possession": (
        "w3-ppa",
        {"possession_metrics": WITHOUT_PER_POSSESSION},
    ),
    "epa-successor": ("w3-epa", {"projection_set": "resume_v2"}),
}


def test_week_2_fixtures_are_unchanged():
    assert sha(canonical(payload_for("r1"))) == (
        "f43c2292cab8c97e72945c4d407a70c4d0f0a1b1439c968531152bc1e6e6ad09"
    )
    assert sha(canonical(synthetic_payload())) == (
        "5e7b3f18be929b34fbe60a30cead7ed9b19235df23bf823bca6db7b5e18f4614"
    )


@pytest.mark.parametrize("name", CANDIDATES)
def test_week_3_candidate_passes_every_check(name):
    label, options = CANDIDATES[name]
    sealed = candidate_week3(label, **options)
    manifest, report, payload = (
        json.loads(sealed[part])
        for part in ("manifest_raw", "verification_raw", "projection_raw")
    )

    checks = v.derive_checks(payload, manifest)

    assert {n: c["observed"] for n, c in checks.items() if not c["passed"]} == {}
    assert report["state"] == "passed"
    release.validate_candidate(
        manifest,
        report,
        payload,
        revision_raw=sealed["revision_raw"],
        projection_set=options.get("projection_set", "resume_v1"),
    )


def test_week_3_adjusted_rows_equal_a_fresh_rebuild():
    payload = payload_week3("w3-ppa")

    rebuilt = build_team_adjusted_epa(
        payload["team_game_stats"], set(TEAMS), season=2026, active_week=3
    )

    rows = payload["team_adjusted_epa"]
    assert rows == projection_charts._rows("team_adjusted_epa", pd.DataFrame(rebuilt))
    assert len(rows) == 8
    assert all(row["adjusted_epa_per_play"] is not None for row in rows)


def test_week_3_variant_lacks_only_the_per_possession_metric():
    payload = payload_week3("w3-ppa", possession_metrics=WITHOUT_PER_POSSESSION)

    rows = payload["team_possession_stats"]

    assert {row["metric"] for row in rows} == set(WITHOUT_PER_POSSESSION)
    per_play = [row["value"] for row in rows if row["metric"] == "epa_per_play"]
    assert len(per_play) == len(TEAMS) and None not in per_play
