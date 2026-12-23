"""Behavior tests for the serving-row export preservation path (synthetic data only)."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from cks_picks_cfb.season.archive import (
    CANONICAL_ARCHIVE_PREFIX,
    CANONICAL_MAX_SINGLE_PART_BLOB_BYTES,
    ArchiveAuthError,
    ArchiveIntegrityError,
    ArchivePathSafetyError,
    ArchiveResourceLimitError,
    ArchiveValidationError,
    R2ArchiveConfig,
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
    validate_reader_writer_pair,
)
from cks_picks_cfb.season.archive.r2_store import (
    ACTIONS_ARTIFACTS_ARCHIVE_PREFIX,
    SERVING_EXPORTS_ARCHIVE_PREFIX,
)
from cks_picks_cfb.season.archive.serving_exports import (
    COMMIT_MARKER_NAME,
    SENTINEL_NAME,
    ServingExportError,
    ServingExportSpec,
    build_serving_export_manifest,
    preflight_serving_export,
    preserve_serving_export,
    restore_serving_export,
    scan_sensitive_content,
    verify_serving_export_readback,
)
from scripts.ops import preserve_serving_exports as cli
from tests.test_season_archive_r2 import (
    CANONICAL_ARCHIVE_BUCKET,
    TEST_ACCOUNT_ID,
    TEST_READER_AK,
    TEST_READER_SK,
    TEST_WRITER_AK,
    TEST_WRITER_SK,
    FakeR2Bucket,
    FakeR2Client,
    _client_error,
    _fast_retry_policy,
)

EXPORT_PREFIX = "archives/serving-row-exports/v1/"
EXPORT_PATH = "artifacts/season/2026/prune-2026-12-13"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# Synthetic world: small export tree + matching pin files
# ---------------------------------------------------------------------------

SEASON_RELEASES_CSV = b"release_id,week\nr1,1\nr2,2\nr3,3\n"
CSV_FILES = {
    "preview/season_releases.csv": SEASON_RELEASES_CSV,
    "preview/season_release_games.csv": b"game_id,home\n1,A\n2,B\n",
    # Same bytes as the preview file: two files, one blob.
    "production/season_releases.csv": SEASON_RELEASES_CSV,
    "production/season_release_games.csv": b'game_id,home\n1,"A, Inc"\n',
}
AUX_FILES = {
    "prune.py": b"print('synthetic prune')\n",
    "preview/preflight.json": b'{"env": "preview", "phase": "preflight"}\n',
    "preview/after.json": b'{"env": "preview", "phase": "after"}\n',
    "production/preflight.json": b'{"env": "production", "phase": "preflight"}\n',
    "production/after.json": b'{"env": "production", "phase": "after"}\n',
}


def _rows(data: bytes) -> int:
    return len(list(csv.reader(io.StringIO(data.decode(), newline="")))) - 1


@dataclass
class World:
    repo_root: Path
    source_dir: Path
    spec: ServingExportSpec

    def path(self, rel: str) -> Path:
        return self.source_dir / rel

    def all_rels(self) -> list[str]:
        return sorted([*CSV_FILES, *AUX_FILES])


def make_world(
    tmp_path: Path,
    *,
    csv_files: dict[str, bytes] | None = None,
    aux_files: dict[str, bytes] | None = None,
    max_file_bytes: int = CANONICAL_MAX_SINGLE_PART_BLOB_BYTES,
    pinned_rows_delta: int = 0,
) -> World:
    csvs = CSV_FILES if csv_files is None else csv_files
    auxs = AUX_FILES if aux_files is None else aux_files
    repo = tmp_path / "repo"
    source = tmp_path / "export"
    for rel, data in {**csvs, **auxs}.items():
        target = source / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    envs: dict[str, Any] = {}
    for env in ("preview", "production"):
        envs[env] = {
            "release_ids": [f"{env}-season-2026-aaa", f"{env}-season-2026-bbb"],
            "files": [
                {
                    "filename": rel.split("/", 1)[1],
                    "sha256": _sha(data),
                    "size_bytes": len(data),
                    "data_rows": _rows(data) + pinned_rows_delta,
                }
                for rel, data in sorted(csvs.items())
                if rel.startswith(env + "/")
            ],
        }
    inventory = {
        "prune_exports": {"csv_export": {"path": EXPORT_PATH, "environments": envs}}
    }
    integrity = {
        "auxiliary_files": [
            {
                "path": f"{EXPORT_PATH}/{rel}",
                "sha256": _sha(data),
                "size_bytes": len(data),
            }
            for rel, data in sorted(auxs.items())
        ]
    }
    register = {
        "runs": [
            {
                "bindings": [
                    {
                        "binding_disposition": "CSV_ROW_EXPORT_PRESERVED",
                        "environment": env,
                        "release_id": rid,
                    }
                    for env in envs
                    for rid in envs[env]["release_ids"]
                ]
                + [
                    {
                        "binding_disposition": "METADATA_ONLY",
                        "environment": "preview",
                        "release_id": "other",
                    }
                ]
            }
        ]
    }
    repo.mkdir()
    pins: dict[str, str] = {}
    for name, doc in (
        ("inventory.json", inventory),
        ("integrity.json", integrity),
        ("register.json", register),
    ):
        raw = json.dumps(doc, sort_keys=True).encode()
        (repo / name).write_bytes(raw)
        pins[name] = _sha(raw)
    spec = ServingExportSpec(
        source_dir=source,
        inventory_report="inventory.json",
        inventory_sha256=pins["inventory.json"],
        integrity_report="integrity.json",
        integrity_sha256=pins["integrity.json"],
        disposition_register="register.json",
        max_file_bytes=max_file_bytes,
    )
    return World(repo, source, spec)


# ---------------------------------------------------------------------------
# Fake R2 wiring
# ---------------------------------------------------------------------------


def _configs(
    *, max_single_part: int = CANONICAL_MAX_SINGLE_PART_BLOB_BYTES
) -> tuple[R2ArchiveConfig, R2ArchiveConfig]:
    rp = _fast_retry_policy()
    common: dict[str, Any] = {
        "mode": "serving_exports",
        "bucket": CANONICAL_ARCHIVE_BUCKET,
        "account_id": TEST_ACCOUNT_ID,
        "prefix": SERVING_EXPORTS_ARCHIVE_PREFIX,
        "retry_policy": rp,
        "max_single_part_blob_bytes": max_single_part,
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
    """Writer + independent reader over one fake bucket, recording every PutObject."""

    def __init__(
        self,
        *,
        locked: bool = True,
        hook: Callable[[str, dict[str, Any]], Any] | None = None,
    ) -> None:
        self.bucket = FakeR2Bucket(locked_prefixes=(EXPORT_PREFIX,) if locked else ())
        self.put_keys: list[str] = []
        self.calls = 0
        self.extra_hook = hook

        def writer_hook(op: str, kwargs: dict[str, Any]) -> Any:
            self.calls += 1
            if op == "PutObject":
                assert kwargs["IfNoneMatch"] == "*", (
                    "every PutObject must be create-only"
                )
                self.put_keys.append(kwargs["Key"])
            if self.extra_hook is not None:
                return self.extra_hook(op, kwargs)
            return None

        reader_cfg, writer_cfg = _configs()
        self.writer = R2ArchiveStoreWriter(
            writer_cfg, client=FakeR2Client(self.bucket, hook=writer_hook)
        )
        self.reader = R2ArchiveStoreReader(
            reader_cfg, client=FakeR2Client(self.bucket, read_only=True)
        )


def _preserve(world: World, remote: Remote) -> Any:
    plan = preflight_serving_export(world.spec, world.repo_root)
    return preserve_serving_export(plan, remote.writer, remote.reader)


# ---------------------------------------------------------------------------
# Prefix isolation and mode gates
# ---------------------------------------------------------------------------


def _cfg(mode: str, prefix: str, **kw: Any) -> R2ArchiveConfig:
    return R2ArchiveConfig(
        mode=mode,  # type: ignore[arg-type]
        bucket=CANONICAL_ARCHIVE_BUCKET,
        account_id=TEST_ACCOUNT_ID,
        access_key_id=TEST_WRITER_AK,
        secret_access_key=TEST_WRITER_SK,
        prefix=prefix,
        retry_policy=_fast_retry_policy(),
        **kw,
    )


def test_serving_exports_mode_requires_exact_export_prefix() -> None:
    assert (
        _cfg("serving_exports", SERVING_EXPORTS_ARCHIVE_PREFIX).prefix
        == SERVING_EXPORTS_ARCHIVE_PREFIX
    )
    for bad in (
        CANONICAL_ARCHIVE_PREFIX,
        "rehearsal/n1b/test-run-01",
        SERVING_EXPORTS_ARCHIVE_PREFIX + "/x",
    ):
        with pytest.raises(ArchiveValidationError):
            _cfg("serving_exports", bad)


def test_canonical_and_rehearsal_cannot_target_export_prefix() -> None:
    with pytest.raises(ArchiveValidationError):
        _cfg("canonical", SERVING_EXPORTS_ARCHIVE_PREFIX)
    with pytest.raises(ArchiveValidationError):
        _cfg("rehearsal", SERVING_EXPORTS_ARCHIVE_PREFIX)


def test_serving_exports_mode_prohibits_multipart_and_caps_single_part() -> None:
    with pytest.raises(ArchiveValidationError):
        _cfg(
            "serving_exports",
            SERVING_EXPORTS_ARCHIVE_PREFIX,
            allow_multipart_uploads=True,
        )
    with pytest.raises(ArchiveValidationError):
        _cfg(
            "serving_exports",
            SERVING_EXPORTS_ARCHIVE_PREFIX,
            max_single_part_blob_bytes=CANONICAL_MAX_SINGLE_PART_BLOB_BYTES + 1,
        )
    remote = Remote()
    assert (
        remote.writer.single_part_only_max_blob_bytes
        == CANONICAL_MAX_SINGLE_PART_BLOB_BYTES
    )
    with pytest.raises(ArchiveValidationError):
        remote.writer._assert_multipart_allowed()


def test_from_env_defaults_prefix_per_mode() -> None:
    env = {
        "CFB_R2_ARCHIVE_READ_BUCKET": CANONICAL_ARCHIVE_BUCKET,
        "CFB_R2_ARCHIVE_READ_ACCOUNT_ID": TEST_ACCOUNT_ID,
        "CFB_R2_ARCHIVE_READ_ACCESS_KEY": TEST_READER_AK,
        "CFB_R2_ARCHIVE_READ_SECRET_KEY": TEST_READER_SK,
    }
    cfg = R2ArchiveConfig.reader_from_env(mode="serving_exports", env=env)
    assert cfg.prefix == SERVING_EXPORTS_ARCHIVE_PREFIX
    assert R2ArchiveConfig.reader_from_env(env=env).prefix == CANONICAL_ARCHIVE_PREFIX


def test_release_bundle_methods_refuse_in_serving_exports_mode() -> None:
    remote = Remote()
    sha = "0" * 64
    with pytest.raises(ArchiveValidationError):
        remote.reader.has_blob(sha)
    with pytest.raises(ArchiveValidationError):
        list(remote.reader.stream_blob(sha))
    with pytest.raises(ArchiveValidationError):
        remote.reader.read_archive_manifest_bytes("bundle-2026-" + "a" * 32)
    with pytest.raises(ArchiveValidationError):
        remote.reader.has_release_binding("preview", "preview-season-2026-aaa")
    with pytest.raises(ArchiveValidationError):
        remote.writer.store_gzip_blob_once([b"x"])
    with pytest.raises(ArchiveValidationError):
        remote.writer.publish_release_binding_once(
            "preview", "preview-season-2026-aaa", b"{}"
        )
    assert remote.bucket.objects == {}


def test_raw_object_methods_refuse_in_canonical_mode() -> None:
    cfg = _cfg("canonical", CANONICAL_ARCHIVE_PREFIX)
    bucket = FakeR2Bucket()
    writer = R2ArchiveStoreWriter(cfg, client=FakeR2Client(bucket))
    data = b"abc"
    with pytest.raises(ArchiveValidationError):
        writer.put_serving_export_object_once(
            "e/blobs/sha256/x", data, _sha(data), "text/csv"
        )
    with pytest.raises(ArchiveValidationError):
        writer.probe_serving_export_lock("e/_lock_sentinel.json", data)
    with pytest.raises(ArchiveValidationError):
        writer.read_serving_export_object("e/manifest.json", max_bytes=10)
    with pytest.raises(ArchiveValidationError):
        writer.list_serving_export_keys()
    assert bucket.objects == {}


# ---------------------------------------------------------------------------
# Single-part limit and create-only puts
# ---------------------------------------------------------------------------


def test_put_accepts_exactly_64_mib_and_rejects_one_more_with_zero_remote_calls() -> (
    None
):
    remote = Remote()
    exact = b"\0" * CANONICAL_MAX_SINGLE_PART_BLOB_BYTES
    assert (
        remote.writer.put_serving_export_object_once(
            "e/blobs/sha256/a", exact, _sha(exact), "text/csv"
        )
        == "created"
    )
    calls = remote.calls
    over = exact + b"\0"
    with pytest.raises(ArchiveResourceLimitError):
        remote.writer.put_serving_export_object_once(
            "e/blobs/sha256/b", over, _sha(over), "text/csv"
        )
    assert remote.calls == calls
    assert set(remote.bucket.objects) == {EXPORT_PREFIX + "e/blobs/sha256/a"}
    assert remote.bucket.multiparts == {}


def test_put_rejects_digest_mismatch_before_any_request() -> None:
    remote = Remote()
    with pytest.raises(ArchiveIntegrityError):
        remote.writer.put_serving_export_object_once(
            "e/blobs/sha256/a", b"abc", "0" * 64, "text/csv"
        )
    assert remote.calls == 0


def test_oversized_file_aborts_whole_export_before_any_write(tmp_path: Path) -> None:
    csvs = {
        **CSV_FILES,
        "production/season_release_games.csv": b"game_id\n" + b"1\n" * 40,
    }
    world = make_world(tmp_path, csv_files=csvs, max_file_bytes=64)
    remote = Remote()
    with pytest.raises(ArchiveResourceLimitError):
        _preserve(world, remote)
    assert remote.bucket.objects == {}
    assert remote.calls == 0


def test_every_put_is_create_only_and_full_preserve_writes_expected_keys(
    tmp_path: Path,
) -> None:
    world = make_world(tmp_path)
    remote = Remote()  # hook asserts IfNoneMatch == "*" on every PutObject
    receipt = _preserve(world, remote)
    plan = preflight_serving_export(world.spec, world.repo_root)
    assert {k.removeprefix(EXPORT_PREFIX) for k in remote.bucket.objects} == set(
        plan.planned_keys()
    )
    assert (
        receipt.blobs_created == len(plan.unique_digests) == len(world.all_rels()) - 1
    )
    assert receipt.lock_probe == "locked"


# ---------------------------------------------------------------------------
# Preflight: whole-export failures with zero remote calls
# ---------------------------------------------------------------------------


def _assert_preflight_fails(
    world: World, exc: type[Exception] = ServingExportError
) -> None:
    remote = Remote()
    with pytest.raises(exc):
        _preserve(world, remote)
    assert remote.calls == 0
    assert remote.bucket.objects == {}


def test_preflight_passes_and_reports_pinned_counts(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    plan = preflight_serving_export(world.spec, world.repo_root)
    assert len(plan.csv_files) == len(CSV_FILES)
    assert len(plan.aux_files) == len(AUX_FILES)
    assert (
        plan.environments["preview"]["served_binding_ids"]
        == plan.environments["preview"]["release_ids"]
    )


def test_preflight_rejects_extra_file(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    world.path("preview/extra.csv").write_bytes(b"a\n")
    _assert_preflight_fails(world)


def test_preflight_rejects_missing_file(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    world.path("production/after.json").unlink()
    _assert_preflight_fails(world)


def test_preflight_rejects_digest_mismatch_with_same_size(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    target = world.path("preview/season_release_games.csv")
    original = target.read_bytes()
    target.write_bytes(original.replace(b"A", b"Z"))
    _assert_preflight_fails(world)


def test_preflight_rejects_size_mismatch(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    world.path("prune.py").write_bytes(AUX_FILES["prune.py"] + b"#\n")
    _assert_preflight_fails(world)


def test_preflight_rejects_row_count_mismatch(tmp_path: Path) -> None:
    _assert_preflight_fails(make_world(tmp_path, pinned_rows_delta=1))


def test_preflight_rejects_symlink(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    target = world.path("prune.py")
    target.unlink()
    outside = tmp_path / "outside.py"
    outside.write_bytes(AUX_FILES["prune.py"])
    target.symlink_to(outside)
    _assert_preflight_fails(world, ArchivePathSafetyError)


def test_preflight_rejects_tampered_pin_file(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    with (world.repo_root / "inventory.json").open("ab") as fh:
        fh.write(b" ")
    _assert_preflight_fails(world)


def test_preflight_rejects_binding_ids_that_differ_from_inventory(
    tmp_path: Path,
) -> None:
    world = make_world(tmp_path)
    reg = world.repo_root / "register.json"
    reg.write_bytes(
        reg.read_bytes().replace(b"preview-season-2026-aaa", b"preview-season-2026-zzz")
    )
    _assert_preflight_fails(world)


# ---------------------------------------------------------------------------
# Sensitive-content scan
# ---------------------------------------------------------------------------

_SECRET_SAMPLES = {
    "uri_userinfo_credentials": "postgresql://" + "user:hunter22" + "@db.example.com/x",
    "neon_password_token": "npg_" + "AbCdEf123456",
    "aws_access_key_id": "AKIA" + "ABCDEFGHIJKLMNOP",
    "private_key_block": "-----BEGIN " + "RSA PRIVATE KEY-----",
    "github_token": "ghp_" + "abcdefghijklmnop",
    "github_fine_grained_token": "github_pat_" + "abcdefghijk",
    "anthropic_api_key": "sk-ant-" + "abcdefghijk",
    "password_assignment": "pass" + "word=abc",
    "bearer_token": "Bear" + "er abcdef",
    "absolute_local_path": "/Us" + "ers/someone/file",
}


@pytest.mark.parametrize("pattern_class", sorted(_SECRET_SAMPLES))
def test_scan_detects_each_pattern_class_without_echoing_match(
    pattern_class: str,
) -> None:
    sample = _SECRET_SAMPLES[pattern_class]
    findings = scan_sensitive_content(
        "a/b.csv", f"id,note\n1,{sample}\n".encode(), env={}
    )
    assert [
        (f.line, f.pattern_class) for f in findings if f.pattern_class == pattern_class
    ] == [(2, pattern_class)]
    assert all(sample not in repr(f) and sample not in f.describe() for f in findings)


def test_scan_detects_live_env_secret_value_without_printing_it() -> None:
    secret = "s3cr3t-value-0123456789"
    env = {
        "SOME_API_KEY": secret,
        "SHORT_TOKEN": "abc",
        "UNRELATED": "plain-value-123456",
    }
    findings = scan_sensitive_content(
        "x.json", f'{{"v": "{secret}"}}\n'.encode(), env=env
    )
    assert [f.pattern_class for f in findings] == ["environment_secret_value"]
    assert secret not in repr(findings) and secret not in findings[0].describe()
    assert (
        scan_sensitive_content("x.json", b"short abc plain-value-123456\n", env=env)
        == []
    )


def test_scan_ignores_clean_content_and_urls_with_home_segments() -> None:
    clean = b"id,url\n1,https://example.com/home/page\n2,plain text\n"
    assert scan_sensitive_content("c.csv", clean, env={}) == []


@pytest.mark.parametrize("where", ["csv", "aux"])
def test_sensitive_finding_blocks_export_before_any_write(
    tmp_path: Path, where: str
) -> None:
    leak = _SECRET_SAMPLES["neon_password_token"]
    csvs = dict(CSV_FILES)
    auxs = dict(AUX_FILES)
    if where == "csv":
        csvs["preview/season_release_games.csv"] = f"game_id,home\n1,{leak}\n".encode()
    else:
        auxs["preview/after.json"] = f'{{"dsn": "{leak}"}}\n'.encode()
    world = make_world(tmp_path, csv_files=csvs, aux_files=auxs)
    remote = Remote()
    with pytest.raises(ServingExportError) as info:
        _preserve(world, remote)
    assert leak not in str(info.value)
    assert "neon_password_token" in str(info.value)
    assert remote.calls == 0 and remote.bucket.objects == {}


def test_env_secret_in_export_blocks_preflight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "live-secret-value-98765"
    monkeypatch.setenv("SERVICE_API_KEY", secret)
    auxs = {**AUX_FILES, "prune.py": f"x = '{secret}'\n".encode()}
    world = make_world(tmp_path, aux_files=auxs)
    with pytest.raises(ServingExportError) as info:
        preflight_serving_export(world.spec, world.repo_root)
    assert secret not in str(info.value)


# ---------------------------------------------------------------------------
# Lock probe
# ---------------------------------------------------------------------------


def test_lock_probe_reports_locked_prefix() -> None:
    remote = Remote(locked=True)
    sentinel = b'{"s":1}\n'
    key = "prune-2026-12-13/" + SENTINEL_NAME
    remote.writer.put_serving_export_object_once(
        key, sentinel, _sha(sentinel), "application/json"
    )
    assert remote.writer.probe_serving_export_lock(key, sentinel) == "locked"


def test_lock_probe_reports_unlocked_and_unlocked_preserve_writes_only_sentinel(
    tmp_path: Path,
) -> None:
    world = make_world(tmp_path)
    remote = Remote(locked=False)
    with pytest.raises(ArchiveValidationError, match="not bucket-locked"):
        _preserve(world, remote)
    spec = world.spec
    assert set(remote.bucket.objects) == {EXPORT_PREFIX + spec.key(SENTINEL_NAME)}
    assert set(remote.put_keys) == {
        EXPORT_PREFIX + spec.key(SENTINEL_NAME)
    }  # never probes a data object


def test_lock_probe_fails_closed_on_other_errors_and_on_absent_sentinel() -> None:
    def deny(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "PutObject":
            raise _client_error("AccessDenied", 403, operation=op)
        return None

    remote = Remote(hook=deny)
    with pytest.raises(ArchiveAuthError):
        remote.writer.probe_serving_export_lock("e/" + SENTINEL_NAME, b"x")
    fresh = Remote()
    with pytest.raises(ArchiveIntegrityError):
        fresh.writer.probe_serving_export_lock("e/" + SENTINEL_NAME, b"x")


# ---------------------------------------------------------------------------
# Readback
# ---------------------------------------------------------------------------


def test_readback_with_fresh_reader_verifies_everything(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    _preserve(world, remote)
    reader_cfg, _ = _configs()
    fresh = R2ArchiveStoreReader(
        reader_cfg, client=FakeR2Client(remote.bucket, read_only=True)
    )
    result = verify_serving_export_readback(
        world.spec, fresh, repo_root=world.repo_root
    )
    assert result["files_verified"] == len(world.all_rels())
    assert result["blobs_verified"] == len(world.all_rels()) - 1
    assert result["manifest_sha256"] == _sha(
        build_serving_export_manifest(
            preflight_serving_export(world.spec, world.repo_root)
        )
    )


def test_readback_detects_corrupted_blob(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    _preserve(world, remote)
    victim = (
        EXPORT_PREFIX + f"prune-2026-12-13/blobs/sha256/{_sha(AUX_FILES['prune.py'])}"
    )
    remote.bucket.objects[victim] = b"corrupted"
    with pytest.raises(ArchiveIntegrityError):
        verify_serving_export_readback(
            world.spec, remote.reader, repo_root=world.repo_root
        )


def test_readback_detects_extra_and_missing_keys(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    _preserve(world, remote)
    extra = EXPORT_PREFIX + "prune-2026-12-13/blobs/sha256/" + "f" * 64
    remote.bucket.objects[extra] = b"stray"
    with pytest.raises(ArchiveIntegrityError, match="extra"):
        verify_serving_export_readback(
            world.spec, remote.reader, repo_root=world.repo_root
        )
    del remote.bucket.objects[extra]
    verify_serving_export_readback(world.spec, remote.reader, repo_root=world.repo_root)
    del remote.bucket.objects[EXPORT_PREFIX + world.spec.key(SENTINEL_NAME)]
    with pytest.raises(ArchiveIntegrityError, match="missing"):
        verify_serving_export_readback(
            world.spec, remote.reader, repo_root=world.repo_root
        )


def test_readback_detects_missing_blob(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    _preserve(world, remote)
    del remote.bucket.objects[
        EXPORT_PREFIX + f"prune-2026-12-13/blobs/sha256/{_sha(AUX_FILES['prune.py'])}"
    ]
    with pytest.raises(Exception, match="not found"):
        verify_serving_export_readback(
            world.spec, remote.reader, repo_root=world.repo_root
        )


def test_readback_checks_manifest_against_pins_not_just_itself(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    _preserve(world, remote)
    manifest_key = EXPORT_PREFIX + world.spec.key("manifest.json")
    forged = json.loads(remote.bucket.objects[manifest_key])
    forged["files"][0]["sha256"] = "0" * 64
    forged["files"][0]["blob_key"] = "blobs/sha256/" + "0" * 64
    forged_bytes = (
        json.dumps(forged, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode()
    remote.bucket.objects[manifest_key] = forged_bytes
    remote.bucket.objects[EXPORT_PREFIX + world.spec.key(COMMIT_MARKER_NAME)] = (
        f"{_sha(forged_bytes)}  manifest.json\n".encode()
    )
    with pytest.raises(ArchiveIntegrityError, match="pin"):
        verify_serving_export_readback(
            world.spec, remote.reader, repo_root=world.repo_root
        )


# ---------------------------------------------------------------------------
# Restore
# ---------------------------------------------------------------------------


def _tree(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_restore_rebuilds_byte_identical_tree(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    _preserve(world, remote)
    dest = tmp_path / "restored"
    result = restore_serving_export(world.spec, remote.reader, dest)
    assert result["files_restored"] == len(world.all_rels())
    assert _tree(dest) == _tree(world.source_dir)


def test_restore_accepts_existing_empty_dest_and_refuses_non_empty(
    tmp_path: Path,
) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    _preserve(world, remote)
    empty = tmp_path / "empty"
    empty.mkdir()
    restore_serving_export(world.spec, remote.reader, empty)
    with pytest.raises(ArchivePathSafetyError):
        restore_serving_export(world.spec, remote.reader, empty)


def test_restore_refuses_dest_inside_original_export(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    _preserve(world, remote)
    before = _tree(world.source_dir)
    with pytest.raises(ArchivePathSafetyError):
        restore_serving_export(world.spec, remote.reader, world.source_dir / "restored")
    with pytest.raises(ArchivePathSafetyError):
        restore_serving_export(world.spec, remote.reader, world.source_dir)
    assert _tree(world.source_dir) == before


@pytest.mark.parametrize(
    "bad_path", ["../escape.csv", "/abs/escape.csv", "a/../../b.csv"]
)
def test_restore_rejects_traversal_and_absolute_paths_in_manifest(
    tmp_path: Path, bad_path: str
) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    _preserve(world, remote)
    manifest_key = EXPORT_PREFIX + world.spec.key("manifest.json")
    doc = json.loads(remote.bucket.objects[manifest_key])
    doc["files"][0]["relative_path"] = bad_path
    forged = (json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n").encode()
    remote.bucket.objects[manifest_key] = forged
    remote.bucket.objects[EXPORT_PREFIX + world.spec.key(COMMIT_MARKER_NAME)] = (
        f"{_sha(forged)}  manifest.json\n".encode()
    )
    dest = tmp_path / "dest"
    with pytest.raises(ArchivePathSafetyError):
        restore_serving_export(world.spec, remote.reader, dest)
    assert not (tmp_path / "escape.csv").exists()
    assert not any(dest.rglob("*")) if dest.exists() else True


# ---------------------------------------------------------------------------
# Idempotency, partial failure, ambiguity, conflicts
# ---------------------------------------------------------------------------


def test_full_rerun_creates_nothing_and_manifest_bytes_are_identical(
    tmp_path: Path,
) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    first = _preserve(world, remote)
    snapshot = dict(remote.bucket.objects)
    second = _preserve(world, remote)
    assert first.blobs_created > 0
    assert (second.sentinel, second.manifest, second.commit_marker) == (
        "verified_existing",
    ) * 3
    assert (
        second.blobs_created == 0
        and second.blobs_verified_existing == first.blobs_created
    )
    assert remote.bucket.objects == snapshot
    assert first.manifest_sha256 == second.manifest_sha256
    plan = preflight_serving_export(world.spec, world.repo_root)
    assert build_serving_export_manifest(plan) == build_serving_export_manifest(plan)


def test_manifest_has_no_timestamps_or_absolute_paths_and_documents_provenance(
    tmp_path: Path,
) -> None:
    world = make_world(tmp_path)
    plan = preflight_serving_export(world.spec, world.repo_root)
    manifest = build_serving_export_manifest(plan)
    text = manifest.decode()
    assert str(tmp_path) not in text and "/Users/" not in text
    assert manifest.endswith(b"\n")
    doc = json.loads(manifest)
    assert doc["schema"] == "serving_row_export_manifest_v1"
    assert doc["is_release_bundle"] is False and doc["export_date"] == "2026-12-13"
    by_path = {f["relative_path"]: f for f in doc["files"]}
    assert (
        by_path["preview/season_releases.csv"]["digest_provenance"]["kind"]
        == "committed"
    )
    assert by_path["preview/season_releases.csv"]["data_rows"] == 3
    assert by_path["prune.py"]["digest_provenance"]["kind"] == "baseline"
    assert (
        by_path["prune.py"]["environment"] is None
        and by_path["prune.py"]["data_rows"] is None
    )
    assert (
        by_path["prune.py"]["blob_key"] == f"blobs/sha256/{_sha(AUX_FILES['prune.py'])}"
    )


def test_partial_failure_then_rerun_completes_and_marker_gates_completeness(
    tmp_path: Path,
) -> None:
    world = make_world(tmp_path)
    state = {"puts": 0}

    def fail_on_fourth_put(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "PutObject":
            state["puts"] += 1
            if state["puts"] == 4:
                raise _client_error("AccessDenied", 403, operation=op)
        return None

    remote = Remote(hook=fail_on_fourth_put)
    with pytest.raises(ArchiveAuthError):
        _preserve(world, remote)
    assert (
        len(remote.bucket.objects) == 2
    )  # sentinel + first blob; 4th put (second blob) failed
    with pytest.raises(ServingExportError, match="incomplete"):
        verify_serving_export_readback(
            world.spec, remote.reader, repo_root=world.repo_root
        )

    remote.extra_hook = None
    receipt = _preserve(world, remote)
    assert receipt.blobs_verified_existing == 1
    verify_serving_export_readback(world.spec, remote.reader, repo_root=world.repo_root)


def test_commit_marker_is_written_last(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    _preserve(world, remote)
    assert remote.put_keys[0].endswith(
        SENTINEL_NAME
    )  # sentinel first (probe re-puts it second)
    assert remote.put_keys[-1].endswith(COMMIT_MARKER_NAME)
    assert remote.put_keys[-2].endswith("manifest.json")


def test_empty_etag_ambiguity_resolves_by_readback_when_object_landed() -> None:
    state: dict[str, Any] = {}

    def land_then_empty_etag(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "PutObject" and not state:
            state["done"] = True
            remote.bucket.objects[kwargs["Key"]] = kwargs["Body"]
            return {"ETag": ""}
        return None

    remote = Remote(hook=land_then_empty_etag)
    data = b"abc,def\n"
    outcome = remote.writer.put_serving_export_object_once(
        "e/blobs/sha256/x", data, _sha(data), "text/csv"
    )
    assert outcome == "verified_existing"
    assert remote.bucket.objects[EXPORT_PREFIX + "e/blobs/sha256/x"] == data


def test_empty_etag_with_absent_object_retries_and_creates() -> None:
    state = {"n": 0}

    def empty_once(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "PutObject":
            state["n"] += 1
            if state["n"] == 1:
                return {"ETag": ""}
        return None

    remote = Remote(hook=empty_once)
    data = b"abc,def\n"
    assert (
        remote.writer.put_serving_export_object_once(
            "e/blobs/sha256/x", data, _sha(data), "text/csv"
        )
        == "created"
    )
    assert state["n"] == 2


def test_conflicting_existing_object_raises_integrity_error_even_under_lock() -> None:
    for locked in (True, False):
        remote = Remote(locked=locked)
        remote.bucket.objects[EXPORT_PREFIX + "e/blobs/sha256/x"] = b"different bytes"
        data = b"abc,def\n"
        with pytest.raises(ArchiveIntegrityError):
            remote.writer.put_serving_export_object_once(
                "e/blobs/sha256/x", data, _sha(data), "text/csv"
            )
        assert (
            remote.bucket.objects[EXPORT_PREFIX + "e/blobs/sha256/x"]
            == b"different bytes"
        )


def test_preserve_refuses_unexpected_preexisting_objects(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    remote.bucket.objects[EXPORT_PREFIX + "prune-2026-12-13/stray.txt"] = b"x"
    with pytest.raises(ArchiveIntegrityError, match="unexpected"):
        _preserve(world, remote)
    assert remote.put_keys == []


def test_preserve_aborts_if_source_changes_after_preflight(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    plan = preflight_serving_export(world.spec, world.repo_root)
    world.path("production/season_release_games.csv").write_bytes(
        b'game_id,home\n1,"B, Inc"\n'
    )
    remote = Remote()
    with pytest.raises(ArchiveIntegrityError, match="changed"):
        preserve_serving_export(plan, remote.writer, remote.reader)
    assert not any(
        k.endswith(("manifest.json", COMMIT_MARKER_NAME)) for k in remote.bucket.objects
    )


# ---------------------------------------------------------------------------
# Original export untouched
# ---------------------------------------------------------------------------


def _fingerprint(root: Path) -> dict[str, tuple[int, str]]:
    return {
        p.relative_to(root).as_posix(): (p.stat().st_mtime_ns, _sha(p.read_bytes()))
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_original_export_is_untouched_by_preflight_preserve_and_restore(
    tmp_path: Path,
) -> None:
    world = make_world(tmp_path)
    before = _fingerprint(world.source_dir)
    entries_before = sorted(p.as_posix() for p in world.source_dir.rglob("*"))
    remote = Remote()
    _preserve(world, remote)
    restore_serving_export(world.spec, remote.reader, tmp_path / "restored")
    assert _fingerprint(world.source_dir) == before
    assert sorted(p.as_posix() for p in world.source_dir.rglob("*")) == entries_before


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _cli_args(world: World, *extra: str) -> list[str]:
    return [
        "--repo-root",
        str(world.repo_root),
        "--source-dir",
        str(world.source_dir),
        "--inventory-report",
        world.spec.inventory_report,
        "--inventory-sha256",
        world.spec.inventory_sha256,
        "--integrity-report",
        world.spec.integrity_report,
        "--integrity-sha256",
        world.spec.integrity_sha256,
        "--disposition-register",
        world.spec.disposition_register,
        *extra,
    ]


def test_cli_dry_run_writes_sanitized_receipt_without_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in list(os.environ):
        if name.startswith("CFB_R2"):
            monkeypatch.delenv(name)
    monkeypatch.setattr(
        cli, "R2ArchiveConfig", None, raising=True
    )  # any config access would explode: dry run must not touch R2
    world = make_world(tmp_path)
    receipt_path = tmp_path / "out" / "receipt.json"
    assert cli.main(_cli_args(world, "--dry-run", "--receipt", str(receipt_path))) == 0
    receipt = json.loads(receipt_path.read_text())
    assert receipt["mode"] == "dry_run"
    assert receipt["committed_file_count"] == len(CSV_FILES) and receipt[
        "baseline_file_count"
    ] == len(AUX_FILES)
    assert receipt["csv_total_bytes"] == sum(map(len, CSV_FILES.values()))
    assert receipt["auxiliary_total_bytes"] == sum(map(len, AUX_FILES.values()))
    assert receipt["sensitive_scan"] == "clean"
    assert receipt["max_file_size_bytes"] == max(
        map(len, {**CSV_FILES, **AUX_FILES}.values())
    )
    assert len(receipt["manifest_sha256"]) == 64 and receipt["planned_keys"]
    text = receipt_path.read_text()
    assert str(tmp_path) not in text and str(world.source_dir) not in text
    capsys.readouterr()


def test_cli_refuses_conflicting_modes_and_restore_without_write(
    tmp_path: Path,
) -> None:
    world = make_world(tmp_path)
    assert cli.main(_cli_args(world, "--dry-run", "--verify-only")) == 2
    assert cli.main(_cli_args(world, "--restore-to", str(tmp_path / "r"))) == 2


# ---------------------------------------------------------------------------
# actions_artifacts mode (second raw-object mode) and generic method names
# ---------------------------------------------------------------------------


def _actions_remote() -> tuple[
    R2ArchiveStoreWriter, R2ArchiveStoreReader, FakeR2Bucket
]:
    bucket = FakeR2Bucket(locked_prefixes=(ACTIONS_ARTIFACTS_ARCHIVE_PREFIX,))
    common: dict[str, Any] = {
        "mode": "actions_artifacts",
        "bucket": CANONICAL_ARCHIVE_BUCKET,
        "account_id": TEST_ACCOUNT_ID,
        "prefix": ACTIONS_ARTIFACTS_ARCHIVE_PREFIX,
        "retry_policy": _fast_retry_policy(),
    }
    writer = R2ArchiveStoreWriter(
        R2ArchiveConfig(
            access_key_id=TEST_WRITER_AK, secret_access_key=TEST_WRITER_SK, **common
        ),
        client=FakeR2Client(bucket),
    )
    reader = R2ArchiveStoreReader(
        R2ArchiveConfig(
            access_key_id=TEST_READER_AK, secret_access_key=TEST_READER_SK, **common
        ),
        client=FakeR2Client(bucket, read_only=True),
    )
    return writer, reader, bucket


def test_actions_artifacts_mode_requires_exact_prefix() -> None:
    assert (
        _cfg("actions_artifacts", ACTIONS_ARTIFACTS_ARCHIVE_PREFIX).prefix
        == ACTIONS_ARTIFACTS_ARCHIVE_PREFIX
    )
    for bad in (
        SERVING_EXPORTS_ARCHIVE_PREFIX,
        CANONICAL_ARCHIVE_PREFIX,
        "rehearsal/n1b/test-run-01",
        ACTIONS_ARTIFACTS_ARCHIVE_PREFIX + "/x",
    ):
        with pytest.raises(ArchiveValidationError):
            _cfg("actions_artifacts", bad)


def test_raw_object_modes_reject_each_others_and_other_prefixes() -> None:
    with pytest.raises(ArchiveValidationError):
        _cfg("serving_exports", ACTIONS_ARTIFACTS_ARCHIVE_PREFIX)
    for mode in ("canonical", "rehearsal"):
        with pytest.raises(ArchiveValidationError):
            _cfg(mode, ACTIONS_ARTIFACTS_ARCHIVE_PREFIX)


def test_actions_artifacts_mode_prohibits_multipart() -> None:
    with pytest.raises(ArchiveValidationError):
        _cfg(
            "actions_artifacts",
            ACTIONS_ARTIFACTS_ARCHIVE_PREFIX,
            allow_multipart_uploads=True,
        )


def test_from_env_defaults_actions_artifacts_prefix() -> None:
    env = {
        "CFB_R2_ARCHIVE_READ_BUCKET": CANONICAL_ARCHIVE_BUCKET,
        "CFB_R2_ARCHIVE_READ_ACCOUNT_ID": TEST_ACCOUNT_ID,
        "CFB_R2_ARCHIVE_READ_ACCESS_KEY": TEST_READER_AK,
        "CFB_R2_ARCHIVE_READ_SECRET_KEY": TEST_READER_SK,
    }
    cfg = R2ArchiveConfig.reader_from_env(mode="actions_artifacts", env=env)
    assert cfg.prefix == ACTIONS_ARTIFACTS_ARCHIVE_PREFIX


def test_release_bundle_methods_refuse_in_actions_artifacts_mode() -> None:
    writer, reader, bucket = _actions_remote()
    with pytest.raises(ArchiveValidationError):
        reader.has_blob("0" * 64)
    with pytest.raises(ArchiveValidationError):
        reader.read_archive_manifest_bytes("bundle-2026-" + "a" * 32)
    with pytest.raises(ArchiveValidationError):
        writer.store_gzip_blob_once([b"x"])
    with pytest.raises(ArchiveValidationError):
        writer.publish_release_binding_once("preview", "preview-season-2026-aaa", b"{}")
    assert bucket.objects == {}


def test_generic_raw_object_methods_work_in_actions_artifacts_mode() -> None:
    writer, reader, bucket = _actions_remote()
    data = b'{"a":1}\n'
    key = "run-1/_lock_sentinel.json"
    assert (
        writer.put_raw_object_once(key, data, _sha(data), "application/json")
        == "created"
    )
    assert (
        writer.put_raw_object_once(key, data, _sha(data), "application/json")
        == "verified_existing"
    )
    assert writer.probe_raw_object_lock(key, data) == "locked"
    assert reader.read_raw_object(key, max_bytes=100) == data
    assert reader.list_raw_object_keys("run-1") == (key,)
    assert all(k.startswith(ACTIONS_ARTIFACTS_ARCHIVE_PREFIX) for k in bucket.objects)


def test_legacy_serving_export_method_names_still_work() -> None:
    remote = Remote(locked=True)
    data = b"abc"
    key = "e/blobs/x"
    assert (
        remote.writer.put_serving_export_object_once(key, data, _sha(data), "text/csv")
        == "created"
    )
    assert remote.writer.probe_serving_export_lock(key, data) == "locked"
    assert remote.reader.read_serving_export_object(key, max_bytes=10) == data
    assert remote.reader.list_serving_export_keys("e") == (key,)
    assert remote.reader.list_raw_object_keys("e") == (key,)
