"""Shared fixtures for the game-history ledger tests (fake R2, synthetic events only).

The existing ``FakeR2Client`` already refuses ``IfNoneMatch="*"`` puts on existing keys
atomically under the bucket lock (412, or 409 under Bucket Lock), which is the race
semantics the finalization protocol needs; no production code is faked here.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from cks_picks_cfb.season.archive import (
    R2ArchiveConfig,
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
    validate_reader_writer_pair,
)
from cks_picks_cfb.season.archive.r2_store import GAME_HISTORY_ARCHIVE_PREFIX
from cks_picks_cfb.season.history import (
    HistoryEvent,
    LedgerConfig,
    LedgerReader,
    LedgerWriter,
    build_forecast_recorded,
    build_schedule_game,
    build_source_attestation,
    forbidden_text_reasons,
)
from tests.test_season_archive_r2 import (
    CANONICAL_ARCHIVE_BUCKET,
    TEST_ACCOUNT_ID,
    TEST_READER_AK,
    TEST_READER_SK,
    TEST_WRITER_AK,
    TEST_WRITER_SK,
    FakeR2Bucket,
    FakeR2Client,
    _fast_retry_policy,
)

PREFIX = GAME_HISTORY_ARCHIVE_PREFIX + "/"
Hook = Callable[[str, dict[str, Any]], Any]


def configs(
    mode: str = "game_history", prefix: str = GAME_HISTORY_ARCHIVE_PREFIX
) -> tuple[R2ArchiveConfig, R2ArchiveConfig]:
    common: dict[str, Any] = {
        "mode": mode,
        "bucket": CANONICAL_ARCHIVE_BUCKET,
        "account_id": TEST_ACCOUNT_ID,
        "prefix": prefix,
        "retry_policy": _fast_retry_policy(),
    }
    reader = R2ArchiveConfig(
        access_key_id=TEST_READER_AK, secret_access_key=TEST_READER_SK, **common
    )
    writer = R2ArchiveConfig(
        access_key_id=TEST_WRITER_AK, secret_access_key=TEST_WRITER_SK, **common
    )
    validate_reader_writer_pair(reader, writer)
    return reader, writer


class Remote:
    """Fake bucket with optional Bucket Lock and separate reader and writer stores."""

    def __init__(
        self, *, locked: bool = False, bucket: FakeR2Bucket | None = None
    ) -> None:
        self.bucket = bucket or FakeR2Bucket(
            locked_prefixes=(PREFIX,) if locked else ()
        )
        self.put_keys: list[str] = []
        self.reader_cfg, self.writer_cfg = configs()

    def writer_store(self, hook: Hook | None = None) -> R2ArchiveStoreWriter:
        def record(op: str, kwargs: dict[str, Any]) -> Any:
            if op == "PutObject":
                self.put_keys.append(kwargs["Key"])
            return hook(op, kwargs) if hook else None

        return R2ArchiveStoreWriter(
            self.writer_cfg, client=FakeR2Client(self.bucket, hook=record)
        )

    def reader_store(self, hook: Hook | None = None) -> R2ArchiveStoreReader:
        return R2ArchiveStoreReader(
            self.reader_cfg, client=FakeR2Client(self.bucket, read_only=True, hook=hook)
        )

    def writer(
        self,
        *,
        max_bytes: int = 10_000_000,
        max_segment_bytes: int = 4096,
        hook: Hook | None = None,
        reader_hook: Hook | None = None,
    ) -> LedgerWriter:
        return LedgerWriter(
            self.writer_store(hook),
            LedgerConfig(
                max_ledger_bytes=max_bytes, max_segment_bytes=max_segment_bytes
            ),
            reader=self.reader_store(reader_hook),
        )

    def reader(self) -> LedgerReader:
        return LedgerReader(self.reader_store())

    def key(self, rel: str) -> str:
        return PREFIX + rel

    def ledger_keys(self) -> list[str]:
        return sorted(
            k.removeprefix(PREFIX) for k in self.bucket.objects if k.startswith(PREFIX)
        )

    def snapshot(self) -> dict[str, bytes]:
        return dict(self.bucket.objects)


def forecast(
    n: int = 1, *, run_ref: str = "run-a", spread: str | None = "-3.50"
) -> HistoryEvent:
    return build_forecast_recorded(
        season="2026",
        game_id=str(1000 + n),
        target="spread",
        model_id="TW-V2",
        model_version="2.0",
        run_ref=run_ref,
        values={"predicted_spread": spread, "predicted_total": None},
    )


def attestation(fc: HistoryEvent, locator: str = "bundle-1") -> HistoryEvent:
    return build_source_attestation(
        forecast_id=fc.payload["forecast_id"],
        axis="publication",
        status="ORIGINAL_PUBLISHED",
        locator=locator,
        digest="a" * 64,
    )


def game(n: int = 1, *, home: str = "Home U") -> HistoryEvent:
    return build_schedule_game(
        season="2026",
        game_id=str(1000 + n),
        fields={
            "home_team": home,
            "away_team": "Away State",
            "start_date": "2026-09-05T19:00:00Z",
        },
    )


def batch(count: int, *, start: int = 1) -> list[HistoryEvent]:
    """Distinct forecasts, each with its schedule row and one attestation."""
    events: list[HistoryEvent] = []
    for n in range(start, start + count):
        fc = forecast(n)
        events += [game(n), fc, attestation(fc)]
    return events


def scan_for_secrets(blobs: dict[str, bytes]) -> list[tuple[str, tuple[str, ...]]]:
    """Credential-shaped strings or local paths in any stored object, plus test creds."""
    test_secrets = re.compile(r"(WRITER|READER)_(ACCESS|SECRET)_KEY_SYNTHETIC")
    hits = []
    for key, data in sorted(blobs.items()):
        text = data.decode("utf-8", "replace")
        reasons = forbidden_text_reasons(text)
        if test_secrets.search(text):
            reasons += ("test_credential",)
        if reasons:
            hits.append((key, reasons))
    return hits
