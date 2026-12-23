"""Credential scoping: restricted env is built before any child import.

Every value below is a fake sentinel; assertions compare variable NAMES only.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from cks_picks_cfb.ops.credential_scope import SCOPES, build_scoped_env

REPO = Path(__file__).resolve().parents[1]
RUN_SCOPED = REPO / "scripts" / "ops" / "run_scoped.py"
CREDENTIAL_SHAPED = re.compile(
    r"^CFB_R2|SECRET|PASSWORD|TOKEN|_KEY$|DATABASE_URL|^PG|ACCOUNT_ID", re.IGNORECASE
)

SENTINEL = "sentinel-value-never-allowed-9f3a"
READ_KEYS = {
    "CFB_R2_ARCHIVE_READ_ACCESS_KEY_ID": "fake-read-id",
    "CFB_R2_ARCHIVE_READ_SECRET_ACCESS_KEY": "fake-read-secret",
}
WRITE_KEYS = {
    "CFB_R2_ARCHIVE_WRITE_ACCESS_KEY_ID": SENTINEL + "-w1",
    "CFB_R2_ARCHIVE_WRITE_SECRET_ACCESS_KEY": SENTINEL + "-w2",
}
LAKE_KEYS = {
    "CFB_R2_ACCESS_KEY_ID": SENTINEL + "-l1",
    "CFB_R2_SECRET_ACCESS_KEY": SENTINEL + "-l2",
    "CFB_R2_BUCKET": "lake-bucket-fake",
}
DB_KEYS = {"DATABASE_URL": f"postgresql://u:{SENTINEL}@h/db"}
OTHER_KEYS = {"GITHUB_TOKEN": SENTINEL + "-gh", "PGPASSWORD": SENTINEL + "-pg"}

CLI_SCOPES = {
    "preserve_serving_exports.py": "archive-read",
    "preserve_actions_artifacts.py": "archive-read",
    "backfill_r2_archive.py": "archive-write",
    "rehearse_r2_archive.py": "archive-write",
    "rehearse_r2_pg_restore.py": "restore-rehearsal",
    "inventory_2026_releases.py": "inventory-read",
    "legacy_forecast_preservation.py": "legacy-forecast-read",
}

REPORT_ENV = "import os, json; print(json.dumps(sorted(os.environ)))"


def _write_dotenv(path: Path, entries: dict[str, str]) -> Path:
    path.write_text("".join(f"{k}={v}\n" for k, v in entries.items()))
    return path


def _base_parent() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG")}


def _scoped_run(scope, dotenv, cmd, parent_extra=None, **kw):
    parent = {**_base_parent(), **(parent_extra or {})}
    argv = [sys.executable, str(RUN_SCOPED), "--scope", scope]
    if dotenv is not None:
        argv += ["--dotenv", str(dotenv)]
    return subprocess.run(
        argv + ["--", *cmd], env=parent, capture_output=True, text=True, **kw
    )


def _names(proc: subprocess.CompletedProcess[str]) -> set[str]:
    assert proc.returncode == 0, proc.stderr
    return set(json.loads(proc.stdout.strip().splitlines()[-1]))


def _credential_names(names: set[str]) -> set[str]:
    return {n for n in names if CREDENTIAL_SHAPED.search(n)}


@pytest.fixture
def full_dotenv(tmp_path: Path) -> Path:
    return _write_dotenv(
        tmp_path / ".env", {**READ_KEYS, **WRITE_KEYS, **LAKE_KEYS, **DB_KEYS}
    )


def test_unscoped_load_dotenv_picks_up_writer_and_database_keys(
    tmp_path: Path, full_dotenv: Path
) -> None:
    script = tmp_path / "probe.py"
    script.write_text(
        "from dotenv import load_dotenv\nload_dotenv()\n" + REPORT_ENV + "\n"
    )
    proc = subprocess.run(
        [sys.executable, str(script)],
        env=_base_parent(),
        capture_output=True,
        text=True,
    )
    names = _names(proc)
    assert set(WRITE_KEYS) | {"DATABASE_URL"} <= names


def test_runner_blocks_load_dotenv_in_child(tmp_path: Path, full_dotenv: Path) -> None:
    script = tmp_path / "probe.py"
    script.write_text(
        "from dotenv import load_dotenv\nload_dotenv()\n" + REPORT_ENV + "\n"
    )
    names = _names(
        _scoped_run("archive-read", full_dotenv, [sys.executable, str(script)])
    )
    assert _credential_names(names) == set(READ_KEYS)


def test_archive_read_import_of_serving_exports_leaves_only_scoped_keys(
    full_dotenv: Path,
) -> None:
    code = "import cks_picks_cfb.season.archive.serving_exports\n" + REPORT_ENV
    names = _names(
        _scoped_run(
            "archive-read",
            full_dotenv,
            [sys.executable, "-c", code],
            {**OTHER_KEYS, **WRITE_KEYS, **DB_KEYS},
        )
    )
    assert _credential_names(names) == set(READ_KEYS)


def test_archive_read_with_discovered_dotenv_never_exposes_out_of_scope_keys() -> None:
    code = "import cks_picks_cfb.season.archive.serving_exports\n" + REPORT_ENV
    names = _names(_scoped_run("archive-read", None, [sys.executable, "-c", code]))
    assert all(n.startswith("CFB_R2_ARCHIVE_READ_") for n in _credential_names(names))


def test_importing_credential_scope_does_not_import_data_or_load_dotenv(
    full_dotenv: Path,
) -> None:
    code = (
        "import sys, os\n"
        "import cks_picks_cfb.ops.credential_scope\n"
        "assert 'cks_picks_cfb.data' not in sys.modules\n" + REPORT_ENV
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        env={**_base_parent(), "PYTHONPATH": str(REPO / "src")},
        cwd=full_dotenv.parent,
        capture_output=True,
        text=True,
    )
    assert not _credential_names(_names(proc))


def _enforce(env_extra: dict[str, str]) -> subprocess.CompletedProcess[str]:
    code = "from cks_picks_cfb.ops.credential_scope import enforce_credential_scope as e; e(); print('ok')"
    return subprocess.run(
        [sys.executable, "-c", code],
        env={**_base_parent(), "PYTHONPATH": str(REPO / "src"), **env_extra},
        capture_output=True,
        text=True,
    )


def test_enforce_is_noop_when_unscoped() -> None:
    proc = _enforce({**WRITE_KEYS, **DB_KEYS})
    assert proc.returncode == 0 and "ok" in proc.stdout


def test_enforce_exits_2_with_names_only_on_extra_key() -> None:
    proc = _enforce(
        {
            "CKS_CREDENTIAL_SCOPE": "archive-read",
            "PYTHON_DOTENV_DISABLED": "1",
            **READ_KEYS,
            **WRITE_KEYS,
            **DB_KEYS,
        }
    )
    out = proc.stdout + proc.stderr
    assert proc.returncode == 2
    assert "CFB_R2_ARCHIVE_WRITE_ACCESS_KEY_ID" in out and "DATABASE_URL" in out
    assert SENTINEL not in out and "fake-read" not in out


def test_enforce_fails_closed_when_dotenv_not_disabled() -> None:
    proc = _enforce({"CKS_CREDENTIAL_SCOPE": "archive-read", **READ_KEYS})
    assert proc.returncode == 2
    assert "PYTHON_DOTENV_DISABLED" in proc.stderr


def test_enforce_rejects_unknown_scope() -> None:
    assert _enforce({"CKS_CREDENTIAL_SCOPE": "nope"}).returncode != 0


def test_enforce_passes_for_exact_scoped_env(full_dotenv: Path) -> None:
    env = build_scoped_env("archive-read", full_dotenv, {})
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "from cks_picks_cfb.ops.credential_scope import enforce_credential_scope as e; e(); print('ok')",
        ],
        env={**env, "PYTHONPATH": str(REPO / "src")},
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr


@pytest.mark.parametrize("cli,scope", sorted(CLI_SCOPES.items()))
def test_each_cli_import_sees_only_its_scope(
    cli: str, scope: str, full_dotenv: Path
) -> None:
    code = textwrap.dedent(
        f"""
        import importlib.util, os, json
        spec = importlib.util.spec_from_file_location("cli", r"{REPO / "scripts" / "ops" / cli}")
        spec.loader.exec_module(importlib.util.module_from_spec(spec))
        print(json.dumps(sorted(os.environ)))
        """
    )
    names = _names(
        _scoped_run(
            scope,
            full_dotenv,
            [sys.executable, "-c", code],
            {**OTHER_KEYS, **WRITE_KEYS, **DB_KEYS, "PREVIEW_DATABASE_URL": "x"},
        )
    )
    expected = set(
        build_scoped_env(scope, full_dotenv, {**DB_KEYS, "PREVIEW_DATABASE_URL": "x"})
    )
    assert _credential_names(names) == _credential_names(expected)
    assert not _credential_names(names) & (set(LAKE_KEYS) - {"CFB_R2_BUCKET"})
    assert "GITHUB_TOKEN" not in names and "PGPASSWORD" not in names


@pytest.mark.parametrize("cli,scope", sorted(CLI_SCOPES.items()))
def test_each_cli_refuses_to_start_with_scope_but_dotenv_enabled(
    cli: str, scope: str
) -> None:
    proc = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "ops" / cli), "--help"],
        env={**_base_parent(), "CKS_CREDENTIAL_SCOPE": scope},
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 2
    assert "PYTHON_DOTENV_DISABLED" in proc.stderr


def test_verify_only_under_archive_read_cannot_construct_writer_config(
    full_dotenv: Path,
) -> None:
    code = textwrap.dedent(
        """
        import importlib.util
        from cks_picks_cfb.season.archive.r2_store import R2ArchiveConfig
        try:
            R2ArchiveConfig.writer_from_env(mode="serving_exports")
        except Exception as exc:
            print("writer-config-refused", type(exc).__name__)
        else:
            raise SystemExit("writer config was constructed")
        """
    )
    proc = _scoped_run(
        "archive-read", full_dotenv, [sys.executable, "-c", code], WRITE_KEYS
    )
    assert proc.returncode == 0, proc.stderr
    assert "writer-config-refused" in proc.stdout
    assert SENTINEL not in proc.stdout + proc.stderr


def test_parent_extras_are_not_inherited() -> None:
    env = build_scoped_env(
        "archive-read",
        None,
        {**_base_parent(), **WRITE_KEYS, **OTHER_KEYS, **DB_KEYS},
    )
    assert _credential_names(set(env)) == set()
    assert env["PYTHON_DOTENV_DISABLED"] == "1"
    assert env["CKS_CREDENTIAL_SCOPE"] == "archive-read"


def test_inventory_read_inherits_database_urls_only_when_allowlisted(
    full_dotenv: Path,
) -> None:
    parent = {**DB_KEYS, "PREVIEW_DATABASE_URL": "p", "OTHER_DATABASE_URL": "o"}
    inv = build_scoped_env("inventory-read", full_dotenv, parent)
    assert {"DATABASE_URL", "PREVIEW_DATABASE_URL"} <= set(inv)
    assert "OTHER_DATABASE_URL" not in inv
    assert set(READ_KEYS) <= set(inv) and not set(WRITE_KEYS) & set(inv)
    # A DATABASE_URL in .env is not trusted for inventory-read; only the parent's is.
    assert inv["DATABASE_URL"] == DB_KEYS["DATABASE_URL"]
    for scope in ("offline", "archive-read", "archive-write", "restore-rehearsal"):
        assert "DATABASE_URL" not in build_scoped_env(scope, full_dotenv, parent)


def test_offline_scope_loads_nothing_from_dotenv(full_dotenv: Path) -> None:
    env = build_scoped_env("offline", full_dotenv, _base_parent())
    assert _credential_names(set(env)) == set()


def test_archive_write_includes_lake_bucket_names_but_no_lake_credentials(
    full_dotenv: Path,
) -> None:
    env = build_scoped_env("archive-write", full_dotenv, {})
    assert "CFB_R2_BUCKET" in env
    assert not {"CFB_R2_ACCESS_KEY_ID", "CFB_R2_SECRET_ACCESS_KEY"} & set(env)
    assert set(READ_KEYS) | set(WRITE_KEYS) <= set(env)


def test_dotenv_interpolation_does_not_leak_disallowed_values(tmp_path: Path) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        f"DATABASE_URL={SENTINEL}-db\n"
        f"CFB_R2_ARCHIVE_READ_ACCESS_KEY_ID=${{DATABASE_URL}}\n"
        f"CFB_R2_ARCHIVE_READ_SECRET_ACCESS_KEY=${{SECRET_PARENT:-}}$(echo x)\n"
    )
    env = build_scoped_env("archive-read", dotenv, {"SECRET_PARENT": SENTINEL + "-p"})
    assert not any(SENTINEL in v for v in env.values())
    assert env["CFB_R2_ARCHIVE_READ_ACCESS_KEY_ID"] == "${DATABASE_URL}"
    proc = _scoped_run(
        "archive-read",
        dotenv,
        [sys.executable, "-c", "import os; print(sorted(os.environ.values()))"],
        {"SECRET_PARENT": SENTINEL + "-p"},
    )
    assert proc.returncode == 0 and SENTINEL not in proc.stdout + proc.stderr


def test_unknown_scope_raises() -> None:
    with pytest.raises(ValueError, match="unknown credential scope"):
        build_scoped_env("everything", None, {})


def test_every_scope_forbids_lake_credentials() -> None:
    for name, spec in SCOPES.items():
        assert not spec.allows("CFB_R2_ACCESS_KEY_ID"), name
        assert not spec.allows("CFB_R2_SECRET_ACCESS_KEY"), name


LAKE_READ_KEYS = {
    "CFB_R2_LAKE_READ_ACCOUNT_ID": "fake-lake-read-account",
    "CFB_R2_LAKE_READ_ACCESS_KEY": "fake-lake-read-access",
    "CFB_R2_LAKE_READ_SECRET_KEY": "fake-lake-read-secret",
}
LAKE_BUCKETS = {
    "CFB_R2_BUCKET": "lake-bucket-fake",
    "CFB_R2_PREVIEW_BUCKET": "preview-bucket-fake",
    "CFB_R2_SOURCE_BUCKET": "source-bucket-fake",
}
LAKE_WRITE_TOKENS = {
    f"CFB_R2_{prefix}{suffix}": f"{SENTINEL}-{prefix}{suffix}"
    for prefix in ("", "PREVIEW_", "SOURCE_")
    for suffix in ("ACCESS_KEY", "SECRET_KEY", "ACCOUNT_ID")
}


def _enforce_scoped(scope: str, env_extra: dict[str, str]):
    return _enforce(
        {"CKS_CREDENTIAL_SCOPE": scope, "PYTHON_DOTENV_DISABLED": "1", **env_extra}
    )


def test_inventory_read_loads_lake_read_credentials_and_bucket_names(
    tmp_path: Path,
) -> None:
    dotenv = _write_dotenv(tmp_path / ".env", {**LAKE_READ_KEYS, **LAKE_BUCKETS})
    env = build_scoped_env("inventory-read", dotenv, {})
    assert {k: env[k] for k in {**LAKE_READ_KEYS, **LAKE_BUCKETS}} == {
        **LAKE_READ_KEYS,
        **LAKE_BUCKETS,
    }


@pytest.mark.parametrize("scope", sorted(SCOPES))
def test_lake_read_write_tokens_are_excluded_from_every_scope(
    scope: str, tmp_path: Path
) -> None:
    dotenv = _write_dotenv(tmp_path / ".env", LAKE_WRITE_TOKENS)
    env = build_scoped_env(scope, dotenv, {})
    assert not set(LAKE_WRITE_TOKENS) & set(env)
    assert not any(SCOPES[scope].allows(k) for k in LAKE_WRITE_TOKENS)


def test_lake_read_prefix_lookalike_is_refused(tmp_path: Path) -> None:
    extra = {"CFB_R2_LAKE_READ_EXTRA": SENTINEL + "-extra"}
    dotenv = _write_dotenv(tmp_path / ".env", {**LAKE_READ_KEYS, **extra})
    env = build_scoped_env("inventory-read", dotenv, {})
    assert "CFB_R2_LAKE_READ_EXTRA" not in env
    proc = _enforce_scoped("inventory-read", {**LAKE_READ_KEYS, **extra})
    assert proc.returncode == 2
    assert "CFB_R2_LAKE_READ_EXTRA" in proc.stderr
    assert SENTINEL not in proc.stdout + proc.stderr


def test_enforce_exits_2_when_lake_write_token_leaks_into_inventory_read() -> None:
    proc = _enforce_scoped(
        "inventory-read", {**LAKE_READ_KEYS, **LAKE_BUCKETS, **LAKE_WRITE_TOKENS}
    )
    assert proc.returncode == 2
    assert "CFB_R2_ACCESS_KEY" in proc.stderr
    assert SENTINEL not in proc.stdout + proc.stderr


def test_enforce_passes_for_correct_inventory_read_env(tmp_path: Path) -> None:
    dotenv = _write_dotenv(tmp_path / ".env", {**LAKE_READ_KEYS, **LAKE_BUCKETS})
    env = build_scoped_env("inventory-read", dotenv, {"DATABASE_URL": "x"})
    proc = _enforce(env)
    assert proc.returncode == 0, proc.stderr


@pytest.mark.parametrize(
    "scope", ["archive-read", "archive-write", "restore-rehearsal", "offline"]
)
def test_lake_read_credentials_are_not_allowed_outside_lake_scopes(
    scope: str,
) -> None:
    assert not any(SCOPES[scope].allows(k) for k in LAKE_READ_KEYS)


def test_runner_reports_names_only(full_dotenv: Path) -> None:
    proc = _scoped_run("archive-read", full_dotenv, [sys.executable, "-c", "pass"])
    assert proc.returncode == 0
    assert "CFB_R2_ARCHIVE_READ_ACCESS_KEY_ID" in proc.stderr
    assert "fake-read" not in proc.stdout + proc.stderr


def test_legacy_forecast_read_inherits_only_database_url(full_dotenv: Path) -> None:
    parent = {
        **_base_parent(),
        **DB_KEYS,
        **READ_KEYS,
        **WRITE_KEYS,
        **LAKE_KEYS,
        **OTHER_KEYS,
        "PREVIEW_DATABASE_URL": "p",
    }
    env = build_scoped_env("legacy-forecast-read", full_dotenv, parent)
    assert _credential_names(set(env)) == {"DATABASE_URL"}
    assert env["DATABASE_URL"] == DB_KEYS["DATABASE_URL"]
    assert env["PYTHON_DOTENV_DISABLED"] == "1"


def test_legacy_forecast_read_ignores_dotenv_values(tmp_path: Path) -> None:
    dotenv = _write_dotenv(
        tmp_path / ".env",
        {**DB_KEYS, **READ_KEYS, **WRITE_KEYS, **LAKE_KEYS, **LAKE_READ_KEYS},
    )
    env = build_scoped_env("legacy-forecast-read", dotenv, {})
    assert _credential_names(set(env)) == set()
    assert not any(SCOPES["legacy-forecast-read"].allows(k) for k in LAKE_READ_KEYS)


@pytest.mark.parametrize("leaked", [READ_KEYS, WRITE_KEYS, LAKE_KEYS, LAKE_READ_KEYS])
def test_enforce_exits_2_when_r2_variables_reach_legacy_forecast_read(
    leaked: dict[str, str],
) -> None:
    proc = _enforce_scoped("legacy-forecast-read", {**DB_KEYS, **leaked})
    assert proc.returncode == 2
    assert next(iter(leaked)) in proc.stderr
    assert SENTINEL not in proc.stdout + proc.stderr


def test_enforce_passes_for_correct_legacy_forecast_read_env() -> None:
    proc = _enforce_scoped("legacy-forecast-read", DB_KEYS)
    assert proc.returncode == 0, proc.stderr


def test_history_read_inherits_only_database_url(full_dotenv: Path) -> None:
    parent = {
        **_base_parent(),
        **DB_KEYS,
        **READ_KEYS,
        **WRITE_KEYS,
        **LAKE_KEYS,
        **OTHER_KEYS,
        "PREVIEW_DATABASE_URL": "p",
    }
    env = build_scoped_env("history-read", full_dotenv, parent)
    assert _credential_names(set(env)) == {"DATABASE_URL"}
    assert env["DATABASE_URL"] == DB_KEYS["DATABASE_URL"]
    assert env["PYTHON_DOTENV_DISABLED"] == "1"


def test_history_read_ignores_dotenv_values(tmp_path: Path) -> None:
    dotenv = _write_dotenv(
        tmp_path / ".env",
        {**DB_KEYS, **READ_KEYS, **WRITE_KEYS, **LAKE_KEYS, **LAKE_READ_KEYS},
    )
    env = build_scoped_env("history-read", dotenv, {})
    assert _credential_names(set(env)) == set()
    assert not any(SCOPES["history-read"].allows(k) for k in LAKE_READ_KEYS)


@pytest.mark.parametrize("leaked", [READ_KEYS, WRITE_KEYS, LAKE_KEYS, LAKE_READ_KEYS])
def test_enforce_exits_2_when_r2_variables_reach_history_read(
    leaked: dict[str, str],
) -> None:
    proc = _enforce_scoped("history-read", {**DB_KEYS, **leaked})
    assert proc.returncode == 2
    assert next(iter(leaked)) in proc.stderr
    assert SENTINEL not in proc.stdout + proc.stderr


def test_enforce_passes_for_correct_history_read_env() -> None:
    proc = _enforce_scoped("history-read", DB_KEYS)
    assert proc.returncode == 0, proc.stderr


def test_archive_read_never_receives_database_url(full_dotenv: Path) -> None:
    env = build_scoped_env("archive-read", full_dotenv, {**_base_parent(), **DB_KEYS})
    assert "DATABASE_URL" not in env


def test_lake_read_scope_inherits_no_database_url_and_no_archive_keys(
    tmp_path: Path,
) -> None:
    dotenv = _write_dotenv(
        tmp_path / ".env",
        {**LAKE_READ_KEYS, **LAKE_BUCKETS, **DB_KEYS, **READ_KEYS, **WRITE_KEYS},
    )
    parent = {
        **_base_parent(),
        **DB_KEYS,
        **READ_KEYS,
        **LAKE_WRITE_TOKENS,
        "PREVIEW_DATABASE_URL": "p",
    }
    env = build_scoped_env("lake-read", dotenv, parent)
    assert _credential_names(set(env)) == set(LAKE_READ_KEYS) | set(LAKE_BUCKETS)
    assert not set(DB_KEYS) & set(env)
    assert not set(READ_KEYS) & set(env) and not set(WRITE_KEYS) & set(env)
    assert not set(LAKE_WRITE_TOKENS) - set(LAKE_BUCKETS) & set(env)


@pytest.mark.parametrize("leaked", [DB_KEYS, READ_KEYS, WRITE_KEYS])
def test_enforce_exits_2_when_database_or_archive_keys_reach_lake_read(
    leaked: dict[str, str],
) -> None:
    proc = _enforce_scoped("lake-read", {**LAKE_READ_KEYS, **LAKE_BUCKETS, **leaked})
    assert proc.returncode == 2
    assert next(iter(leaked)) in proc.stderr
    assert SENTINEL not in proc.stdout + proc.stderr


def test_enforce_passes_for_correct_lake_read_env() -> None:
    proc = _enforce_scoped("lake-read", {**LAKE_READ_KEYS, **LAKE_BUCKETS})
    assert proc.returncode == 0, proc.stderr


def test_lake_read_prefix_lookalike_is_refused_by_lake_read(tmp_path: Path) -> None:
    extra = {"CFB_R2_LAKE_READ_EXTRA": SENTINEL + "-extra"}
    dotenv = _write_dotenv(tmp_path / ".env", {**LAKE_READ_KEYS, **extra})
    assert "CFB_R2_LAKE_READ_EXTRA" not in build_scoped_env("lake-read", dotenv, {})
