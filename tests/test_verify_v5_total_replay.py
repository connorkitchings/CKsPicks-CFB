from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from scripts.research import verify_v5_total_replay as parity

SEASONS = (2015, 2016, 2017)


def write_frame(
    path: Path,
    seasons: list[int],
    values: list[float | None],
    *,
    row_group_size: int | None = None,
    write_statistics: bool = True,
) -> Path:
    table = pa.table(
        {
            "season": pa.array(seasons, type=pa.int64()),
            "value": pa.array(values, type=pa.float64()),
        }
    )
    pq.write_table(
        table,
        path,
        row_group_size=row_group_size,
        write_statistics=write_statistics,
    )
    return path


def test_row_group_outside_bounds_rejects_before_decoding_rows(
    tmp_path, monkeypatch
):
    path = write_frame(
        tmp_path / "frame.parquet",
        [2015, 2016, 2017, 2026],
        [1.0, 2.0, 3.0, 4.0],
        row_group_size=2,
    )

    def fail_read(self, *args, **kwargs):
        pytest.fail("row decode reached before season bounds were checked")

    monkeypatch.setattr(pq.ParquetFile, "read", fail_read)
    with pytest.raises(ValueError, match="Unsafe or missing season bounds"):
        parity.read_frame(path, ["value"], SEASONS)


def test_missing_required_season_rejects_partition_mismatch(tmp_path):
    path = write_frame(
        tmp_path / "frame.parquet",
        [2015, 2016, 2018],
        [1.0, 2.0, 3.0],
    )

    with pytest.raises(ValueError, match="Season partition mismatch"):
        parity.read_frame(path, ["value"], (2015, 2016, 2017, 2018))


def test_null_required_value_rejects_missing_values(tmp_path):
    path = write_frame(
        tmp_path / "frame.parquet",
        [2015, 2016, 2017],
        [1.0, None, 3.0],
    )

    with pytest.raises(ValueError, match="missing required values"):
        parity.read_frame(path, ["season", "value"], SEASONS)


def test_file_without_statistics_rejects_missing_bounds(tmp_path):
    path = write_frame(
        tmp_path / "frame.parquet",
        [2015, 2016, 2017],
        [1.0, 2.0, 3.0],
        write_statistics=False,
    )

    with pytest.raises(ValueError, match="Unsafe or missing season bounds"):
        parity.read_frame(path, ["value"], SEASONS)


def test_valid_file_returns_requested_columns_for_all_seasons(tmp_path):
    path = write_frame(
        tmp_path / "frame.parquet",
        [2015, 2016, 2017, 2017],
        [1.0, 2.0, 3.0, 4.0],
        row_group_size=2,
    )

    frame = parity.read_frame(path, ["season", "value"], SEASONS)

    assert list(frame.columns) == ["season", "value"]
    assert set(frame.season) == set(SEASONS)
    assert frame.value.tolist() == [1.0, 2.0, 3.0, 4.0]
