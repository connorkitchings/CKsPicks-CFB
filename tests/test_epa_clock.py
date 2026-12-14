import hashlib
import json

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.epa.clock import (
    apply_recovered_clock,
    load_recovered_clock,
    parse_clock_literal,
)


def _plays(minutes, seconds, play_ids=("a", "b", "c")):
    return pd.DataFrame(
        {
            "season": 2021,
            "game_id": 1,
            "play_id": list(play_ids),
            "clock_minutes": minutes,
            "clock_seconds": seconds,
            "down": [1, 2, 3][: len(play_ids)],
        },
        index=[10, 20, 30][: len(play_ids)],
    )


def _recovered(rows):
    return pd.DataFrame(
        rows, columns=["season", "game_id", "play_id", "clock_minutes", "clock_seconds"]
    ).astype({"clock_minutes": "Int64", "clock_seconds": "Int64"})


def test_null_silver_clock_filled_from_recovered():
    plays = _plays([np.nan, 5.0, np.nan], [np.nan, 30.0, np.nan])
    recovered = _recovered([(2021, 1, "a", 7, 0), (2021, 1, "c", 0, 59)])

    out = apply_recovered_clock(plays, recovered)

    assert out["clock_minutes"].tolist() == [7.0, 5.0, 0.0]
    assert out["clock_seconds"].tolist() == [0.0, 30.0, 59.0]
    assert out["clock_source"].tolist() == ["raw_capture", "silver", "raw_capture"]


def test_silver_clock_kept_when_recovered_agrees():
    plays = _plays([5.0, 4.0, 3.0], [1.0, 2.0, 3.0])
    recovered = _recovered([(2021, 1, "b", 4, 2)])

    out = apply_recovered_clock(plays, recovered)

    assert out["clock_minutes"].tolist() == [5.0, 4.0, 3.0]
    assert out["clock_source"].tolist() == ["silver"] * 3


def test_conflicting_clock_raises():
    plays = _plays([5.0, 4.0, 3.0], [1.0, 2.0, 3.0])
    recovered = _recovered([(2021, 1, "b", 4, 3)])

    with pytest.raises(ValueError, match="differs"):
        apply_recovered_clock(plays, recovered)


def test_duplicate_recovered_key_raises():
    plays = _plays([np.nan] * 3, [np.nan] * 3)
    recovered = _recovered([(2021, 1, "a", 7, 0), (2021, 1, "a", 7, 0)])

    with pytest.raises(ValueError, match="duplicate"):
        apply_recovered_clock(plays, recovered)


def test_half_null_silver_clock_raises():
    plays = _plays([np.nan, 4.0, 3.0], [1.0, 2.0, 3.0])

    with pytest.raises(ValueError, match="only one"):
        apply_recovered_clock(plays, _recovered([]))


def test_missing_recovered_value_stays_null():
    plays = _plays([np.nan, 4.0, np.nan], [np.nan, 2.0, np.nan])
    recovered = _recovered([(2021, 1, "a", pd.NA, pd.NA), (2021, 2, "c", 1, 1)])

    out = apply_recovered_clock(plays, recovered)

    assert out["clock_minutes"].isna().tolist() == [True, False, True]
    assert out["clock_source"].tolist() == [None, "silver", None]


def test_row_order_and_index_preserved_without_mutating_input():
    plays = _plays([np.nan] * 3, [np.nan] * 3, play_ids=("c", "a", "b"))
    before = plays.copy()
    recovered = _recovered(
        [(2021, 1, "a", 1, 0), (2021, 1, "b", 2, 0), (2021, 1, "c", 3, 0)]
    )

    out = apply_recovered_clock(plays, recovered)

    assert out.index.tolist() == [10, 20, 30]
    assert out["play_id"].tolist() == ["c", "a", "b"]
    assert out["clock_minutes"].tolist() == [3.0, 1.0, 2.0]
    pd.testing.assert_frame_equal(plays, before)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("{'minutes': 7, 'seconds': 0}", (7, 0)),
        ('{"seconds": 59, "minutes": 15}', (15, 59)),
    ],
)
def test_parse_clock_literal_valid(text, expected):
    assert parse_clock_literal(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "{'minutes': 7, 'seconds':",  # malformed
        "__import__('os')",  # not a literal
        "[7, 0]",  # not a dict
        "{'minutes': 7}",  # missing key
        "{'minutes': 7, 'seconds': 0, 'hours': 0}",  # extra key
        "{'minutes': 7.0, 'seconds': 0}",  # float
        "{'minutes': None, 'seconds': 0}",  # null value
        "{'minutes': True, 'seconds': 0}",  # bool
        "{'minutes': '7', 'seconds': 0}",  # text
        None,
        7,
    ],
)
def test_parse_clock_literal_rejects(text):
    with pytest.raises(ValueError):
        parse_clock_literal(text)


def test_load_recovered_clock_verifies_pin_sha(tmp_path):
    table = _recovered([(2021, 1, "a", 7, 0)])
    path = tmp_path / "source/clock-recovery/2021-x.parquet"
    path.parent.mkdir(parents=True)
    table.to_parquet(path, index=False)
    raw = path.read_bytes()
    output = {"path": "source/clock-recovery/2021-x.parquet", "rows": 1}
    pin = tmp_path / "pin.json"

    pin.write_text(
        json.dumps(
            {
                "seasons": {
                    "2021": {
                        "output": {**output, "sha256": hashlib.sha256(raw).hexdigest()}
                    }
                }
            }
        )
    )
    loaded = load_recovered_clock(2021, lab_root=tmp_path, pin_path=pin)
    assert loaded["play_id"].tolist() == ["a"]

    pin.write_text(
        json.dumps({"seasons": {"2021": {"output": {**output, "sha256": "0" * 64}}}})
    )
    with pytest.raises(ValueError, match="sha256"):
        load_recovered_clock(2021, lab_root=tmp_path, pin_path=pin)
