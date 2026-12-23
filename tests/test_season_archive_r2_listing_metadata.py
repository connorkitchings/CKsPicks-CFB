"""``list_object_metadata_under_rel_prefix``: read-only listing with full keys and metadata."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from cks_picks_cfb.season.archive.errors import ArchiveTransportError
from cks_picks_cfb.season.archive.r2_store import (
    CANONICAL_ARCHIVE_PREFIX,
    R2ArchiveStoreReader,
)
from tests.test_season_archive_r2 import _make_pair_configs


class _ListingClient:
    """Paginating list-only client; any other operation is a test failure."""

    def __init__(self, contents, page=2, broken_token=False):
        self.contents, self.page, self.broken_token = contents, page, broken_token
        self.calls: list[dict] = []

    def list_objects_v2(self, **kw):
        self.calls.append(kw)
        keys = [c for c in self.contents if c["Key"].startswith(kw["Prefix"])]
        start = int(kw.get("ContinuationToken") or 0)
        more = start + self.page < len(keys)
        resp = {"Contents": keys[start : start + self.page], "IsTruncated": more}
        if more and not self.broken_token:
            resp["NextContinuationToken"] = str(start + self.page)
        return resp

    def __getattr__(self, name):  # head/get/put must never be used by a listing
        raise AssertionError(f"unexpected client call: {name}")


def _reader(client) -> R2ArchiveStoreReader:
    cfg, _ = _make_pair_configs(mode="canonical", prefix=CANONICAL_ARCHIVE_PREFIX)
    return R2ArchiveStoreReader(cfg, client=client)


P = CANONICAL_ARCHIVE_PREFIX


def test_listing_returns_full_keys_with_metadata_across_pages() -> None:
    when = datetime(2026, 12, 1, tzinfo=UTC)
    contents = [
        {"Key": f"{P}/b/2", "Size": 7, "ETag": '"e2"', "LastModified": when},
        {"Key": f"{P}/a/1", "Size": 3},
        {"Key": f"{P}/c/3", "Size": 1, "ETag": '"e3"', "LastModified": "t3"},
        {"Key": "archives/other/x", "Size": 9},
    ]
    client = _ListingClient(contents)
    listed = _reader(client).list_object_metadata_under_rel_prefix("")
    assert [r["key"] for r in listed] == [f"{P}/a/1", f"{P}/b/2", f"{P}/c/3"]
    assert listed[0] == {
        "key": f"{P}/a/1", "size": 3, "etag": None, "last_modified": None,
    }  # fmt: skip
    assert (
        listed[1]["etag"] == '"e2"' and listed[1]["last_modified"] == when.isoformat()
    )
    assert listed[2]["last_modified"] == "t3"
    assert len(client.calls) == 2 and all(c["Prefix"] == f"{P}/" for c in client.calls)


def test_listing_under_a_relative_prefix_is_scoped() -> None:
    client = _ListingClient(
        [{"Key": f"{P}/a/1", "Size": 1}, {"Key": f"{P}/ab/2", "Size": 1}]
    )
    listed = _reader(client).list_object_metadata_under_rel_prefix("a")
    assert [r["key"] for r in listed] == [f"{P}/a/1"]


def test_truncated_listing_without_a_token_fails() -> None:
    client = _ListingClient(
        [{"Key": f"{P}/k{i}", "Size": 1} for i in range(5)], broken_token=True
    )
    with pytest.raises(ArchiveTransportError):
        _reader(client).list_object_metadata_under_rel_prefix("")


def test_out_of_prefix_keys_are_refused() -> None:
    class Rogue(_ListingClient):
        def list_objects_v2(self, **kw):
            return {
                "Contents": [{"Key": "elsewhere/x", "Size": 1}],
                "IsTruncated": False,
            }

    with pytest.raises(ArchiveTransportError):
        _reader(Rogue([])).list_object_metadata_under_rel_prefix("")
