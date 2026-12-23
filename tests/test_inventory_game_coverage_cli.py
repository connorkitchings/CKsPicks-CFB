"""CLI tests for the A1 additions: preflight, Neon role labeling, snapshots, partitions."""

from __future__ import annotations

import contextlib
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest

from cks_picks_cfb.ops.credential_scope import SCOPES
from cks_picks_cfb.season.archive import coverage_lake as cl
from scripts.ops import inventory_game_coverage as cli
from tests.test_season_archive_coverage import (
    LAKE_BUCKET,
    AllPinsOk,
    FakeR2Bucket,
    parquet,
    publish_bundle,
    r2_reader,
    sha,
    src,
    write_offline_world,
)
from tests.test_season_archive_coverage_lake import FakeS3

REPO = Path(__file__).resolve().parents[1]
FIXTURE_WORLD = (
    REPO
    / "session_logs/2026-12-22/01-step14-phase1-synthetic-coverage-fixture-world.json"
)
LAKE_SECRETS = {
    "CFB_R2_LAKE_READ_ACCOUNT_ID": "acct1234567890",
    "CFB_R2_LAKE_READ_ACCESS_KEY": "access-key-value-xyz",
    "CFB_R2_LAKE_READ_SECRET_KEY": "secret-key-value-xyz",
}
BUCKETS = {
    "CFB_R2_BUCKET": "lake-prod",
    "CFB_R2_PREVIEW_BUCKET": "lake-preview",
    "CFB_R2_SOURCE_BUCKET": "lake-source",
}
ROLES = {"preview": "cks_preview_pipeline", "production": "cks_prod_pipeline"}


class FakeCursor:
    def __init__(self, role: str) -> None:
        self.role, self.sql, self.statements = role, "", []

    def __enter__(self) -> FakeCursor:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: Any = None) -> None:
        self.sql = sql
        self.statements.append(sql)

    def fetchone(self) -> tuple[Any, ...]:
        if "session_user" in self.sql:
            return (self.role, self.role)
        if "default_transaction_read_only" in self.sql:
            return ("on", "on")
        return (123456,)

    def fetchall(self) -> list[tuple[Any, ...]]:
        return [("public", "b_table", 1, 2, 3), ("public", "a_table", 4, 5, 6)]


class FakeConn:
    read_only = True

    def __init__(self, role: str) -> None:
        self.role, self.cursors = role, []

    def cursor(self) -> FakeCursor:
        self.cursors.append(FakeCursor(self.role))
        return self.cursors[-1]

    def rollback(self) -> None:
        return None


def patch_neon(monkeypatch, roles: dict[str, str | None]) -> None:
    @contextlib.contextmanager
    def opener(environment: str):
        role = roles[environment]
        yield FakeConn(role) if role else None

    monkeypatch.setattr(cli, "open_neon_connection", opener)


@pytest.fixture
def live_env(monkeypatch):
    monkeypatch.setenv(cli.SCOPE_ENV_VAR, cli.LIVE_SCOPE)
    for name, value in (LAKE_SECRETS | BUCKETS).items():
        monkeypatch.setenv(name, value)
    patch_neon(monkeypatch, dict(ROLES))
    deny_key = min(cl.load_deny_set().keys)
    fake = FakeS3({("lake-prod", deny_key): b"held"})
    monkeypatch.setattr(
        cli,
        "make_held_key_client",
        lambda: cl.LakeReader(
            fake,
            {r: BUCKETS[v] for r, v in cli.LAKE_BUCKET_ENV.items()},
            cl.load_deny_set(),
        ),
    )
    return fake


def run_preflight(capsys) -> tuple[int, dict[str, str]]:
    code = cli.main(["--preflight"])
    return code, json.loads(capsys.readouterr().out)


# ------------------------------------------------------------------------------ preflight


def test_preflight_passes_with_every_check_ok_and_prints_no_values(
    live_env, capsys
) -> None:
    code, checks = run_preflight(capsys)
    assert code == 0
    assert set(checks) == {
        "scope", "deny_set", "lake_credentials", "bucket_variables",
        "bucket_mapping", "neon_preview", "neon_production", "lake_head_probe",
    }  # fmt: skip
    assert set(checks.values()) == {"ok"}
    assert {c[0] for c in live_env.calls} == {"head"}  # HEAD only, never a GET


def test_preflight_accepts_one_shared_bucket_for_every_role(
    live_env, monkeypatch, capsys
) -> None:
    for name in BUCKETS:
        monkeypatch.setenv(name, "shared-lake")
    monkeypatch.setattr(
        cli,
        "make_held_key_client",
        lambda: cl.LakeReader(
            live_env, {"production": "shared-lake"}, cl.load_deny_set()
        ),
    )
    code, checks = run_preflight(capsys)
    assert code == 0 and checks["bucket_mapping"] == "ok"


def test_preflight_output_contains_no_secret_values(
    live_env, capsys, monkeypatch
) -> None:
    monkeypatch.delenv(cli.SCOPE_ENV_VAR)
    code, checks = run_preflight(capsys)
    assert code == 1
    assert checks["scope"] == "scope_not_inventory_read"
    out = json.dumps(checks)
    assert all(v not in out for v in LAKE_SECRETS.values())


def break_scope(mp):
    mp.delenv(cli.SCOPE_ENV_VAR)


def break_deny(mp):
    mp.setattr(
        cli.cl, "load_deny_set", lambda: cl.UnavailableDenySet("lake_deny_set_mismatch")
    )


def break_credentials(mp):
    mp.delenv("CFB_R2_LAKE_READ_SECRET_KEY")


def break_bucket(mp):
    mp.delenv("CFB_R2_SOURCE_BUCKET")


def break_url(mp):
    patch_neon(mp, {"preview": "cks_preview_pipeline", "production": None})


def break_role(mp):
    patch_neon(
        mp, {"preview": "cks_preview_migrator", "production": "cks_prod_pipeline"}
    )


