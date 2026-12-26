"""Certification against disposable PostgreSQL: SQL reconciliation and the CLI."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from cks_picks_cfb.season.archive import (
    DisposablePgCluster,
    PgBinaryNotFoundError,
    find_postgres_binaries,
)
from cks_picks_cfb.season.history import certification as cert
from cks_picks_cfb.season.history.projection import HistoryProjector
from tests.history_schema_helpers import rewind_to_0031
from tests.test_season_history_certification import (
    ROOT,
    denominators,
    pin_of,
    published,
    rich_batches,
    schedule,
)

try:
    PG_BIN = find_postgres_binaries()
except PgBinaryNotFoundError:
    pytest.skip("PostgreSQL server binaries not found", allow_module_level=True)

OWNER = "cks_owner"
PIPELINE = "cks_preview_pipeline"


def load_cli():
    path = ROOT / "scripts/ops/history_certification.py"
    spec = importlib.util.spec_from_file_location("history_certification", path)
    module = importlib.util.module_from_spec(spec)
    before = list(sys.path)
    spec.loader.exec_module(module)
    sys.path[:] = before + [str(path.parent)]
    return module


cli = load_cli()


@pytest.fixture(scope="module")
def cluster():
    with DisposablePgCluster(pg_bin_dir=PG_BIN) as running:
        yield running


@pytest.fixture
def db(cluster):
    name = cluster.create_database("certify")
    yield name
    cluster.drop_database(name)


@pytest.fixture
def remote():
    return published(*rich_batches())


def project(cluster, db, remote) -> None:
    with cluster.connect(db, user=OWNER, autocommit=True) as conn:
        HistoryProjector(conn).load(remote.reader())


def read_only(cluster, db):
    return cli.connect_read_only(cluster._make_conninfo(db, user=PIPELINE))


def certify_database(conn, pin) -> bytes:
    return cli.from_database(conn, pin, denominators(), owner=OWNER, pipeline=PIPELINE)


@pytest.mark.parametrize("seq", [1, 2, 3])
def test_ledger_and_projection_give_identical_bytes(cluster, db, remote, seq):
    """Also reconciles SQL with the replay at every prefix, behind a later head."""
    project(cluster, db, remote)
    pin = pin_of(remote, seq)
    with read_only(cluster, db) as conn:
        from_database = certify_database(conn, pin)
        assert certify_database(conn, pin) == from_database
    with cluster.connect(db, user=OWNER, autocommit=True) as conn:
        entries = cert.read_ledger(remote.reader(), pin)
        assert cert.certify(entries, conn, pin, denominators()) == from_database


def test_a_stored_event_that_differs_is_refused(cluster, db, remote):
    pin = pin_of(remote, 3)
    project(cluster, db, published(*rich_batches()[:2], [schedule("77")]))
    with read_only(cluster, db) as conn:
        with pytest.raises(cert.CertificationError, match="pin"):
            certify_database(conn, pin)


def test_certification_session_cannot_write(cluster, db):
    with read_only(cluster, db) as conn:
        with pytest.raises(Exception, match="read-only"):
            with conn.transaction():
                conn.execute(
                    "INSERT INTO history.manifest_head VALUES (1, %s, NULL, 1)",
                    ("0" * 64,),
                )


def test_a_target_without_0032_is_refused(cluster, db, remote):
    with cluster.connect(db, user=OWNER, autocommit=True) as conn:
        rewind_to_0031(conn)
    project(cluster, db, remote)
    with read_only(cluster, db) as conn:
        with pytest.raises(cli.RefusedError, match="0032"):
            certify_database(conn, pin_of(remote, 3))


def write_ledger(remote, root: Path) -> None:
    for rel in remote.ledger_keys():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(remote.bucket.objects[remote.key(rel)])


def test_cli_certifies_a_downloaded_ledger_and_compares(
    tmp_path, monkeypatch, capsys, remote
):
    write_ledger(remote, tmp_path / "ledger")
    pin = tmp_path / "pin.json"
    pin.write_text(json.dumps(pin_of(remote, 3).__dict__))
    monkeypatch.setenv("CKS_CREDENTIAL_SCOPE", "offline")
    monkeypatch.setattr(
        cli.certification, "load_denominators", lambda *_: denominators()
    )
    args = ["--source", "ledger-dir", "--ledger-dir", str(tmp_path / "ledger")]
    args += ["--pin", str(pin)]

    assert cli.main([*args, "--out-dir", str(tmp_path / "one")]) == 0
    first = tmp_path / "one/certification-ledger-dir.json"
    second = [*args, "--out-dir", str(tmp_path / "two"), "--compare", str(first)]
    assert cli.main(second) == 0
    assert (tmp_path / "two/certification-ledger-dir.json").read_bytes() == (
        first.read_bytes()
    )
    assert cli.main(second) == 2  # never overwrites
    other = tmp_path / "other.json"
    other.write_bytes(b"{}\n")
    assert (
        cli.main([*args, "--out-dir", str(tmp_path / "x"), "--compare", str(other)])
        == 2
    )
    assert not (tmp_path / "x/certification-ledger-dir.json").exists()
    assert "differs from the --compare report" in capsys.readouterr().err


@pytest.mark.parametrize("source", ["r2", "preview", "production"])
def test_cli_refuses_the_wrong_scope(source, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CKS_CREDENTIAL_SCOPE", "offline")
    code = cli.main(
        ["--source", source, "--pin", "x", "--out-dir", str(tmp_path / "out")]
    )
    assert code == 2 and "requires scope" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()
