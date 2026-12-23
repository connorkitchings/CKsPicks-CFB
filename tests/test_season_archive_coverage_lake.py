# ruff: noqa: N803
from __future__ import annotations

import hashlib
import json

import pytest

from cks_picks_cfb.season.archive import coverage_lake as cl
from cks_picks_cfb.season.archive.coverage_sources import CoverageSourceError

BUCKET = "lake-prod"
HELD_KEY = "lake/silver/dataset=byplay/version=abc/data.parquet"
OPEN_KEY = "lake/silver/dataset=games/version=ok/data.parquet"


class _ClientError(Exception):
    def __init__(self, code: str) -> None:
        self.response = {"Error": {"Code": code}}


class _Body:
    def __init__(self, data: bytes) -> None:
        self._d, self.closed = data, False

    def read(self, n: int = -1) -> bytes:
        out, self._d = (self._d, b"") if n < 0 else (self._d[:n], self._d[n:])
        return out

    def close(self) -> None:
        self.closed = True


class FakeS3:
    def __init__(self, objects: dict[tuple[str, str], bytes]) -> None:
        self.objects, self.calls, self.page = dict(objects), [], 2

    def head_object(self, Bucket, Key):
        self.calls.append(("head", Bucket, Key))
        if (Bucket, Key) not in self.objects:
            raise _ClientError("404")
        data = self.objects[(Bucket, Key)]
        return {
            "ContentLength": len(data),
            "ETag": f'"{len(data)}"',
            "LastModified": "t0",
        }

    def list_objects_v2(self, Bucket, Prefix, ContinuationToken=None):
        self.calls.append(("list", Bucket, Prefix))
        keys = sorted(
            k for (b, k) in self.objects if b == Bucket and k.startswith(Prefix)
        )
        start = int(ContinuationToken or 0)
        page = keys[start : start + self.page]
        more = start + self.page < len(keys)
        return {
            "Contents": [
                {
                    "Key": k,
                    "Size": len(self.objects[(Bucket, k)]),
                    "ETag": "e",
                    "LastModified": "t0",
                }
                for k in page
            ],
            "IsTruncated": more,
            "NextContinuationToken": str(start + self.page) if more else None,
        }

    def get_object(self, Bucket, Key):
        self.calls.append(("get", Bucket, Key))
        data = self.objects[(Bucket, Key)]
        return {"Body": _Body(data), "ContentLength": len(data)}

    def put_object(self, **kw):  # must never be reachable
        raise AssertionError("write")

    def gets(self) -> list:
        return [c for c in self.calls if c[0] == "get"]


def _reason(excinfo) -> str:
    return str(excinfo.value)


@pytest.fixture
def fake():
    return FakeS3(
        {
            (BUCKET, HELD_KEY): b"held",
            (BUCKET, OPEN_KEY): b"hello world",
            (BUCKET, "x/a"): b"1",
        }
    )


@pytest.fixture
def reader(fake):
    return cl.LakeReader(fake, {"prod": BUCKET}, cl.DenySet([HELD_KEY]))


def uri(key: str, bucket: str = BUCKET, scheme: str = "s3") -> str:
    return f"{scheme}://{bucket}/{key}"


# ---- URI parsing


@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        ("", "lake_uri_malformed"),
        ("bucket/key", "lake_uri_malformed"),
        ("s3://lake-prod", "lake_uri_malformed"),
        ("s3://lake-prod/a/../b", "lake_uri_relative_escape"),
        ("s3://lake-prod/./b", "lake_uri_relative_escape"),
        ("s3://lake-prod/a//b", "lake_uri_relative_escape"),
        ("s3://lake-prod/a\\b", "lake_uri_relative_escape"),
        ("s3://lake-prod/a\nb", "lake_uri_relative_escape"),
        ("s3://lake-prod/%2e%2e/b", "lake_uri_relative_escape"),
        ("S3://lake-prod/k", "lake_uri_scheme_ambiguous"),
        ("https://lake-prod/k", "lake_uri_scheme_ambiguous"),
        ("s3://u@lake-prod/k", "lake_uri_scheme_ambiguous"),
        ("s3://lake-prod/k?x=1", "lake_uri_scheme_ambiguous"),
        ("s3://lake-prod/k#f", "lake_uri_scheme_ambiguous"),
        ("s3://r2://lake-prod/k", "lake_uri_scheme_ambiguous"),
        ("s3:///k", "lake_uri_bucket_ambiguous"),
        ("s3://Lake-Prod/k", "lake_uri_bucket_ambiguous"),
        ("s3://lake_prod/k", "lake_uri_bucket_ambiguous"),
        ("s3://lake-prod/lake-prod/k", "lake_uri_bucket_ambiguous"),
    ],
)
def test_parse_lake_uri_bad_inputs_are_refused(bad, reason):
    with pytest.raises(CoverageSourceError) as e:
        cl.parse_lake_uri(bad)
    assert _reason(e) == reason