@pytest.mark.parametrize(
    ("breaker", "check", "code"),
    [
        (break_scope, "scope", "scope_not_inventory_read"),
        (break_deny, "deny_set", "lake_deny_set_mismatch"),
        (break_credentials, "lake_credentials", "lake_credentials_missing"),
        (break_bucket, "bucket_variables", "missing:CFB_R2_SOURCE_BUCKET"),
        (break_url, "neon_production", "neon_url_missing"),
        (break_role, "neon_preview", "neon_identity_wrong_role"),
    ],
)
def test_preflight_failure_reports_a_reason_code_and_exits_nonzero(
    live_env, monkeypatch, capsys, breaker, check, code
) -> None:
    breaker(monkeypatch)
    status, checks = run_preflight(capsys)
    assert status == 1
    assert checks[check] == code


def test_preflight_head_probe_failure_is_a_reason_code(
    live_env, monkeypatch, capsys
) -> None:
    class Failing(FakeS3):
        def head_object(self, Bucket, Key):  # noqa: N803
            raise Exception("boom")  # noqa: TRY002

    failing = Failing({})
    monkeypatch.setattr(
        cli,
        "make_held_key_client",
        lambda: cl.LakeReader(failing, {"production": "lake-prod"}, cl.load_deny_set()),
    )
    status, checks = run_preflight(capsys)
    assert status == 1 and checks["lake_head_probe"] == "lake_head_failed"


def test_preflight_never_runs_without_the_required_env(monkeypatch, capsys) -> None:
    for name in (*LAKE_SECRETS, *BUCKETS, cli.SCOPE_ENV_VAR):
        monkeypatch.delenv(name, raising=False)
    patch_neon(monkeypatch, {"preview": None, "production": None})
    status, checks = run_preflight(capsys)
    assert status == 1
    assert checks["bucket_mapping"] == "lake_bucket_config_invalid"
    assert checks["lake_head_probe"] == "probe_prerequisites_failed"


# ------------------------------------------------------------- scope and forbidden secrets


def test_inventory_read_scope_allowlists_lake_read_and_bucket_names_by_exact_name() -> (
    None
):
    scope = SCOPES["inventory-read"]
    for name in (*LAKE_SECRETS, *BUCKETS):
        assert scope.allows(name)
    for name in (
        "CFB_R2_LAKE_READ_EXTRA", "CFB_R2_LAKE_WRITE_SECRET_KEY",
        "CFB_R2_BUCKET_EXTRA", "CFB_R2_ACCESS_KEY",
    ):  # fmt: skip
        assert not scope.allows(name)


def test_live_forbidden_secrets_include_the_lake_read_values(monkeypatch) -> None:
    for name, value in LAKE_SECRETS.items():
        monkeypatch.setenv(name, value)
    secrets = cli.live_forbidden_secrets()
    assert set(LAKE_SECRETS.values()) <= set(secrets)


def test_make_held_key_client_builds_a_reader_from_lake_read_credentials_only(
    monkeypatch,
) -> None:
    for name in LAKE_SECRETS:
        monkeypatch.delenv(name, raising=False)
    for name, value in BUCKETS.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(src.CoverageSourceError, match="^lake_credentials_missing$"):
        cli.make_held_key_client()
    monkeypatch.setattr(cli.cl, "build_lake_client", lambda env: FakeS3({}))
    reader = cli.make_held_key_client()
    assert reader.authorized_buckets == set(BUCKETS.values())


# --------------------------------------------------------------------------------- F4


def test_a_migrator_like_database_url_is_never_labeled_production(
    tmp_path, monkeypatch, capsys
) -> None:
    bucket = FakeR2Bucket()
    publish_bundle(tmp_path, bucket)
    monkeypatch.setenv(cli.SCOPE_ENV_VAR, cli.LIVE_SCOPE)
    for name, value in BUCKETS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(cli, "make_archive_reader", lambda: r2_reader(bucket))
    monkeypatch.setattr(
        cli,
        "make_held_key_client",
        lambda: cl.LakeReader(FakeS3({}), {"production": "lake-prod"}, cl.DenySet()),
    )
    patch_neon(monkeypatch, {"preview": None, "production": "cks_preview_migrator"})
    out = tmp_path / "out"
    assert cli.main(["--confirm-read-only-live", "--out-dir", str(out)]) == 1
    assert "neon_identity_wrong_role" in capsys.readouterr().err
    assert not out.exists()


def test_neon_write_counters_use_read_only_views_and_are_sorted() -> None:
    conn = FakeConn("cks_prod_pipeline")
    counters = cli.neon_write_counters(conn)
    assert counters["database_size_bytes"] == 123456
    assert counters["tables"]["public.a_table"] == {
        "n_tup_ins": 4, "n_tup_upd": 5, "n_tup_del": 6,
    }  # fmt: skip
    statements = " ".join(conn.cursors[0].statements)
    assert "pg_database_size" in statements and "pg_stat_user_tables" in statements
    assert not any(
        w in statements.upper() for w in ("INSERT ", "UPDATE ", "DELETE ", "SET ")
    )


# ------------------------------------------------------------ live outputs and snapshots


def live_world(tmp_path: Path, monkeypatch, roles=None):
    bucket = FakeR2Bucket()
    publish_bundle(tmp_path, bucket)
    monkeypatch.setenv(cli.SCOPE_ENV_VAR, cli.LIVE_SCOPE)
    for name, value in BUCKETS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(cli, "make_archive_reader", lambda: r2_reader(bucket))
    lake = FakeS3({("lake-prod", "held/week9"): b"x"})
    monkeypatch.setattr(
        cli,
        "make_held_key_client",
        lambda: cl.LakeReader(
            lake,
            {"production": "lake-prod", "preview": "lake-preview"},
            cl.DenySet(("deny/me",)),
        ),
    )
    patch_neon(monkeypatch, roles or {"preview": None, "production": None})
    original = src.archive_adapter
    monkeypatch.setattr(
        src,
        "archive_adapter",
        lambda bundles, universe, **kw: original(
            bundles,
            universe,
            **{**kw, "lake": AllPinsOk(bundles), "lake_bucket": LAKE_BUCKET},
        ),
    )
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"e2_held_keys": {"held/week9": [[2026, 1]]}}))
    return config, lake


