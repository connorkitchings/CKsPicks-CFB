"""Policy-gated read helpers shared by the adapters (Neon tables and CSV exports).

Every Neon read is ``SELECT <projected columns cast to text> FROM <table>``: the table
and columns are validated by :class:`HistoryReadPolicy` before any SQL is sent, numbers
are cast to text in the database (never through a float), and timestamps are rendered in
UTC with microseconds so the session time zone cannot change a value.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable, Iterator, Sequence
from typing import Any, Protocol

from cks_picks_cfb.season.history.errors import HistoryValidationError
from cks_picks_cfb.season.history.read_policy import HistoryReadPolicy

_TABLE_RE = re.compile(r"[a-z_][a-z0-9_]*(\.[a-z_][a-z0-9_]*)?")
_COLUMN_RE = re.compile(r"[a-z_][a-z0-9_]*")
#: Timestamp columns (``timestamptz``) of the allowlisted tables.
TIMESTAMP_COLUMNS = frozenset(
    {
        "captured_at",
        "quote_updated_at",
        "created_at",
        "activated_at",
        "installed_at",
        "data_as_of",
        "published_at",
        "frozen_at",
        "first_kickoff_utc",
    }
)
_TS_FORMAT = 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'


class ReadOnlyCursor(Protocol):
    """The slice of a DB-API cursor the adapters use (a fake satisfies it in tests)."""

    def execute(self, query: str) -> Any: ...

    def fetchall(self) -> Sequence[Sequence[Any]]: ...


def select_sql(table: str, columns: Sequence[str]) -> str:
    """Projection-only SELECT with text casts; identifiers are validated first."""
    name = table.strip().lower().removeprefix("public.")
    if not _TABLE_RE.fullmatch(name) or not all(
        _COLUMN_RE.fullmatch(c) for c in columns
    ):
        raise HistoryValidationError("unsafe table or column identifier")
    parts = [
        f"to_char({c} AT TIME ZONE 'UTC', '{_TS_FORMAT}') AS {c}"
        if c in TIMESTAMP_COLUMNS
        else f"{c}::text AS {c}"
        for c in columns
    ]
    return f"SELECT {', '.join(parts)} FROM {name}"  # noqa: S608


def _text(value: Any) -> str | None:
    if value is None or isinstance(value, str):
        return value
    raise HistoryValidationError(
        f"cursor returned {type(value).__name__}; text casts are required"
    )


def _sort_key(row: dict[str, str | None]) -> tuple[tuple[bool, str], ...]:
    return tuple((v is None, v or "") for _, v in sorted(row.items()))


def read_table(
    cursor: ReadOnlyCursor,
    policy: HistoryReadPolicy,
    table: str,
    columns: Iterable[str] | None = None,
) -> list[dict[str, str | None]]:
    """Rows of ``table`` as text mappings, canonically sorted.

    ``columns=None`` selects the table's full allowlisted projection. A forbidden table
    or column raises before the cursor is touched.
    """
    projected = policy.project_columns(table, columns)
    cursor.execute(select_sql(table, projected))
    rows = [
        dict(zip(projected, (_text(v) for v in raw), strict=True))
        for raw in cursor.fetchall()
    ]
    return sorted(rows, key=_sort_key)


def project_csv(
    policy: HistoryReadPolicy, table: str, data: bytes, columns: Iterable[str]
) -> Iterator[dict[str, str]]:
    """Yield only the policy-approved ``columns`` of a CSV export, by header position.

    The projection is validated first (an outcome column raises
    ``HistoryForbiddenReadError`` before the bytes are looked at) and only the projected
    cells of each row are kept.
    """
    projected = policy.project_columns(table, columns)
    reader = csv.reader(io.StringIO(data.decode("utf-8"), newline=""))
    header = next(reader, None) or []
    try:
        indexes = [header.index(c) for c in projected]
    except ValueError:
        raise HistoryValidationError("csv_column_missing") from None
    for row in reader:
        yield {c: row[i] for c, i in zip(projected, indexes, strict=True)}