def test_parse_lake_uri_accepts_s3_and_r2():
    assert cl.parse_lake_uri("s3://lake-prod/a/b") == ("lake-prod", "a/b")
    assert cl.parse_lake_uri("r2://lake-prod/a/b") == ("lake-prod", "a/b")


def test_non_lake_bucket_refused_on_every_operation(reader, fake):
    other = uri("k", "other-bucket")
    for call in (reader.head, reader.list, reader.read_bytes, reader.stream_sha256):
        with pytest.raises(CoverageSourceError) as e:
            call(other)
        assert _reason(e) == "lake_bucket_not_allowed"
    assert fake.calls == []


def test_two_branches_may_share_a_bucket(fake):
    r = cl.LakeReader(fake, {"prod": BUCKET, "preview": BUCKET}, cl.DenySet([HELD_KEY]))
    assert r.authorized_buckets == {BUCKET}
    assert r.read_bytes(uri(OPEN_KEY)) == b"hello world"


def test_empty_or_invalid_bucket_config_refused(fake):
    for buckets in ({}, {"a": "Bad_Bucket"}):
        with pytest.raises(CoverageSourceError):
            cl.LakeReader(fake, buckets, cl.DenySet([HELD_KEY]))


# ---- deny set / GET choke point


def _all_get_paths(reader, u):
    return [
        lambda: reader.get_bounded(u, 100),
        lambda: reader.stream_sha256(u),
        lambda: reader.read_bytes(u),
        lambda: reader.stream_sha256(u)[0],  # simulated pin-hash call
        lambda: reader.get_bounded(u, 10**6),  # simulated receipt fetch
    ]


def test_held_key_refused_on_every_get_path(reader, fake):
    for scheme in ("s3", "r2"):
        for call in _all_get_paths(reader, uri(HELD_KEY, scheme=scheme)):
            with pytest.raises(CoverageSourceError) as e:
                call()
            assert _reason(e) == "lake_object_held"
    assert fake.gets() == []


def test_held_match_is_exact_and_case_sensitive(reader):
    assert uri(HELD_KEY) in reader._deny
    assert uri(HELD_KEY.upper().replace("LAKE", "lake")) not in reader._deny


def test_head_and_list_on_held_keys_still_work(reader, fake):
    meta = reader.head(uri(HELD_KEY))
    assert meta is not None and meta.size == 4
    listed, complete = reader.list(uri("lake/silver/dataset=byplay/"))
    assert [m.key for m in listed] == [HELD_KEY] and complete
    assert fake.gets() == []


def test_missing_deny_set_file_refuses_all_gets(fake, tmp_path):
    deny = cl.load_deny_set(tmp_path / "nope.json", "0" * 64)
    assert deny.unavailable_reason == "lake_deny_set_unavailable"
    r = cl.LakeReader(fake, {"p": BUCKET}, deny)
    for call in _all_get_paths(r, uri(OPEN_KEY)):
        with pytest.raises(CoverageSourceError) as e:
            call()
        assert _reason(e) == "lake_deny_set_unavailable"
    assert fake.gets() == []