def test_live_run_writes_snapshot_diff_and_separate_execution_metadata(
    tmp_path, monkeypatch
) -> None:
    config, _ = live_world(tmp_path, monkeypatch)
    calls: list[list[str]] = []

    def gh(args):
        calls.append(list(args))
        return json.dumps({"workflow_runs": [], "artifacts": []})

    outs = []
    for name in ("o1", "o2"):
        out = tmp_path / name
        argv = [
            "--confirm-read-only-live",
            "--offline-config",
            str(config),
            "--out-dir",
            str(out),
        ]
        assert cli.main(argv, gh_runner=gh) == 0
        outs.append(out)
    diff = json.loads((outs[0] / cli.SNAPSHOT_DIFF_NAME).read_text())
    assert diff["clean"] is True and diff["incomplete"] == []
    meta = json.loads((outs[0] / cli.EXECUTION_METADATA_NAME).read_text())
    assert {
        "started_at",
        "finished_at",
        "neon_write_counters",
        "actions_artifacts",
    } <= set(meta)
    assert meta["lake_objects_accessed"] >= 1  # the HEAD of the held key
    # Deterministic content is identical across reruns; only execution metadata differs.
    for name in (cli.INVENTORY_NAME, cli.SNAPSHOT_DIFF_NAME, cli.REPORT_NAME):
        assert (outs[0] / name).read_bytes() == (outs[1] / name).read_bytes()
    assert calls and all(c[0] == "api" for c in calls)


def test_dynamically_read_keys_missing_from_the_before_snapshot_are_reported(
    tmp_path, monkeypatch
) -> None:
    config, lake = live_world(tmp_path, monkeypatch)
    lake.objects[("lake-prod", "lake/silver/extra.parquet")] = b"x"
    real = cli.gather

    def gather_and_read(*args, **kw):
        kw["lake_reader"].head("s3://lake-prod/lake/silver/extra.parquet")
        return real(*args, **kw)

    monkeypatch.setattr(cli, "gather", gather_and_read)
    out = tmp_path / "out"
    argv = [
        "--confirm-read-only-live",
        "--offline-config",
        str(config),
        "--out-dir",
        str(out),
    ]
    assert cli.main(argv, gh_runner=lambda a: "{}") == 0
    diff = json.loads((out / cli.SNAPSHOT_DIFF_NAME).read_text())
    assert diff["not_in_before"] == ["s3://lake-prod/lake/silver/extra.parquet"]


# ------------------------------------------------------------------------ actions metadata


def _artifact(name: str, **extra: Any) -> dict[str, Any]:
    return {
        "name": name,
        "size_in_bytes": 5,
        "created_at": "2026-12-02",
        "expires_at": "2027-03-02",
        "expired": False,
        "digest": "sha256:" + "a" * 64,
        "archive_download_url": "https://x/zip",
        **extra,
    }


def test_actions_metadata_is_listing_only_and_never_requests_a_download() -> None:
    requested: list[list[str]] = []

    def gh(args):
        requested.append(list(args))
        endpoint = args[1]
        if endpoint.startswith("repos/{owner}/{repo}/actions/workflows/"):
            return json.dumps({"workflow_runs": [{"id": 7}, {"id": 8}]})
        if "/runs/7/artifacts" in endpoint:
            return json.dumps({"artifacts": [_artifact("b")]})
        return json.dumps({"artifacts": []})

    meta = cli.fetch_actions_metadata(gh)
    assert [a["name"] for a in meta["artifacts"]] == ["b"]
    assert set(meta["artifacts"][0]) == {
        "name", "size_in_bytes", "created_at", "expires_at", "expired", "digest",
    }  # fmt: skip
    assert meta["complete"] is True
    assert meta["runs_scanned"] == 2 and meta["runs_without_artifacts"] == 1
    flat = json.dumps(requested) + json.dumps(meta)
    assert "/zip" not in flat and "archive_download_url" not in flat
    assert all(a[0] == "api" and len(a) == 2 for a in requested)
    assert any("weekly-season-update.yml" in a[1] for a in requested)
    assert all(cli._GH_ENDPOINT.fullmatch(a[1]) for a in requested)


def test_actions_listing_completes_beyond_five_pages_of_runs_and_artifacts() -> None:
    n_runs, per_run = 650, 130  # 7 pages of runs; 2 pages of artifacts on run 1

    def page(items: list[Any], endpoint: str) -> list[Any]:
        n = int(endpoint.rsplit("page=", 1)[1])
        return items[(n - 1) * 100 : n * 100]

    def gh(args):
        endpoint = args[1]
        if endpoint.startswith("repos/{owner}/{repo}/actions/workflows/"):
            runs = [{"id": i} for i in range(1, n_runs + 1)]
            return json.dumps({"workflow_runs": page(runs, endpoint)})
        if "/runs/1/artifacts" in endpoint:
            arts = [_artifact(f"a{i:03d}") for i in range(per_run)]
            return json.dumps({"artifacts": page(arts, endpoint)})
        return json.dumps({"artifacts": []})

    meta = cli.fetch_actions_metadata(gh)
    assert meta["complete"] is True
    assert meta["runs_scanned"] == n_runs
    assert len(meta["artifacts"]) == per_run
    assert meta["runs_without_artifacts"] == n_runs - 1


def test_actions_listing_hitting_the_page_cap_is_incomplete(monkeypatch) -> None:
    monkeypatch.setattr(cli, "_GH_MAX_PAGES", 2)

    def gh(args):
        if args[1].startswith("repos/{owner}/{repo}/actions/workflows/"):
            return json.dumps({"workflow_runs": [{"id": i} for i in range(100)]})
        return json.dumps({"artifacts": []})

    assert cli.fetch_actions_metadata(gh)["complete"] is False


