"""Offline checks for the EPA Preview completion job (fake in-memory lake)."""

import json

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.data.lake import parquet_bytes
from cks_picks_cfb.data.storage.base import StorageError
from cks_picks_cfb.ratings_lab.artifacts import sha256
from scripts.research.epa import preview_completion as job


class FakeSource:
    def __init__(self, objects: dict[str, bytes]):
        self.objects = objects

    def read_bytes(self, key: str) -> bytes:
        return self.objects[key]


def silver_plays(season=2015):
    return pd.DataFrame(
        {
            "season": [season] * 4,
            "game_id": [1, 1, 1, 2],
            "drive_number": [1, 1, 2, 1],
            "play_number": [1, 2, 1, 1],
            "play_id": ["11", "12", "13", "21"],
            "play_type": ["Rush", "Rush", "Punt", "Rush"],
            "period": [1, 1, 1, 5],
            "clock_minutes": [10, 11, None, 16],
            "clock_seconds": [0, 0, 30, 0],
            "down": [1, None, 4, 1],
            "distance": [10, 5, 3, 10],
            "yards_to_goal": [75, 70, 60, 25],
            "offense_score": [0, 0, None, 7],
            "defense_score": [0, 0, 0, 7],
        }
    )


def fake_lake(*, tamper_manifest=False, tamper_plays=False):
    """One season of 6A lineage: summary entry, byplay manifest, plays partition."""
    parents = ["plays0", "b", "c", "d", "corr"]
    data = parquet_bytes(silver_plays().to_dict("records"))
    plays_key = job.lake_key("plays", "plays0", "data.parquet")
    plays_manifest = {
        "dataset": "plays",
        "version_id": "plays0",
        "uri": plays_key,
        "schema_version": "plays_v1",
        "content_sha": sha256(b"other" if tamper_plays else data),
        "row_count": 4,
        "parent_versions": [],
    }
    byplay_manifest = json.dumps(
        {"parent_versions": parents, "schema_version": "byplay_v1", "content_sha": "v1"}
    ).encode()
    byplay_key = job.lake_key("byplay", "v1", "manifest.json")
    entry = {
        "season": 2015,
        "parents": parents,
        "datasets": {
            "byplay": {
                "keys": ["unused", byplay_key],
                "manifest_sha256": sha256(byplay_manifest),
                "ref": {"content_sha": "v1"},
            }
        },
    }
    objects = {
        byplay_key: byplay_manifest + (b" " if tamper_manifest else b""),
        job.lake_key("plays", "plays0", "manifest.json"): json.dumps(
            plays_manifest
        ).encode(),
        plays_key: data,
    }
    return FakeSource(objects), entry, {byplay_key: sha256(byplay_manifest)}


@pytest.mark.parametrize("season", [2014, 2020, 2022])
def test_pin_season_refuses_seasons_outside_scope(season):
    with pytest.raises(ValueError, match="outside 2015-2019 and 2021"):
        job.pin_season(None, season, {}, {}, {})


def test_missing_env_exits_naming_only_the_variable(monkeypatch):
    for name in (*job.PREVIEW_ENV, "CFB_LAB_LOCAL_ROOT"):
        monkeypatch.setenv(name, "secret-value")
    monkeypatch.delenv("CFB_R2_PREVIEW_SECRET_KEY")
    with pytest.raises(SystemExit) as exit_info:
        job.require_env()
    message = str(exit_info.value)
    assert "CFB_R2_PREVIEW_SECRET_KEY" in message
    assert "secret-value" not in message
    assert "CFB_R2_PREVIEW_BUCKET" not in message


@pytest.mark.parametrize(
    "tamper, error",
    [
        ({"tamper_manifest": True}, (ValueError, "manifest SHA mismatch")),
        ({"tamper_plays": True}, (StorageError, "checksum mismatch")),
    ],
)
def test_sha_mismatch_raises_before_any_write(tmp_path, monkeypatch, tamper, error):
    source, entry, objects = fake_lake(**tamper)
    monkeypatch.setattr(job, "load_lineage", lambda root: (objects, {2015: entry}, {}))
    with pytest.raises(error[0], match=error[1]):
        job.run(tmp_path, source)
    assert list(tmp_path.rglob("*")) == []


def test_untampered_season_pins_and_flags_census_mismatch():
    source, entry, objects = fake_lake()
    candidate = {"ref_uri": "elsewhere", "ref_sha256": "x", "rows": 4}
    plays, pin, gates = job.pin_season(source, 2015, entry, objects, candidate)
    assert len(plays) == 4 and pin["file_sha256"] == pin["content_sha"]
    assert pin["census"]["rows_match"] and not pin["census"]["uri_matches"]
    census = {g["detail"] for g in gates if g["gate"] == "census_mismatch"}
    assert census == {
        "2015 uri_matches",
        "2015 version_matches",
        "2015 sha256",
    }