def test_tampered_deny_set_refuses_all_gets(fake, tmp_path):
    p = tmp_path / "inv.json"
    p.write_text(json.dumps({"releases": {}}))
    deny = cl.load_deny_set(p, "0" * 64)
    assert deny.unavailable_reason == "lake_deny_set_mismatch"
    r = cl.LakeReader(fake, {"p": BUCKET}, deny)
    for call in _all_get_paths(r, uri(OPEN_KEY)):
        with pytest.raises(CoverageSourceError) as e:
            call()
        assert _reason(e) == "lake_deny_set_mismatch"
    assert fake.gets() == []


def test_deny_set_extraction_from_synthetic_inventory(tmp_path):
    doc = {
        "releases": {
            "r1": {
                "revision_pins": [{"uri": "lake/a", "source": None}],
                "model_pins": [
                    {"uri": "m/b", "source": "lab-source:m/b2"},
                    {"uri": "m/c", "source": "git:abc"},
                ],
                "market": {"quote_version": "v1"},
            }
        }
    }
    p = tmp_path / "inv.json"
    raw = json.dumps(doc).encode()
    p.write_bytes(raw)
    deny = cl.load_deny_set(p, hashlib.sha256(raw).hexdigest())
    assert deny.keys == {
        "lake/a",
        "m/b",
        "m/b2",
        "m/c",
        "lake/silver/dataset=market_quotes/version=v1/data.parquet",
    }


def test_malformed_but_hashed_inventory_is_unavailable(tmp_path):
    p = tmp_path / "inv.json"
    raw = b'{"releases": {"r": {}}}'
    p.write_bytes(raw)
    deny = cl.load_deny_set(p, hashlib.sha256(raw).hexdigest())
    assert deny.unavailable_reason == "lake_deny_set_unavailable"


def test_real_inventory_loads_with_pin_and_holds_pins():
    deny = cl.load_deny_set()
    if not cl.REBUILD_INVENTORY_PATH.exists():
        pytest.skip("inventory evidence not present")
    assert deny.unavailable_reason is None
    assert "rebuild/6a/6a-rebuild-w6-20261012-r2/ratings/terminal.parquet" in deny.keys


# ---- reads, hashing, bounds


def test_stream_sha256_matches_and_mismatch_is_detectable_by_caller(reader):
    digest, size = reader.stream_sha256(uri(OPEN_KEY))
    assert (digest, size) == (hashlib.sha256(b"hello world").hexdigest(), 11)
    assert digest != hashlib.sha256(b"other").hexdigest()


def test_get_bounded_too_large_by_content_length_and_by_read(fake):
    r = cl.LakeReader(fake, {"p": BUCKET}, cl.DenySet([HELD_KEY]))
    with pytest.raises(CoverageSourceError) as e:
        r.get_bounded(uri(OPEN_KEY), 5)
    assert _reason(e) == "lake_get_too_large"
    original = fake.get_object
    fake.get_object = lambda **kw: {**original(**kw), "ContentLength": None}
    with pytest.raises(CoverageSourceError) as e:
        r.get_bounded(uri(OPEN_KEY), 5)
    assert _reason(e) == "lake_get_too_large"
    assert r.get_bounded(uri(OPEN_KEY), 11) == b"hello world"


def test_read_bytes_uses_constructor_default_cap(fake):
    r = cl.LakeReader(fake, {"p": BUCKET}, cl.DenySet(), default_max_bytes=3)
    with pytest.raises(CoverageSourceError) as e:
        r.read_bytes(uri(OPEN_KEY))
    assert _reason(e) == "lake_get_too_large"


def test_head_missing_is_none_and_other_errors_raise(fake):
    r = cl.LakeReader(fake, {"p": BUCKET}, cl.DenySet())
    assert r.head(uri("absent")) is None

    def boom(**kw):
        raise _ClientError("AccessDenied")

    fake.head_object = boom
    with pytest.raises(CoverageSourceError) as e:
        r.head(uri(OPEN_KEY))
    assert _reason(e) == "lake_head_failed"


def test_list_paginates_and_flags_incomplete(fake):
    r = cl.LakeReader(fake, {"p": BUCKET}, cl.DenySet())
    fake.objects.update({(BUCKET, f"p/{i}"): b"x" for i in range(5)})
    listed, complete = r.list(uri("p/"))
    assert len(listed) == 5 and complete

    def boom(**kw):
        raise _ClientError("500")

    fake.list_objects_v2 = boom
    assert r.list(uri("p/"))[1] is False