@pytest.mark.parametrize(
    "endpoint",
    [
        "repos/{owner}/{repo}/actions/artifacts/5/zip",
        "repos/{owner}/{repo}/actions/artifacts/5/zip?per_page=100&page=1",
        "repos/{owner}/{repo}/actions/artifacts?per_page=100&page=1",
        "repos/{owner}/{repo}/actions/runs/1/logs",
        "repos/{owner}/{repo}/actions/runs/1/logs?per_page=100&page=1",
        "repos/{owner}/{repo}/actions/runs/x/artifacts?per_page=100&page=1",
        "repos/{owner}/{repo}/actions/runs/1/artifacts/zip?per_page=100&page=1",
        "https://api.github.com/repos/o/r/actions/artifacts?per_page=100&page=1",
    ],
)
def test_non_listing_endpoints_are_refused_before_any_request(endpoint) -> None:
    def gh(args):
        raise AssertionError("must not be called")

    with pytest.raises(src.CoverageSourceError, match="^gh_endpoint_not_metadata$"):
        cli._gh_get(gh, endpoint)


def test_actions_metadata_failure_is_a_reason_code() -> None:
    def gh(args):
        raise OSError("/Users/someone/secret path")

    meta = cli.fetch_actions_metadata(gh)
    assert meta["error"] == "gh_unavailable" and meta["artifacts"] == []


# --------------------------------------------------------------------------- partitions


def fixture_document() -> dict[str, Any]:
    return json.loads(FIXTURE_WORLD.read_text())


def test_inventory_below_the_threshold_is_one_file() -> None:
    document = fixture_document()
    files = cli.inventory_files(document, 10**9)
    assert set(files) == {cli.INVENTORY_NAME}


def test_inventory_above_the_threshold_is_partitioned_per_season_with_digests() -> None:
    document = fixture_document()
    files = cli.inventory_files(document, 100)
    assert cli.INVENTORY_NAME not in files
    manifest = json.loads(files[cli.INVENTORY_MANIFEST_NAME])
    assert {p["season"] for p in manifest["partitions"]} == {None, 2025, 2026}
    assert "game-coverage-inventory.season-2025.json" in files
    for part in manifest["partitions"]:
        body = files[part["name"]]
        assert part["sha256"] == hashlib.sha256(body.encode()).hexdigest()
        assert part["bytes"] == len(body.encode())
    # Reassembly reproduces the logical document byte for byte.
    core = json.loads(files[cli.INVENTORY_CORE_NAME])
    games = [
        g
        for p in manifest["partitions"]
        if p["season"] is not None
        for g in json.loads(files[p["name"]])["games"]
    ]
    rebuilt = cli.cov.canonical_json(core | {"games": games})
    assert (
        hashlib.sha256(rebuilt.encode()).hexdigest()
        == manifest["logical_document_sha256"]
    )
    assert files == cli.inventory_files(document, 100)  # deterministic


def test_cli_partitions_with_a_flag_and_replaces_stale_files(tmp_path, capsys) -> None:
    config = write_offline_world(tmp_path)
    out = tmp_path / "out"
    base = ["--offline-config", str(config), "--out-dir", str(out)]
    assert cli.main([*base, "--partition-bytes", "1"]) == 0
    names = {p.name for p in out.glob("game-coverage-inventory*.json")}
    assert cli.INVENTORY_MANIFEST_NAME in names and cli.INVENTORY_NAME not in names
    assert cli.main(base) == 0
    names = {p.name for p in out.glob("game-coverage-inventory*.json")}
    assert names == {cli.INVENTORY_NAME}
    assert cli.main([*base, "--partition-bytes", "0"]) == 2
    assert not list(out.glob(".*"))  # atomic writes leave no temporary files


# ---------------------------------------------------------------------------- offline


def test_offline_mode_still_uses_local_files_and_no_lake_reader(
    tmp_path, monkeypatch
) -> None:
    config = write_offline_world(tmp_path)

    def boom():
        raise AssertionError("offline must not build a lake reader")

    monkeypatch.setattr(cli, "make_held_key_client", boom)
    out = tmp_path / "out"
    assert cli.main(["--offline-config", str(config), "--out-dir", str(out)]) == 0
    assert not (out / cli.SNAPSHOT_DIFF_NAME).exists()
    assert not (out / cli.EXECUTION_METADATA_NAME).exists()


# ------------------------------------------------- archive snapshots and unsuccessful runs


def _live_argv(config: Path, out: Path) -> list[str]:
    return [
        "--confirm-read-only-live", "--offline-config", str(config),
        "--out-dir", str(out),
    ]  # fmt: skip


SERVING_KEY = "archives/serving-row-exports/v1/export-1/manifest.json"


def test_archive_snapshot_covers_both_prefixes_and_every_accessed_key(
    tmp_path, monkeypatch
) -> None:
    config, _ = live_world(tmp_path, monkeypatch)
    out = tmp_path / "out"
    assert cli.main(_live_argv(config, out), gh_runner=lambda a: "{}") == 0
    doc = json.loads((out / cli.ARCHIVE_SNAPSHOT_DIFF_NAME).read_text())
    assert doc["clean"] is True and doc["incomplete"] == []
    assert doc["prefixes"] == [
        "s3://" + doc["prefixes"][0].split("/")[2] + "/archives/season-releases/v1/",
        "s3://"
        + doc["prefixes"][0].split("/")[2]
        + "/archives/serving-row-exports/v1/",
    ]
    assert doc["accessed_objects"] and doc["accessed_not_snapshotted"] == []
    meta = json.loads((out / cli.EXECUTION_METADATA_NAME).read_text())
    assert meta["successful"] is True and meta["unsuccessful_reasons"] == []
    assert meta["archive_objects_accessed"] == len(doc["accessed_objects"])
    assert "lake_objects_read_verified" in meta
    assert "verified_at_read" in json.loads((out / cli.SNAPSHOT_DIFF_NAME).read_text())


