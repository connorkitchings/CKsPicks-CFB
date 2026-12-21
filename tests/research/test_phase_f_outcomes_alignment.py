"""Synthetic tests for same-revision team-identity alignment of final scores."""

import hashlib
import io
from pathlib import Path

import pandas as pd
import pytest

from scripts.research import phase_f_outcomes as po


def frame(rows):
    return pd.DataFrame(
        [
            {"game_id": g, "week": 7, "home_id": h, "away_id": a, "neutral_site": n}
            for g, h, a, n in rows
        ]
    )


def sched(rows):
    return pd.DataFrame(
        [
            {
                "game_id": g,
                "season": 2026,
                "home_id": h,
                "away_id": a,
                "neutral_site": n,
            }
            for g, h, a, n in rows
        ]
    )


def pts(rows):
    return pd.DataFrame(rows, columns=["game_id", "home_points", "away_points"])


DECLARED = frame([(1, 10, 20, False), (2, 30, 40, True)])
SCHEDULE = [(1, 10, 20, False), (2, 30, 40, True)]
POINTS = [(1, 27, 14), (2, 21, 24)]


def test_unchanged_orientation_passes():
    out = po.align_outcomes(pts(POINTS), sched(SCHEDULE), DECLARED)
    assert out.swapped_game_ids == ()
    assert out.points.to_dict("records") == [
        {"game_id": 1, "home_points": 27, "away_points": 14},
        {"game_id": 2, "home_points": 21, "away_points": 24},
    ]


def test_unrelated_extra_schedule_game_passes():
    extra = SCHEDULE + [(99, 1, 2, False), (99, 3, 4, True)]  # even a duplicated one
    out = po.align_outcomes(pts(POINTS), sched(extra), DECLARED)
    assert list(out.points["game_id"]) == [1, 2]


def test_swapped_orientation_is_reoriented_and_listed():
    swapped = [(1, 20, 10, False), (2, 30, 40, True)]
    out = po.align_outcomes(pts(POINTS), sched(swapped), DECLARED)
    assert out.swapped_game_ids == (1,)
    row = out.points.set_index("game_id").loc[1]
    assert (row.home_points, row.away_points) == (14, 27)
    assert row.home_points - row.away_points == -13  # margin follows declared home
    assert row.home_points + row.away_points == 41  # total unchanged


def test_duplicate_declared_game_refuses():
    dup = pd.concat([DECLARED, DECLARED.iloc[[0]]])
    with pytest.raises(po.PhaseFOutcomeError, match="duplicate declared"):
        po.align_outcomes(pts(POINTS), sched(SCHEDULE), dup)


def test_duplicate_schedule_row_for_declared_game_refuses():
    with pytest.raises(po.PhaseFOutcomeError, match="duplicate schedule"):
        po.align_outcomes(pts(POINTS), sched(SCHEDULE + [(1, 10, 20, False)]), DECLARED)


def test_id_pair_neither_declared_nor_swapped_refuses():
    other = [(1, 10, 21, False), (2, 30, 40, True)]
    with pytest.raises(po.PhaseFOutcomeError, match="identity differs"):
        po.align_outcomes(pts(POINTS), sched(other), DECLARED)


def test_neutral_site_difference_refuses():
    other = [(1, 10, 20, True), (2, 30, 40, True)]
    with pytest.raises(po.PhaseFOutcomeError, match="neutral_site"):
        po.align_outcomes(pts(POINTS), sched(other), DECLARED)


def test_declared_game_absent_from_schedule_refuses():
    with pytest.raises(po.PhaseFOutcomeError, match="absent from schedule"):
        po.align_outcomes(pts(POINTS), sched(SCHEDULE[:1]), DECLARED)


def test_declared_game_absent_from_points_refuses():
    with pytest.raises(po.PhaseFOutcomeError, match="absent from outcomes"):
        po.align_outcomes(pts(POINTS[:1]), sched(SCHEDULE), DECLARED)


def test_extra_outcome_game_refuses():
    with pytest.raises(po.PhaseFOutcomeError, match="outside the declared"):
        po.align_outcomes(pts(POINTS + [(99, 1, 2)]), sched(SCHEDULE), DECLARED)


def test_schedule_identity_loader_verifies_hash_and_projects_allowlist(tmp_path):
    df = sched(SCHEDULE).assign(home_score=[1, 2], winner="h")
    buf = io.BytesIO()
    df.to_parquet(buf)
    raw = buf.getvalue()
    good = hashlib.sha256(raw).hexdigest()
    source = po.OutcomeSource("m", "f", "x", "s://sched", good)
    got = po.load_schedule_identity(source, lambda uri: raw)
    assert list(got.columns) == list(po.IDENTITY_COLUMNS)
    bad = po.OutcomeSource("m", "f", "x", "s://sched", "0" * 64)
    with pytest.raises(po.PhaseFOutcomeError, match="hash"):
        po.load_schedule_identity(bad, lambda uri: raw)


def test_source_round_trips_with_schedule_pin():
    source = po.OutcomeSource("m", "fu", "fh", "su", "sh")
    assert po.OutcomeSource.from_dict(source.to_dict()) == source


def test_allowlists_exclude_score_and_result_fields():
    banned = ("score", "result", "grade", "final", "winner", "postgame")
    assert set(po.ALLOWED_COLUMNS) == {
        "season",
        "game_id",
        "home_points",
        "away_points",
    }
    for name in po.ALLOWED_IDENTITY_COLUMNS | po.ALLOWED_COLUMNS:
        assert not any(b in name for b in banned)
    assert po.ALLOWED_IDENTITY_COLUMNS == {
        "game_id",
        "season",
        "home_id",
        "away_id",
        "neutral_site",
    }


def test_own_files_contain_no_absolute_user_paths():
    for path in (Path(po.__file__), Path(__file__)):
        assert "/" + "Users/" not in path.read_text()