def test_no_write_methods_exposed(reader):
    forbidden = ("put", "delete", "copy", "upload", "create", "write", "set", "remove")
    for obj in (reader, reader._client):
        names = [n for n in dir(obj) if not n.startswith("__")]
        assert not [n for n in names if n.lstrip("_").startswith(forbidden)]
    assert not hasattr(reader._client, "put_object")


# ---- access log & snapshots


def test_access_log_records_refused_attempts(reader):
    with pytest.raises(CoverageSourceError):
        reader.read_bytes(uri(HELD_KEY))
    with pytest.raises(CoverageSourceError):
        reader.head("s3://lake-prod/../x")
    reader.read_bytes(uri(OPEN_KEY))
    log = reader.accessed_objects()
    assert [(r.op, r.ok, r.reason) for r in log] == [
        ("get", False, "lake_object_held"),
        ("head", False, "lake_uri_relative_escape"),
        ("get", True, ""),
    ]
    assert reader.accessed_object_uris() == [uri(OPEN_KEY)]


def test_snapshot_diff_added_removed_changed_and_not_in_before(fake):
    r = cl.LakeReader(fake, {"p": BUCKET}, cl.DenySet())
    before = cl.snapshot_for_run(r, [uri("x/")], [uri("y/known")])
    assert r.accessed_objects() == []  # snapshotting is not logged
    fake.objects[(BUCKET, "x/b")] = b"new"  # added under covered prefix
    del fake.objects[(BUCKET, "x/a")]  # removed
    fake.objects[(BUCKET, "y/known")] = b"appeared"  # HEAD said absent before
    fake.objects[(BUCKET, OPEN_KEY)] = b"dyn"
    r.read_bytes(uri(OPEN_KEY))  # dynamically discovered
    after = cl.snapshot_for_run(r, [uri("x/")], [uri("y/known")])
    diff = cl.diff_snapshots(before, after)
    assert diff.added == (uri("x/b"), uri("y/known"))
    assert diff.removed == (uri("x/a"),)
    assert diff.not_in_before == ()
    assert diff.verified_at_read == (uri(OPEN_KEY),)
    assert diff.changed == () and not diff.clean
    json.dumps(diff.to_json())
    json.dumps(after.to_json())


def test_snapshot_diff_changed_fields_and_incomplete_note(fake):
    r = cl.LakeReader(fake, {"p": BUCKET}, cl.DenySet())
    before = cl.snapshot_objects(r, [uri("x/a")])
    fake.objects[(BUCKET, "x/a")] = b"longer"
    after = cl.snapshot_objects(r, [uri("x/a")])
    assert cl.diff_snapshots(before, after).changed == ((uri("x/a"), ("size", "etag")),)
    fake.list_objects_v2 = lambda **kw: (_ for _ in ()).throw(_ClientError("500"))
    bad = cl.snapshot_prefixes(r, [uri("x/")])
    assert cl.diff_snapshots(bad, after).incomplete == (f"before:{uri('x/')}",)


# ---- client


def test_build_lake_client_requires_all_three_credentials():
    for env in (
        {},
        {"CFB_R2_LAKE_READ_ACCOUNT_ID": "a", "CFB_R2_LAKE_READ_ACCESS_KEY": "b"},
    ):
        with pytest.raises(CoverageSourceError) as e:
            cl.build_lake_client(env)
        assert _reason(e) == "lake_credentials_missing"


# ---- read verification (HEAD before and after every GET)


class ShiftingS3(FakeS3):
    """FakeS3 whose object changes at a chosen call number."""

    def __init__(self, objects, *, change_on: str, key: str):
        super().__init__(objects)
        self.change_on, self.key, self.heads = change_on, key, 0

    def _mutate(self):
        self.objects[(BUCKET, self.key)] = b"mutated-content"

    def head_object(self, Bucket, Key):  # noqa: N803
        self.heads += 1
        if self.change_on == "second_head" and self.heads == 2:
            self._mutate()
        return super().head_object(Bucket, Key)

    def get_object(self, Bucket, Key):  # noqa: N803
        resp = super().get_object(Bucket, Key)
        if self.change_on == "get":
            self._mutate()
            resp = {**resp, "ETag": '"other"', "ContentLength": len(b"mutated-content")}
        return resp