def _mutating_gather(monkeypatch, mutate):
    real = cli.gather

    def gather_and_mutate(*args, **kw):
        result = real(*args, **kw)
        mutate(kw)
        return result

    monkeypatch.setattr(cli, "gather", gather_and_mutate)


@pytest.mark.parametrize("which", ["release_added", "serving_added", "release_resized"])
def test_archive_change_during_the_run_fails_after_writing_all_outputs(
    tmp_path, monkeypatch, capsys, which
) -> None:
    config, _ = live_world(tmp_path, monkeypatch)
    store = cli.make_archive_reader()._client.store

    def mutate(kw):
        if which == "release_added":
            store.objects["archives/season-releases/v1/zz/new"] = b"n"
        elif which == "serving_added":
            store.objects[SERVING_KEY] = b"n"
        else:
            key = sorted(k for k in store.objects if "season-releases/v1/" in k)[0]
            store.objects[key] = store.objects[key] + b"!"

    _mutating_gather(monkeypatch, mutate)
    out = tmp_path / "out"
    assert cli.main(_live_argv(config, out), gh_runner=lambda a: "{}") == 1
    assert "archive_changed_during_run" in capsys.readouterr().err
    for name in (
        cli.INVENTORY_NAME, cli.REPORT_NAME, cli.SNAPSHOT_DIFF_NAME,
        cli.ARCHIVE_SNAPSHOT_DIFF_NAME, cli.EXECUTION_METADATA_NAME,
    ):  # fmt: skip
        assert (out / name).exists()
    doc = json.loads((out / cli.ARCHIVE_SNAPSHOT_DIFF_NAME).read_text())
    assert doc["clean"] is False and (doc["added"] or doc["changed"] or doc["removed"])
    meta = json.loads((out / cli.EXECUTION_METADATA_NAME).read_text())
    assert meta["successful"] is False
    assert "archive_changed_during_run" in meta["unsuccessful_reasons"]
    assert meta["validation"] == "not_claimed_run_unsuccessful"


def test_archive_access_outside_the_snapshotted_prefixes_is_unverified(
    tmp_path, monkeypatch, capsys
) -> None:
    config, _ = live_world(tmp_path, monkeypatch)

    def touch(kw):
        with contextlib.suppress(Exception):  # the HEAD is recorded even when absent
            kw["reader"]._client.head_object(
                Bucket=kw["reader"].config.bucket, Key="elsewhere/object"
            )

    _mutating_gather(monkeypatch, touch)
    out = tmp_path / "out"
    assert cli.main(_live_argv(config, out), gh_runner=lambda a: "{}") == 1
    doc = json.loads((out / cli.ARCHIVE_SNAPSHOT_DIFF_NAME).read_text())
    assert doc["accessed_not_snapshotted"] and doc["clean"] is False
    assert "archive_changed_during_run" in capsys.readouterr().err


def test_incomplete_archive_listing_is_unsuccessful(
    tmp_path, monkeypatch, capsys
) -> None:
    config, _ = live_world(tmp_path, monkeypatch)
    original = cli.ArchiveWatch.snapshot
    calls = {"n": 0}

    def flaky(self):
        calls["n"] += 1
        if calls["n"] == 2:
            return cl.LakeSnapshot({}, {p: False for p in self.prefixes})
        return original(self)

    monkeypatch.setattr(cli.ArchiveWatch, "snapshot", flaky)
    out = tmp_path / "out"
    assert cli.main(_live_argv(config, out), gh_runner=lambda a: "{}") == 1
    doc = json.loads((out / cli.ARCHIVE_SNAPSHOT_DIFF_NAME).read_text())
    assert doc["incomplete"] and doc["clean"] is False


def test_lake_change_during_the_run_fails_after_writing_diagnostics(
    tmp_path, monkeypatch, capsys
) -> None:
    config, lake = live_world(tmp_path, monkeypatch)
    _mutating_gather(
        monkeypatch,
        lambda kw: lake.objects.__setitem__(("lake-prod", "held/week9"), b"changed!"),
    )
    out = tmp_path / "out"
    assert cli.main(_live_argv(config, out), gh_runner=lambda a: "{}") == 1
    assert "lake_changed_during_run" in capsys.readouterr().err
    meta = json.loads((out / cli.EXECUTION_METADATA_NAME).read_text())
    assert meta["successful"] is False
    assert "lake_changed_during_run" in meta["unsuccessful_reasons"]
    assert json.loads((out / cli.SNAPSHOT_DIFF_NAME).read_text())["clean"] is False
    assert (out / cli.INVENTORY_NAME).exists()


def test_a_read_changed_during_the_read_is_unsuccessful(
    tmp_path, monkeypatch, capsys
) -> None:
    config, _ = live_world(tmp_path, monkeypatch)
    monkeypatch.setattr(
        cl.LakeReader,
        "changed_during_read_uris",
        lambda self: ["s3://lake-prod/lake/x"],
    )
    out = tmp_path / "out"
    assert cli.main(_live_argv(config, out), gh_runner=lambda a: "{}") == 1
    meta = json.loads((out / cli.EXECUTION_METADATA_NAME).read_text())
    assert "lake_object_changed_during_read" in meta["unsuccessful_reasons"]


def _diff(**kw) -> cl.SnapshotDiff:
    base = dict(added=(), removed=(), changed=(), not_in_before=(), incomplete=())
    return cl.SnapshotDiff(**(base | kw))


class _ReaderStub:
    def __init__(self, changed=(), gets=()):
        self._changed = list(changed)
        self._gets = [SimpleNamespace(uri=u, op="get", ok=True) for u in gets]

    def changed_during_read_uris(self):
        return self._changed

    def accessed_objects(self):
        return self._gets


