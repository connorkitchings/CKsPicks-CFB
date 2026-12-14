"""Local-only EPA audit checks."""

import hashlib
import json

import pandas as pd
import pytest

from scripts.research.epa import input_audit as audit


def plays():
    frame = pd.DataFrame({field: [1, 1, 1] for field in audit.FIELDS})
    return frame.assign(
        play_type=["Rush", "Rush", "Punt"],
        play_number=[1, 2, 3],
        quarter=[1, 0, 5],
        down=[1, 0, 5],
        yards_to_first=[5, 0, 1],
        yards_to_goal=[0, 99, 100],
        ppa=[0.0, None, None],
        ppa_missing_reason=["", "provider_missing_ppa", "provider_missing_ppa"],
        offense_timeouts=[0, 3, None],
    )


def test_profile_distinguishes_zeros_nulls_and_order_flags():
    stats = audit.profile(plays())
    json.dumps(stats, allow_nan=False)
    assert stats["all"]["rows"] == 3
    assert stats["all"]["flag_rate"]["yards_to_goal"] == pytest.approx(2 / 3)
    assert stats["all"]["flag_rate"]["overtime"] == pytest.approx(1 / 3)
    rush = stats["play_types"]["Rush"]
    assert rush["null_rate"]["ppa"] == 0.5
    assert rush["ppa_missing_reason"] == {"provider_missing_ppa": 1}
    assert rush["zero_rate"]["down"] == 0.5
    assert rush["flag_rate"]["yards_to_first"] == 0.5
    assert rush["flag_rate"]["unresolved_order"] == 0.5
    assert rush["timeout_range"]["offense_timeouts"] == [0, 3]
    assert stats["play_types"]["Punt"]["timeout_range"]["offense_timeouts"] is None


@pytest.mark.parametrize("column", ["source_play_id", "clock_seconds"])
def test_profile_rejects_schema_drift(column):
    with pytest.raises(ValueError, match="Unexpected provider"):
        audit.profile(plays().assign(**{column: 1}))


def test_bad_mirror_refused_before_parquet_decode(tmp_path, monkeypatch):
    ref = audit.screen.DatasetRef("byplay", "test", "byplay_v1", "0" * 64, "test")
    refs = {year: {"byplay": ref} for year in audit.SEASONS}
    monkeypatch.setattr(audit.screen, "silver_refs", lambda root: refs)
    manifest = tmp_path / "manifest.json"
    manifest.write_text('{"objects":{}}')
    monkeypatch.setattr(
        audit.screen,
        "ROOT_MANIFEST",
        {
            "path": manifest.name,
            "sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
        },
    )
    path = tmp_path / audit.screen._mirror_pin(ref)["path"]
    path.parent.mkdir(parents=True)
    path.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="checksum mismatch"):
        audit.audit(tmp_path)


def test_report_keeps_order_and_overtime_in_distinct_columns():
    entry = audit.profile(plays().assign(quarter=[1, 0, 2]))
    entry["plays_pending"] = {
        "purpose": "audit",
        "rebuild_key": None,
        "census_candidate": "candidate",
    }
    text = audit.report(
        {
            "trace": [],
            "seasons": {2021: entry},
            "collision_2021": {
                "game_id": 1,
                "drive_number": 2,
                "play_number": 3,
                "provider_play_ids": [1, 2],
            },
        }
    )
    row = next(line for line in text.splitlines() if line.startswith("| 2021 |"))
    assert "| 2 (66.667%) |" in row
    assert row.endswith("| 33.333% | 0.000% |")