def _shifting(change_on):
    return ShiftingS3(
        {(BUCKET, OPEN_KEY): b"hello world"}, change_on=change_on, key=OPEN_KEY
    )


def test_read_heads_before_and_after_get_and_logs_metadata(fake, reader):
    assert reader.read_bytes(uri(OPEN_KEY)) == b"hello world"
    assert [c[0] for c in fake.calls] == ["head", "get", "head"]
    (rec,) = reader.accessed_objects()
    assert rec.before is not None and rec.after == rec.before
    assert rec.before.size == len(b"hello world")
    assert rec.to_json()["before"]["etag"] == rec.before.etag
    assert reader.read_verified_uris() == [uri(OPEN_KEY)]
    assert reader.read_verified_count() == 1
    assert reader.changed_during_read_uris() == []


def test_stream_sha256_is_also_verified(fake, reader):
    digest, total = reader.stream_sha256(uri(OPEN_KEY))
    assert total == 11 and len(digest) == 64
    assert [c[0] for c in fake.calls] == ["head", "get", "head"]


def test_absent_object_is_not_fetched(fake, reader):
    with pytest.raises(CoverageSourceError) as e:
        reader.read_bytes(uri("lake/missing"))
    assert _reason(e) == "lake_object_absent"
    assert fake.gets() == []
    assert reader.accessed_objects()[0].reason == "lake_object_absent"


def test_held_key_refused_before_any_head(fake, reader):
    with pytest.raises(CoverageSourceError) as e:
        reader.read_bytes(uri(HELD_KEY))
    assert _reason(e) == "lake_object_held"
    assert fake.calls == []


def test_change_between_head_and_get_raises_and_returns_no_data():
    fake = _shifting("get")
    r = cl.LakeReader(fake, {"p": BUCKET}, cl.DenySet())
    for call in (r.read_bytes, r.stream_sha256):
        with pytest.raises(CoverageSourceError) as e:
            call(uri(OPEN_KEY))
        assert _reason(e) == "lake_object_changed_during_read"
    assert r.changed_during_read_uris() == [uri(OPEN_KEY)]
    assert r.read_verified_count() == 0


@pytest.mark.parametrize("method", ["read_bytes", "stream_sha256"])
def test_change_after_read_raises_and_returns_no_data(method):
    fake = _shifting("second_head")
    r = cl.LakeReader(fake, {"p": BUCKET}, cl.DenySet())
    with pytest.raises(CoverageSourceError) as e:
        getattr(r, method)(uri(OPEN_KEY))
    assert _reason(e) == "lake_object_changed_during_read"
    (rec,) = r.accessed_objects()
    assert not rec.ok and rec.before != rec.after
    assert r.changed_during_read_uris() == [uri(OPEN_KEY)]


def test_snapshot_diff_marks_object_changed_after_read_as_changed(fake):
    r = cl.LakeReader(fake, {"p": BUCKET}, cl.DenySet())
    before = cl.snapshot_for_run(r, [uri("x/")])
    fake.objects[(BUCKET, OPEN_KEY)] = b"v1"
    r.read_bytes(uri(OPEN_KEY))
    fake.objects[(BUCKET, OPEN_KEY)] = b"v2-longer"
    after = cl.snapshot_for_run(r, [uri("x/")])
    diff = cl.diff_snapshots(before, after)
    assert diff.verified_at_read == ()
    assert diff.changed and diff.changed[0][0] == uri(OPEN_KEY)
    assert "size" in diff.changed[0][1] and not diff.clean


def test_not_in_before_only_for_keys_never_read(fake):
    r = cl.LakeReader(fake, {"p": BUCKET}, cl.DenySet())
    before = cl.snapshot_for_run(r, [uri("x/")])
    after = cl.snapshot_for_run(r, [uri("x/")], [uri(OPEN_KEY)])  # HEADed, not read
    diff = cl.diff_snapshots(before, after)
    assert diff.not_in_before == (uri(OPEN_KEY),) and diff.verified_at_read == ()