@pytest.mark.parametrize(
    ("diff", "reader", "archive_clean", "expected"),
    [
        (_diff(), _ReaderStub(), True, []),
        (_diff(not_in_before=("u",)), _ReaderStub(gets=()), True, []),  # HEAD only
        (_diff(added=("u",)), _ReaderStub(), True, ["lake_changed_during_run"]),
        (_diff(removed=("u",)), _ReaderStub(), True, ["lake_changed_during_run"]),
        (_diff(incomplete=("p",)), _ReaderStub(), True, ["lake_snapshot_incomplete"]),
        (
            _diff(not_in_before=("u",)),
            _ReaderStub(gets=("u",)),
            True,
            ["lake_read_without_pre_read_metadata"],
        ),
        (
            _diff(),
            _ReaderStub(changed=("u",)),
            True,
            ["lake_object_changed_during_read"],
        ),
        (_diff(), _ReaderStub(), False, ["archive_changed_during_run"]),
    ],
)
def test_unsuccessful_reasons_follow_the_rule(diff, reader, archive_clean, expected):
    assert cli.unsuccessful_reasons(diff, reader, archive_clean) == expected


# ------------------------------------------------------------------ capture wiring


def _resolution(ids: tuple[str, ...]):
    ref = SimpleNamespace(uri="s3://b/k", content_sha="0" * 64)
    return src.LakeRefResolution({("market_quotes", 2026): ref}, {}, frozenset())


def test_capture_index_unions_branches_and_production_wins(monkeypatch) -> None:
    monkeypatch.setattr(src, "market_capture_ids", lambda lake, refs: frozenset({"c"}))

    def catalog(conn, branch, ids):
        cap = src.Capture("the_odds_api", "odds", "2026-09-01T00:00:00Z", branch)
        return src.CaptureIndex({"c": cap}, True)

    monkeypatch.setattr(src, "catalog_source_captures", catalog)
    res = {"preview": _resolution(("c",)), "production": _resolution(("c",))}
    index = cli._capture_index({"preview": object(), "production": object()}, res, None)
    assert index.complete and index.captures["c"].state == "production"


def test_capture_index_is_none_when_any_branch_lookup_is_incomplete(
    monkeypatch,
) -> None:
    monkeypatch.setattr(src, "market_capture_ids", lambda lake, refs: frozenset({"c"}))
    monkeypatch.setattr(
        src,
        "catalog_source_captures",
        lambda conn, branch, ids: src.CaptureIndex(
            {}, branch != "preview", "source_captures_query_failed"
        ),
    )
    res = {"preview": _resolution(()), "production": _resolution(())}
    assert (
        cli._capture_index({"preview": object(), "production": object()}, res, None)
        is None
    )
    assert cli._capture_index({"preview": None, "production": None}, {}, None) is None


@pytest.mark.parametrize("complete", [True, False])
def test_gather_passes_registered_policy_only_with_a_complete_index(
    tmp_path, monkeypatch, complete
) -> None:
    config = write_offline_world(tmp_path)
    seen: dict[str, Any] = {}
    empty = src.SourceResult([], (), {})
    monkeypatch.setattr(src, "resolve_lake_refs", lambda *a, **k: _resolution(("c",)))
    monkeypatch.setattr(
        src,
        "lake_fbs_involved_universe",
        lambda *a, **k: SimpleNamespace(versions=[], incomplete_reasons={}),
    )
    monkeypatch.setattr(src, "lake_games_adapter", lambda *a, **k: empty)
    for name in (
        "neon_release_adapter",
        "neon_legacy_adapter",
        "neon_prospective_adapter",
    ):
        monkeypatch.setattr(src, name, lambda *a, **k: empty)
    monkeypatch.setattr(src, "market_capture_ids", lambda lake, refs: frozenset({"c"}))
    monkeypatch.setattr(
        src,
        "catalog_source_captures",
        lambda conn, branch, ids: src.CaptureIndex({"c": "cap"}, complete),
    )

    def markets(storage, refs, universe, **kw):
        seen.update(kw)
        return empty

    monkeypatch.setattr(src, "lake_markets_adapter", markets)
    gathered = cli.gather(
        json.loads(config.read_text()), config.parent, neon={"production": object()},
        lake_reader=object(), buckets={"production": "lake-prod"},
    )  # fmt: skip
    if complete:
        assert seen["captures"] == {"c": "cap"}
        assert seen["policy"] is cli.cov.REGISTERED_CAPTURE_POLICY
        assert gathered.line_policy is cli.cov.REGISTERED_CAPTURE_POLICY
    else:
        assert "captures" not in seen and "policy" not in seen
        assert gathered.line_policy is None


# ------------------------------------------------- live universe from fbs_involved_games

FBS = "fbs_involved_games"


def _fbs_frame(season: int, populations: dict[int, str]) -> pd.DataFrame:
    ids = sorted(populations)
    return pd.DataFrame(
        {
            "season": season,
            "week": 3,
            "game_id": ids,
            "home_team": [f"Home{i}" for i in ids],
            "away_team": [f"Away{i}" for i in ids],
            "kickoff_utc": "2026-09-12T23:00:00Z",
            "population": [populations[i] for i in ids],
        }
    )


class _FakeLake:
    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files

    def read_bytes(self, uri: str) -> bytes:
        return self.files[uri]


