"""Phase F outcome loader: synthetic parquet only, never the real lab or lake."""

import hashlib
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from scripts.research import phase_f_outcomes as po

SPEC = SimpleNamespace(season=2026)


def write(tmp_path, rows, name="finals.parquet"):
    path = tmp_path / name
    pd.DataFrame(rows).to_parquet(path)
    return path


def rows(ids=(3, 1, 2), season=2026):
    return [
        {
            "season": season,
            "game_id": g,
            "week": 7,
            "home_points": 20 + g,
            "away_points": 10 + g,
            "extra": "x",
        }
        for g in ids
    ]


@pytest.fixture
def column_spy(monkeypatch):
    seen = []
    original = po._read_columns

    def spy(raw, columns):
        seen.append(tuple(columns))
        return original(raw, columns)

    monkeypatch.setattr(po, "_read_columns", spy)
    return seen


def raw(data) -> bytes:
    return pd.DataFrame(data).to_parquet()


def load(data, ids):
    return po.load_outcomes(SPEC, raw(data), ids)


def test_declared_games_load_sorted_int64_with_exact_columns():
    out = load(rows(), [1, 2, 3])
    assert list(out.columns) == list(po.OUTCOME_COLUMNS)
    assert out.game_id.tolist() == [1, 2, 3]
    assert out.home_points.tolist() == [21, 22, 23]
    assert all(str(t) == "int64" for t in out.dtypes)


def test_bytes_that_differ_from_the_pin_are_refused():
    data = raw(rows())
    po.verify_bytes(data, hashlib.sha256(data).hexdigest(), "finals")
    with pytest.raises(po.PhaseFOutcomeError, match="hash"):
        po.verify_bytes(data, "0" * 64, "finals")


def test_duplicate_game_is_refused():
    data = raw(rows((1, 2, 2)))
    with pytest.raises(po.PhaseFOutcomeError, match="duplicate"):
        po.load_outcomes(SPEC, data, [1, 2])
    with pytest.raises(po.PhaseFOutcomeError, match="duplicate"):
        po.preflight_keys(SPEC, data, [1, 2])


def test_missing_game_is_refused_by_preflight_without_points(column_spy):
    data = raw([{"season": 2026, "game_id": g} for g in (1, 2)])
    with pytest.raises(po.PhaseFOutcomeError, match="absent"):
        po.preflight_keys(SPEC, data, [1, 2, 3])
    po.preflight_keys(SPEC, data, [1, 2])


def test_wrong_season_is_refused():
    with pytest.raises(po.PhaseFOutcomeError, match="season"):
        load(rows(season=2025), [1])


def test_null_points_are_refused():
    data = rows()
    data[0]["home_points"] = None
    with pytest.raises(po.PhaseFOutcomeError, match="null"):
        load(data, [1, 2, 3])


def test_null_points_of_undeclared_games_do_not_matter():
    data = rows() + [{"season": 2026, "game_id": 9, "home_points": None}]
    assert load(data, [1, 2]).game_id.tolist() == [1, 2]


def test_fractional_points_are_refused_but_whole_floats_accepted():
    bad = rows()
    bad[0]["away_points"] = 10.5
    with pytest.raises(po.PhaseFOutcomeError, match="non-integer"):
        load(bad, [1, 2, 3])
    good = [dict(r, home_points=float(r["home_points"])) for r in rows()]
    assert load(good, [1, 2, 3]).home_points.tolist() == [21, 22, 23]


def test_non_numeric_points_are_refused():
    bad = [dict(r, home_points="20") for r in rows()]
    with pytest.raises(po.PhaseFOutcomeError, match="not numeric"):
        load(bad, [1, 2, 3])


def test_extra_games_in_file_are_ignored_and_not_leaked():
    out = load(rows((1, 2, 3, 4, 5)), [2, 4])
    assert out.game_id.tolist() == [2, 4]


def test_only_allowed_columns_are_requested(column_spy):
    data = raw(rows())
    po.preflight_keys(SPEC, data, [1])
    po.load_outcomes(SPEC, data, [1])
    assert column_spy == [("season", "game_id"), po.OUTCOME_COLUMNS]
    with pytest.raises(po.PhaseFOutcomeError, match="allowlist"):
        po._read_columns(data, ("season", "week"))


def schedule_rows():
    return [
        {
            "game_id": 1,
            "season": 2026,
            "home_id": 10,
            "away_id": 20,
            "neutral_site": False,
        }
    ]


def test_schema_checks_accept_the_expected_types_without_reading_data(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("values must not be read")

    finals, schedule = raw(rows()), raw(schedule_rows())
    for name in ("read_parquet",):
        monkeypatch.setattr(po.pd, name, refuse)
    monkeypatch.setattr(po.pq, "read_table", refuse)
    monkeypatch.setattr(po.pq, "read_metadata", refuse)
    po.check_finals_schema(finals)
    po.check_schedule_schema(schedule)


@pytest.mark.parametrize(
    "check, data, message",
    [
        (po.check_finals_schema, [{"season": 2026, "game_id": 1}], "home_points"),
        (
            po.check_finals_schema,
            [dict(rows()[0], home_points="20")],
            "home_points has type",
        ),
        (po.check_finals_schema, [dict(rows()[0], game_id="1")], "game_id has type"),
        (
            po.check_schedule_schema,
            [dict(schedule_rows()[0], neutral_site="no")],
            "neutral_site has type",
        ),
        (po.check_schedule_schema, rows(), "home_id"),
    ],
)
def test_a_wrong_schema_is_refused(check, data, message):
    with pytest.raises(po.PhaseFOutcomeError, match=message):
        check(raw(data))


def test_junk_bytes_are_not_a_parquet_object():
    with pytest.raises(po.PhaseFOutcomeError, match="not a parquet"):
        po.check_finals_schema(b"junk")


def test_source_from_manifest_reads_the_finals_pin_without_data():
    manifest = {
        "inputs": {
            "finals": {"uri": "u", "sha256": "abc"},
            "schedule": {"uri": "su", "sha256": "def"},
        }
    }
    source = po.OutcomeSource.from_manifest(manifest, "final")
    assert source.to_dict() == {
        "manifest_name": "final",
        "finals_uri": "u",
        "finals_sha256": "abc",
        "schedule_uri": "su",
        "schedule_sha256": "def",
    }
    with pytest.raises(po.PhaseFOutcomeError):
        po.OutcomeSource.from_manifest({"inputs": {}}, "final")


def test_the_loader_reaches_no_storage_or_environment():
    text = Path(po.__file__).read_text()
    for token in ("CFB_MODEL_DATA_ROOT", "CFB_R2", "boto3", "os.environ"):
        assert token not in text
