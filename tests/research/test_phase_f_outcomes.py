"""Phase F outcome loader: synthetic parquet only, never the real lab or lake."""

import hashlib
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from scripts.research import phase_f_outcomes as po

SPEC = SimpleNamespace(season=2026)
FINALS_URI = "synthetic://finals.parquet"
EXCEPTIONS_URI = "synthetic://exceptions.json"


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


class Env:
    def __init__(self, path, pinned_sha=None):
        self.raw = path.read_bytes()
        self.path = path
        self.calls = []
        self.source = po.OutcomeSource(
            "m", FINALS_URI, pinned_sha or hashlib.sha256(self.raw).hexdigest()
        )

    def reader(self, uri):
        self.calls.append(uri)
        assert uri == FINALS_URI
        return self.raw


@pytest.fixture
def column_spy(monkeypatch):
    seen = []
    original = po._read_columns

    def spy(raw, columns):
        seen.append(tuple(columns))
        return original(raw, columns)

    monkeypatch.setattr(po, "_read_columns", spy)
    return seen


@pytest.fixture(autouse=True)
def no_real_storage(monkeypatch, tmp_path):
    for name in ("CFB_MODEL_DATA_ROOT", "CFB_STORAGE_BACKEND"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("CFB_R2_BUCKET", raising=False)
    assert str(tmp_path).startswith(str(tmp_path))


def env(tmp_path, data, **kw):
    return Env(write(tmp_path, data), **kw)


def test_declared_games_load_sorted_int64_with_exact_columns(tmp_path):
    e = env(tmp_path, rows())
    out = po.load_outcomes(SPEC, e.source, e.reader, [1, 2, 3])
    assert list(out.columns) == list(po.OUTCOME_COLUMNS)
    assert out.game_id.tolist() == [1, 2, 3]
    assert out.home_points.tolist() == [21, 22, 23]
    assert all(str(t) == "int64" for t in out.dtypes)


def test_hash_mismatch_is_refused(tmp_path):
    e = env(tmp_path, rows(), pinned_sha="0" * 64)
    with pytest.raises(po.PhaseFOutcomeError, match="hash"):
        po.load_outcomes(SPEC, e.source, e.reader, [1])
    with pytest.raises(po.PhaseFOutcomeError, match="hash"):
        po.preflight_keys(SPEC, e.source, e.reader, [1])


def test_duplicate_game_is_refused(tmp_path):
    e = env(tmp_path, rows((1, 2, 2)))
    with pytest.raises(po.PhaseFOutcomeError, match="duplicate"):
        po.load_outcomes(SPEC, e.source, e.reader, [1, 2])
    with pytest.raises(po.PhaseFOutcomeError, match="duplicate"):
        po.preflight_keys(SPEC, e.source, e.reader, [1, 2])


def test_missing_game_is_refused_by_preflight_without_points(tmp_path, column_spy):
    data = [{"season": 2026, "game_id": g} for g in (1, 2)]
    e = env(tmp_path, data)
    with pytest.raises(po.PhaseFOutcomeError, match="absent"):
        po.preflight_keys(SPEC, e.source, e.reader, [1, 2, 3])
    po.preflight_keys(SPEC, e.source, e.reader, [1, 2])


def test_wrong_season_is_refused(tmp_path):
    e = env(tmp_path, rows(season=2025))
    with pytest.raises(po.PhaseFOutcomeError, match="season"):
        po.load_outcomes(SPEC, e.source, e.reader, [1])


def test_null_points_are_refused(tmp_path):
    data = rows()
    data[0]["home_points"] = None
    e = env(tmp_path, data)
    with pytest.raises(po.PhaseFOutcomeError, match="null"):
        po.load_outcomes(SPEC, e.source, e.reader, [1, 2, 3])


def test_null_points_of_undeclared_games_do_not_matter(tmp_path):
    data = rows() + [{"season": 2026, "game_id": 9, "home_points": None}]
    e = env(tmp_path, data)
    out = po.load_outcomes(SPEC, e.source, e.reader, [1, 2])
    assert out.game_id.tolist() == [1, 2]


def test_fractional_points_are_refused_but_whole_floats_accepted(tmp_path):
    bad = rows()
    bad[0]["away_points"] = 10.5
    e = env(tmp_path, bad)
    with pytest.raises(po.PhaseFOutcomeError, match="non-integer"):
        po.load_outcomes(SPEC, e.source, e.reader, [1, 2, 3])
    good = [dict(r, home_points=float(r["home_points"])) for r in rows()]
    e2 = env(tmp_path, good)
    out = po.load_outcomes(SPEC, e2.source, e2.reader, [1, 2, 3])
    assert out.home_points.tolist() == [21, 22, 23]


def test_non_numeric_points_are_refused(tmp_path):
    bad = [dict(r, home_points="20") for r in rows()]
    e = env(tmp_path, bad)
    with pytest.raises(po.PhaseFOutcomeError, match="not numeric"):
        po.load_outcomes(SPEC, e.source, e.reader, [1, 2, 3])


def test_extra_games_in_file_are_ignored_and_not_leaked(tmp_path):
    e = env(tmp_path, rows((1, 2, 3, 4, 5)))
    out = po.load_outcomes(SPEC, e.source, e.reader, [2, 4])
    assert out.game_id.tolist() == [2, 4]
    assert len(out) == 2


def test_only_allowed_columns_are_requested(tmp_path, column_spy):
    e = env(tmp_path, rows())
    po.preflight_keys(SPEC, e.source, e.reader, [1])
    po.load_outcomes(SPEC, e.source, e.reader, [1])
    assert column_spy == [("season", "game_id"), po.OUTCOME_COLUMNS]
    with pytest.raises(po.PhaseFOutcomeError, match="allowlist"):
        po._read_columns(e.raw, ("season", "week"))


def test_only_the_finals_uri_is_ever_read(tmp_path):
    e = env(tmp_path, rows())
    po.preflight_keys(SPEC, e.source, e.reader, [1])
    po.load_outcomes(SPEC, e.source, e.reader, [1])
    assert set(e.calls) == {FINALS_URI}
    assert EXCEPTIONS_URI not in e.calls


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


def test_guard_no_test_resolves_real_lab_or_lake(tmp_path, monkeypatch):
    import os

    for name in ("CFB_MODEL_DATA_ROOT", "CFB_R2_BUCKET"):
        assert name not in os.environ
    e = env(tmp_path, rows())
    assert e.path.is_relative_to(tmp_path)
    assert FINALS_URI.startswith("synthetic://")
    source = po.__file__
    text = Path(source).read_text()
    for token in ("CFB_MODEL_DATA_ROOT", "CFB_R2", "boto3", "os.environ"):
        assert token not in text