def _live_gather(
    monkeypatch,
    tmp_path: Path,
    frames: dict[int, pd.DataFrame],
    *,
    unresolved: dict[int, str] | None = None,
    reader: Any = None,
):
    """Live-mode ``gather`` over fakes: fbs_involved refs for ``frames``, others absent."""
    files: dict[str, bytes] = {}
    refs: dict[tuple[str, int], Any] = {}
    for season, frame in frames.items():
        data = parquet(frame)
        files[f"s3://b/{FBS}/{season}"] = data
        refs[(FBS, season)] = SimpleNamespace(
            uri=f"s3://b/{FBS}/{season}", content_sha=sha(data)
        )
        refs[("games", season)] = SimpleNamespace(
            uri="s3://b/games", content_sha="0" * 64
        )
    unresolved = unresolved or {}
    absent = {
        (FBS, s) for s in cli.LIVE_SEASONS if s not in frames and s not in unresolved
    }
    resolution = src.LakeRefResolution(
        refs, {(FBS, s): r for s, r in unresolved.items()}, frozenset(absent)
    )
    monkeypatch.setattr(src, "resolve_lake_refs", lambda *a, **k: resolution)
    spy: dict[str, Any] = {}
    empty = src.SourceResult([], (), {})

    def games_adapter(lake, refs_arg, universe, **kw):
        spy["games_refs"] = dict(refs_arg)
        return empty

    monkeypatch.setattr(src, "lake_games_adapter", games_adapter)
    monkeypatch.setattr(src, "lake_markets_adapter", lambda *a, **k: empty)
    monkeypatch.setattr(src, "archive_adapter", lambda *a, **k: empty)
    for name in (
        "neon_release_adapter",
        "neon_legacy_adapter",
        "neon_prospective_adapter",
    ):
        monkeypatch.setattr(src, name, lambda *a, **k: empty)
    monkeypatch.setattr(src, "market_capture_ids", lambda lake, refs: frozenset())
    monkeypatch.setattr(
        src,
        "catalog_source_captures",
        lambda conn, branch, ids: src.CaptureIndex({}, False),
    )
    config = {"prune_json": []}
    gathered = cli.gather(
        config, tmp_path, reader=reader, neon={"production": object()},
        lake_reader=_FakeLake(files), buckets={"production": "b"},
    )  # fmt: skip
    return gathered, spy


def test_live_universe_includes_fbs_fcs_games_and_games_refs_serve_results_only(
    monkeypatch, tmp_path
) -> None:
    frame = _fbs_frame(2026, {1: "fbs_fbs", 2: "fbs_fcs", 3: "unresolved"})
    gathered, spy = _live_gather(monkeypatch, tmp_path, {2026: frame})
    universe = cli.cov.build_game_universe(gathered.versions)
    assert {k: g.population for k, g in universe.games.items()} == {
        (2026, 1): "fbs_fbs",
        (2026, 2): "fbs_fcs",
        (2026, 3): "unresolved",
    }
    assert set(spy["games_refs"]) == {2026}  # the games refs reach only the adapter
    assert gathered.population_unconfirmed == {2026: 1}


def test_unresolved_population_stays_in_its_own_scope_and_all_reconciles(
    monkeypatch, tmp_path
) -> None:
    frame = _fbs_frame(2026, {1: "fbs_fbs", 2: "fbs_fcs", 3: "unresolved"})
    gathered, _ = _live_gather(monkeypatch, tmp_path, {2026: frame})
    document = cli.build_document(gathered, [])
    totals = document["universe_totals"]
    assert totals["fbs_fbs"] == totals["fbs_fcs"] == totals["unresolved"] == 1
    assert totals["all"] == totals["fbs_fbs"] + totals["fbs_fcs"] + totals["unresolved"]
    summary = cli.summarize(document, gathered)
    assert summary["population_unconfirmed"] == {
        "total": 1,
        "by_season": {"2026": 1},
    }
    assert summary["unverified_populations"] == [
        {"population": "cfp_2026", "reason": "cfp_population_not_ingested"}
    ]
    assert_text = json.dumps(summary)
    cli.assert_sanitized_inventory_json(assert_text, forbidden_secrets=[])


@pytest.mark.parametrize(
    ("unresolved", "reason"),
    [
        ({}, "fbs_involved_games_absent"),
        ({2026: "lake_ref_held"}, "lake_ref_held"),
    ],
)
def test_missing_fbs_involved_ref_makes_the_season_incomplete_without_fallback(
    monkeypatch, tmp_path, unresolved, reason
) -> None:
    frames = {2025: _fbs_frame(2025, {1: "fbs_fbs"})}
    gathered, spy = _live_gather(monkeypatch, tmp_path, frames, unresolved=unresolved)
    assert gathered.incomplete[2026] == reason
    assert {s for s, _ in cli.cov.build_game_universe(gathered.versions).games} == {
        2025
    }  # nothing fabricated for 2026 from games
    assert gathered.seasons == {2025}


def test_bundle_game_missing_from_the_fbs_involved_map_is_unresolved_and_counted(
    monkeypatch, tmp_path
) -> None:
    bucket = FakeR2Bucket()
    publish_bundle(tmp_path, bucket)
    reader = r2_reader(bucket)
    bundles = src.load_bundles(reader, src.list_bundle_ids(reader))
    keys = {
        (int(s), int(g))
        for b in bundles.bundles
        for s, g in zip(b.schedule["season"], b.schedule["game_id"])
    }
    frame = _fbs_frame(2026, {999_999: "fbs_fbs"})
    gathered, _ = _live_gather(monkeypatch, tmp_path, {2026: frame}, reader=reader)
    universe = cli.cov.build_game_universe(gathered.versions)
    assert {universe.games[k].population for k in keys} == {"unresolved"}
    assert universe.games[(2026, 999_999)].population == "fbs_fbs"
    assert sum(gathered.population_unconfirmed.values()) == len(keys)


def test_local_schedule_without_population_is_unresolved_never_fbs_fbs(
    tmp_path,
) -> None:
    config = write_offline_world(tmp_path)
    gathered = cli.gather(json.loads(config.read_text()), config.parent)
    universe = cli.cov.build_game_universe(gathered.versions)
    assert universe.games[(2026, 1)].population == "unresolved"
    assert gathered.population_unconfirmed[2026] == 2
    assert "unverified_populations" in cli.summarize(
        {
            "universe_totals": {},
            "conflicts": [],
            "inspections": [],
            "orphan_evidence": {"count": 0},
        },
        gathered,
    )


def test_snapshot_prefixes_cover_the_fbs_involved_dataset() -> None:
    reader = cl.LakeReader(
        FakeS3({}),
        {"production": "lake-prod", "preview": "lake-preview"},
        cl.DenySet(()),
    )
    assert any(f"dataset={FBS}/" in p for p in cli._snapshot_prefixes(reader))


# ------------------------------------------------------------------------- CFP overlay

SECRET_OUTCOME = "OUTCOME-SENTINEL-77"
CFP_PINS = {
    "revisionSha256": "a" * 64,
    "modelSha256": "b" * 64,
    "previousProjectionSha256": "c" * 64,
    "marketPolicy": "policy-x",
}