def test_clock_coverage_counts_nulls_ranges_overtime_and_increases():
    profile = job.profile_plays(silver_plays())
    every = profile["all"]
    assert profile["missing_columns"] == []
    assert every["null"]["clock_minutes"] == 1
    assert every["null"]["down"] == 1 and every["null"]["offense_score"] == 1
    assert every["overtime"] == 1
    assert every["period_counts"] == {"1": 3, "5": 1}
    # Game 1 period 1: 10:00 then 11:00 is an increase; the null clock is not compared.
    assert every["clock"]["clock_increase"] == 1
    assert every["clock"]["clock_compared"] == 1
    assert every["clock"]["minutes_out_of_range"] == 1  # 16 minutes
    assert every["clock"]["total_over_900"] == 1
    assert profile["play_types"]["Punt"]["null"]["clock_minutes"] == 1
    assert profile["play_types"]["Rush"]["clock"]["clock_increase"] == 1


def test_missing_plays_column_is_reported_not_raised():
    profile = job.profile_plays(silver_plays().drop(columns="clock_seconds"))
    assert profile["missing_columns"] == ["clock_seconds"]
    assert "clock" not in profile["all"]


def test_frame_differences_detects_a_planted_difference():
    left = pd.DataFrame(
        {
            "season": [2021, 2021],
            "game_id": [1, 1],
            "drive_number": [1, 1],
            "play_number": [2, 1],
            "ppa": [np.nan, 0.5],
            "down": [1, 2],
        }
    )
    right = left.iloc[::-1].assign(down=[2.0, 1.0])
    same = job.frame_differences(left, right, job.SEQUENCE)
    assert same["equal"] and same["dtype_differences"] == {"down": ["int64", "float64"]}
    planted = right.assign(ppa=[0.5, 0.25])
    diff = job.frame_differences(left, planted, job.SEQUENCE)
    assert not diff["equal"] and diff["differing_cells"] == {"ppa": 1}
    extra = job.frame_differences(left, right.assign(play_number=[1, 3]), job.SEQUENCE)
    assert extra["only_left_rows"]["sample"] == [[2021, 1, 1, 2]]
    assert extra["only_right_rows"]["sample"] == [[2021, 1, 1, 3]]


def test_collision_resolution_picks_the_matching_provider_row():
    collision = {
        "game_id": 9,
        "drive_number": 5,
        "play_number": 6,
        "provider_play_ids": [-218, -217],
    }
    v1 = pd.DataFrame(
        {
            "game_id": [9],
            "drive_number": [5],
            "play_number": [6],
            "play_text": ["pass complete"],
            "yards_gained": [8],
            "ppa": [np.nan],
            "play_type": ["Pass Reception"],
        }
    )
    v2 = pd.concat(
        [
            v1.assign(source_play_id="-217"),
            v1.assign(
                source_play_id="-218",
                play_text="rush",
                yards_gained=1,
                ppa=-0.03,
                play_type="Rush",
            ),
        ]
    )
    result = job.resolve_collision(v1, v2, collision)
    assert result["retained_by_v1"] == "-217"
    assert result["dropped_by_v1"] == ["-218"]
    unresolved = job.resolve_collision(v1.assign(yards_gained=99), v2, collision)
    assert unresolved["retained_by_v1"] is None


def byplay_v2():
    return pd.DataFrame(
        {
            "season": [2021, 2021],
            "game_id": [1, 1],
            "drive_number": [1, 1],
            "play_number": [1, 2],
            "source_play_id": ["11", "12"],
            "quarter": [1, 1],
            "st": [0, 0],
            "penalty": [0, 0],
            "twopoint": [0, 0],
            "garbage": [0, 0],
            "play_type": ["Rush", "Rush"],
        }
    )


def test_clock_join_is_one_to_one_on_exact_provider_ids():
    report = job.clock_join(byplay_v2(), silver_plays(2021))
    assert report["one_to_one"]
    assert (report["matched"], report["v2_unmatched"], report["plays_unmatched"]) == (
        2,
        0,
        2,
    )
    assert report["eligible_scrimmage"]["rows"] == 2


def test_clock_join_flags_a_duplicate_provider_id():
    plays = silver_plays(2021)
    plays.loc[1, "play_id"] = "11"
    report = job.clock_join(byplay_v2(), plays)
    assert report["plays_duplicate_keys"] == 1
    assert report["v2_unmatched"] == 1
    assert not report["one_to_one"]