def _write_cfp(root: Path) -> str:
    """A CFP file with outcome, line and prediction fields next to the allowlisted ones."""
    games = [
        {
            "gameId": gid,
            "homeTeam": home,
            "awayTeam": away,
            "startDate": "2026-12-20T20:00:00Z",
            "neutralSite": False,
            "round": "first",
            "homePoints": 99,
            "awayPoints": 98,
            "spreadResult": SECRET_OUTCOME,
            "totalResult": SECRET_OUTCOME,
            "predictedSpread": -3.5,
            "totalLine": 51.5,
        }
        for gid, home, away in ((1, "Zulu", "Yankee"), (900, "Xray", "Whiskey"))
    ]
    body = json.dumps(
        {"season": 2026, "games": games, "provenance": CFP_PINS}, sort_keys=True
    ).encode()
    path = root / cli.CFP_FILE
    path.parent.mkdir(parents=True)
    path.write_bytes(body)
    return sha(body)


def _cfp_world(tmp_path: Path) -> tuple[Path, str]:
    config = write_offline_world(tmp_path)
    return config, _write_cfp(tmp_path)


def _run(config: Path, out: Path, capsys) -> dict[str, Any]:
    assert cli.main(["--offline-config", str(config), "--out-dir", str(out)]) == 0
    return json.loads(capsys.readouterr().out)


def test_cfp_file_is_loaded_with_its_digest_in_source_digests(tmp_path, capsys) -> None:
    config, digest = _cfp_world(tmp_path)
    _run(config, tmp_path / "out", capsys)
    document = json.loads((tmp_path / "out" / cli.INVENTORY_NAME).read_text())
    assert document["source_digests"][f"cfp_json:{cli.CFP_FILE}"] == digest
    assert 900 in {g["identity"]["game_id"] for g in document["games"]}


def test_cfp_overlap_keeps_the_existing_identity_and_is_reported(
    tmp_path, capsys
) -> None:
    config, _ = _cfp_world(tmp_path)
    summary = _run(config, tmp_path / "out", capsys)
    document = json.loads((tmp_path / "out" / cli.INVENTORY_NAME).read_text())
    overlap = next(g for g in document["games"] if g["identity"]["game_id"] == 1)
    assert overlap["identity"]["home_team"] == "Alpha"  # not the CFP "Zulu"
    assert overlap["identity"]["population"] != "cfp_2026"
    assert summary["cfp_overlap_game_ids"] == [[2026, 1]]
    assert summary["cfp_overlap_count"] == 1
    assert summary["cfp_games"] == 2
    assert set(summary["cfp_category_coverage"]) >= {"identity", "forecast"}
    assert summary["cfp_provenance_pins"] == dict(sorted(CFP_PINS.items()))


def test_no_cfp_outcome_value_reaches_any_output(tmp_path, capsys) -> None:
    config, _ = _cfp_world(tmp_path)
    summary = _run(config, tmp_path / "out", capsys)
    blobs = [json.dumps(summary)] + [
        p.read_text() for p in (tmp_path / "out").iterdir()
    ]
    for blob in blobs:
        assert SECRET_OUTCOME not in blob
        for key in ("homePoints", "spreadResult", "predictedSpread", "totalLine"):
            assert key not in blob


def test_2026_stays_universe_incomplete_with_the_cfp_overlay(tmp_path, capsys) -> None:
    config, _ = _cfp_world(tmp_path)
    _run(config, tmp_path / "out", capsys)
    document = json.loads((tmp_path / "out" / cli.INVENTORY_NAME).read_text())
    assert [
        r["season"] for r in document["universe_status"]["not_verified_seasons"]
    ] == [2026]
    assert 2026 not in document["universe_status"]["verified_seasons"]


def test_unverified_populations_reports_cfp_pins_not_verified(tmp_path, capsys) -> None:
    config, _ = _cfp_world(tmp_path)
    summary = _run(config, tmp_path / "out", capsys)
    assert summary["unverified_populations"] == [
        {"population": "cfp_2026", "reason": "cfp_2026_pins_not_verified"}
    ]


def test_season_type_counts_are_reported_per_population_and_by_coverage(
    tmp_path, capsys
) -> None:
    config, _ = _cfp_world(tmp_path)
    summary = _run(config, tmp_path / "out", capsys)
    counts = summary["season_type_counts"]
    assert counts["cfp_2026"]["2026"] == {"postseason": 1}  # game 1 keeps its base
    assert set(counts) >= {"all", "cfp_2026"}
    assert "postseason" in summary["coverage_by_season_type"]
    assert (
        summary["week1_fbs_fbs_season_type_check"]["non_postseason_extra_game_ids"]
        == []
    )
    assert "bundle_classification_diagnostics" in summary


def test_cfp_outputs_are_byte_identical_across_runs(tmp_path, capsys) -> None:
    config, _ = _cfp_world(tmp_path)
    first = _run(config, tmp_path / "a", capsys)
    second = _run(config, tmp_path / "b", capsys)
    assert first == second
    for name in (cli.INVENTORY_NAME, cli.REPORT_NAME):
        assert (tmp_path / "a" / name).read_bytes() == (
            tmp_path / "b" / name
        ).read_bytes()


def test_week1_check_lists_non_postseason_extras() -> None:
    def game(gid: int, season_type: str | None, week: int = 1):
        return cli.cov.GameIdentity(
            2020 - 1, week, gid, "t", "fbs_fbs", "h", "a", "H", "A", False, None, (),
            season_type,
        )  # fmt: skip

    games = {
        g.key: g for g in (game(1, "regular"), game(2, "postseason"), game(3, None))
    }
    check = cli.week1_season_type_check(cli.cov.GameUniverse(games, ()))
    assert check["by_season"] == {"2019": {"none": 1, "postseason": 1, "regular": 1}}
    assert check["non_postseason_extra_game_ids"] == [[2019, 3]]
