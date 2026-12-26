"""The restricted-migration gate and the 0032 apply core, on disposable PostgreSQL."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import psycopg
import pytest

from cks_picks_cfb.db import production_history as guard
from cks_picks_cfb.db.disposable import create_disposable_database, drop_database
from cks_picks_cfb.db.migrations import (
    RESTRICTED,
    DisposableBootstrap,
    MigrationError,
    apply_migrations,
    discover_migrations,
    require_local_target,
)
from cks_picks_cfb.season.archive import (
    DisposablePgCluster,
    PgBinaryNotFoundError,
    find_postgres_binaries,
)
from cks_picks_cfb.season.history.projection import (
    ADVISORY_LOCK_KEY,
    HistoryProjector,
)
from scripts.pipeline import migrate_db
from tests.history_schema_helpers import drop_history, rewind_to_0031
from tests.season_history_fixtures import Remote, batch

try:
    PG_BIN = find_postgres_binaries()
except PgBinaryNotFoundError:
    pytest.skip("PostgreSQL server binaries not found", allow_module_level=True)

CONTRACTS = Path(__file__).resolve().parents[1] / "contracts"
MIGRATIONS = CONTRACTS / "migrations"
FILE_0032 = MIGRATIONS / "0032_history_outcomes.sql"
OWNER = "cks_owner"


@pytest.fixture(scope="module")
def cluster():
    with DisposablePgCluster(pg_bin_dir=PG_BIN) as running:
        yield running


@pytest.fixture(scope="module")
def server(cluster):
    """Superuser URL of the cluster's maintenance database."""
    return cluster._make_conninfo("postgres", user="postgres")


@pytest.fixture
def empty(cluster, server):
    """An empty stamped database: ``(owner URL, context, name)``."""
    database = create_disposable_database(server, owner=OWNER)
    yield (
        cluster._make_conninfo(database.name, user=OWNER),
        database.bootstrap,
        database.name,
    )
    drop_database(server, database.name)


@pytest.fixture
def db(cluster):
    """A fully bootstrapped database."""
    name = cluster.create_database("gate")
    yield name
    cluster.drop_database(name)


def url(cluster, name, user=OWNER):
    return cluster._make_conninfo(name, user=user)


def owner(cluster, name, user=OWNER):
    return cluster.connect(name, user=user, autocommit=True)


def recorded(conn):
    return [
        r[0]
        for r in conn.execute(
            "SELECT version FROM public.schema_migrations ORDER BY version"
        )
    ]


def untouched(conn_url):
    with psycopg.connect(conn_url) as conn:
        return conn.execute(
            "SELECT to_regclass('public.schema_migrations') IS NULL,"
            " to_regclass('public.games') IS NULL,"
            " to_regnamespace('history') IS NULL"
        ).fetchone() == (True, True, True)


def copy_contracts(tmp_path) -> Path:
    shutil.copytree(MIGRATIONS, tmp_path / "migrations")
    shutil.copy(CONTRACTS / "schema.sql", tmp_path / "schema.sql")
    return tmp_path / "migrations"


# -- the pinned file -----------------------------------------------------------


def test_restricted_hash_matches_the_file_and_the_snapshot_copy():
    text = FILE_0032.read_text(encoding="utf-8")
    assert hashlib.sha256(text.encode()).hexdigest() == RESTRICTED["0032"]
    assert (CONTRACTS / "schema.sql").read_text(encoding="utf-8").count(text) == 1


@pytest.mark.parametrize(
    "target", ["migrations/0032_history_outcomes.sql", "schema.sql"]
)
def test_a_changed_copy_is_refused_on_every_path(tmp_path, target):
    directory = copy_contracts(tmp_path)
    path = tmp_path / target
    path.write_text(
        path.read_text().replace("TO cks_pipeline;\n-- END", "TO cks_web;\n-- END")
    )
    # Refused before connecting: the URL is never used.
    with pytest.raises(MigrationError, match="restricted migration"):
        apply_migrations("host=/nonexistent", directory)
    with pytest.raises(MigrationError, match="restricted migration"):
        guard.apply_restricted_target("host=/nonexistent", directory, "0032", "local")


# -- bootstrap conditions ------------------------------------------------------


def test_verified_bootstrap_then_a_second_run(empty):
    conn_url, context, _ = empty
    first = apply_migrations(conn_url, MIGRATIONS, bootstrap=context)
    assert "0032" in first.applied and not first.held
    again = apply_migrations(conn_url, MIGRATIONS, bootstrap=context)
    assert (again.applied, again.held) == ([], [])
    ordinary = apply_migrations(conn_url, MIGRATIONS)
    assert (ordinary.applied, ordinary.held) == ([], [])


def test_an_empty_unverified_target_is_refused_before_any_write(empty):
    conn_url, _, _ = empty
    with pytest.raises(MigrationError, match="no disposable bootstrap context"):
        apply_migrations(conn_url, MIGRATIONS)
    assert untouched(conn_url)


def test_a_wrong_or_short_token_is_refused(empty):
    conn_url, _, _ = empty
    for token, message in (("x" * 64, "comment does not match"), ("short", "context")):
        with pytest.raises(MigrationError, match=message):
            apply_migrations(conn_url, MIGRATIONS, bootstrap=DisposableBootstrap(token))
    assert untouched(conn_url)


def test_a_database_without_the_comment_is_refused(cluster, server, empty):
    conn_url, context, name = empty
    with psycopg.connect(server, autocommit=True) as admin:
        admin.execute(f"COMMENT ON DATABASE {name} IS NULL")
    options = conn_url + f" options='-c cks.token={context.token}'"
    with pytest.raises(MigrationError, match="comment does not match"):
        apply_migrations(options, MIGRATIONS, bootstrap=context)
    assert untouched(conn_url)


@pytest.mark.parametrize(
    "name",
    [
        "PGHOST",
        "PGHOSTADDR",
        "PGPORT",
        "PGDATABASE",
        "PGSERVICE",
        "PGSERVICEFILE",
        "PGOPTIONS",
    ],
)
def test_a_redirecting_environment_is_refused(empty, monkeypatch, name):
    conn_url, context, _ = empty
    # libpq reads these at connect, so only the gate's own view of them is changed.
    from cks_picks_cfb.db import migrations

    monkeypatch.setattr(
        migrations.os, "environ", {name: "" if name == "PGOPTIONS" else "x"}
    )
    with pytest.raises(MigrationError, match=f"{name} must be unset"):
        apply_migrations(conn_url, MIGRATIONS, bootstrap=context)
    assert untouched(conn_url)


@pytest.mark.parametrize(
    "conninfo",
    [
        "host=db.example.com dbname=x",
        "host=localhost hostaddr=10.0.0.1 dbname=x",
        "host=localhost,db.example.com dbname=x",
        "service=prod host=localhost",
        "dbname=x",
        "postgresql://u@ep-1.neon.tech/x",
    ],
)
def test_only_socket_or_loopback_targets_are_local(conninfo):
    with pytest.raises(MigrationError, match="loopback"):
        require_local_target(conninfo, {})


def test_loopback_and_socket_targets_are_local():
    for conninfo in (
        "host=/tmp/x dbname=y",
        "postgresql://u:p@localhost:5432/y",
        "postgresql://u@127.0.0.1/y",
        "host=::1",
    ):
        require_local_target(conninfo, {})


def test_the_helper_never_stamps_an_existing_database(server, empty):
    _, context, name = empty
    with pytest.raises(psycopg.errors.DuplicateDatabase):
        create_disposable_database(server, name=name)
    with psycopg.connect(server) as admin:
        comment = admin.execute(
            "SELECT shobj_description(oid, 'pg_database') FROM pg_database"
            " WHERE datname = %s",
            (name,),
        ).fetchone()[0]
    assert comment == context.token


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE SCHEMA history",
        "CREATE TABLE public.games (id int)",
        "CREATE TABLE public.schema_migrations (version text, name text,"
        " checksum text); INSERT INTO public.schema_migrations VALUES ('1','a','b')",
    ],
)
def test_a_partial_database_is_refused_even_when_verified(empty, statement):
    conn_url, context, _ = empty
    with psycopg.connect(conn_url, autocommit=True) as conn:
        conn.execute(statement)
    with pytest.raises(MigrationError, match="partial database"):
        apply_migrations(conn_url, MIGRATIONS, bootstrap=context)


# -- holding and the ordinary run ----------------------------------------------


def test_ordinary_run_commits_earlier_migrations_and_holds_0032(cluster, db, tmp_path):
    with owner(cluster, db) as conn:
        drop_history(conn)
    result = apply_migrations(url(cluster, db), MIGRATIONS)
    assert (result.applied, result.held) == (["0031"], ["0032"])
    with owner(cluster, db) as conn:
        assert recorded(conn)[-1] == "0031"
        assert (
            guard.check_history_state(conn, owner=OWNER, pipeline="cks_pipeline")
            == "0031"
        )
    # A later unrestricted migration waits behind the held one.
    directory = copy_contracts(tmp_path)
    (directory / "0033_later.sql").write_text("CREATE TABLE public.later (id int);")
    result = apply_migrations(url(cluster, db), directory)
    assert (result.applied, result.held) == ([], ["0032", "0033"])
    with pytest.raises(SystemExit, match="0033"):
        migrate_db.report(result)


def test_a_recorded_0032_with_another_checksum_is_refused(cluster, db):
    with owner(cluster, db) as conn:
        conn.execute(
            "UPDATE public.schema_migrations SET checksum = repeat('a', 64)"
            " WHERE version = '0032'"
        )
    with pytest.raises(MigrationError, match="checksum changed"):
        apply_migrations(url(cluster, db), MIGRATIONS)


# -- state, fingerprints, privileges -------------------------------------------


def test_bootstrap_double_bootstrap_and_upgrade_give_one_fingerprint(
    cluster, db, empty
):
    conn_url, _, _ = empty
    with psycopg.connect(conn_url, autocommit=True) as conn:
        conn.execute((CONTRACTS / "schema.sql").read_text())
        found = [guard.history_fingerprint(conn)]
    # The template ran the snapshot and then 0031 and 0032 again.
    with owner(cluster, db) as conn:
        found.append(guard.history_fingerprint(conn))
        assert (
            guard.check_history_state(conn, owner=OWNER, pipeline="cks_pipeline")
            == "0032"
        )
        rewind_to_0031(conn)
        assert guard.history_fingerprint(conn) == guard.FINGERPRINTS["0031"]
        apply(conn)
        found.append(guard.history_fingerprint(conn))
        # Exact grants again after 0031 re-executes and 0032 follows it.
        for migration in discover_migrations(MIGRATIONS)[-2:]:
            conn.execute(migration.sql)
        guard.check_history_state(conn, owner=OWNER, pipeline="cks_pipeline")
    assert found == [guard.FINGERPRINTS["0032"]] * 3


def test_forecast_market_and_coverage_objects_are_unchanged_by_0032(cluster, db):
    remote = Remote()
    remote.writer().commit(batch(3))
    queries = [
        "SELECT * FROM history.forecast",
        "SELECT * FROM history.forecast_attestation",
        "SELECT * FROM history.market_snapshot",
        "SELECT * FROM history.market_at('1001', 'spread',"
        " 'latest_capture_at_or_before_cutoff', 'infinity')",
        "SELECT * FROM history.coverage_matrix",
    ]

    def snapshot(conn):
        return [sorted(map(repr, conn.execute(q).fetchall())) for q in queries]

    with owner(cluster, db) as conn:
        rewind_to_0031(conn)
        HistoryProjector(conn).load(remote.reader())
        before = snapshot(conn)
        apply(conn)
        assert snapshot(conn) == before


# -- explicit apply ------------------------------------------------------------


def apply(conn, **kwargs):
    arguments = {"owner": OWNER, "pipeline": "cks_pipeline", "ledger": None} | kwargs
    return guard.apply_restricted(
        conn, discover_migrations(MIGRATIONS), "0032", **arguments
    )


@pytest.fixture
def at_0031(cluster, db):
    """A 0031 database holding two manifests; yields ``(connection, pin, remote)``."""
    remote = Remote()
    writer = remote.writer()
    writer.commit(batch(1))
    writer.commit(batch(1, start=2))
    with owner(cluster, db) as conn:
        rewind_to_0031(conn)
        head = HistoryProjector(conn).load(remote.reader()).head
        yield conn, guard.LedgerPin(*head, 6), remote


def still_0031(conn):
    assert recorded(conn)[-1] == "0031"
    assert guard.history_fingerprint(conn) == guard.FINGERPRINTS["0031"]


def test_apply_checks_the_pin_then_a_rerun_passes_after_later_manifests(at_0031):
    conn, pin, remote = at_0031
    assert apply(conn, ledger=pin) == ["0032"]
    writer = remote.writer()
    writer.commit(batch(1, start=3))
    HistoryProjector(conn).load(remote.reader())
    assert apply(conn, ledger=pin) == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"seq": 3}, "ledger head or event count"),
        ({"manifest_sha256": "0" * 64}, "ledger head or event count"),
        ({"events": 7}, "ledger head or event count"),
    ],
)
def test_apply_refuses_another_ledger(at_0031, change, message):
    conn, pin, _ = at_0031
    values = {"seq": pin.seq, "manifest_sha256": pin.manifest_sha256} | {
        "events": pin.events
    }
    with pytest.raises(MigrationError, match=message):
        apply(conn, ledger=guard.LedgerPin(**(values | change)))
    still_0031(conn)


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        (
            "INSERT INTO public.schema_migrations VALUES ('9999', 'x', repeat('a', 64))",
            "differs from reviewed state",
        ),
        (
            "UPDATE public.schema_migrations SET checksum = repeat('a', 64)"
            " WHERE version = '0030'",
            "differs from reviewed state",
        ),
        (
            "DELETE FROM public.schema_migrations WHERE version = '0030'",
            "differs from reviewed state",
        ),
        ("DROP TRIGGER no_truncate ON history.event", "differs in: triggers"),
        ("GRANT USAGE ON SCHEMA history TO cks_web", "history schema privileges"),
        ("DELETE FROM public.schema_migrations WHERE version = '0031'", "reviewed"),
    ],
)
def test_apply_refuses_a_drifted_target(at_0031, statement, message):
    conn, pin, _ = at_0031
    conn.execute(statement)
    with pytest.raises(MigrationError, match=message):
        apply(conn, ledger=pin)
    assert conn.execute("SELECT to_regclass('history.grade_audit') IS NULL").fetchone()[
        0
    ]


def test_apply_refuses_another_role_release_or_a_busy_projector(cluster, db, at_0031):
    conn, pin, _ = at_0031
    with pytest.raises(MigrationError, match="requires role"):
        apply(conn, owner="neondb_owner")
    with owner(cluster, db, "cks_preview_pipeline") as other:
        with pytest.raises(MigrationError, match="requires role"):
            apply(other)
    with pytest.raises(MigrationError, match="exactly one active"):
        apply(conn, expected_active_release="rel")
    with owner(cluster, db) as busy, busy.transaction():
        busy.execute("SELECT pg_advisory_xact_lock(%s)", (ADVISORY_LOCK_KEY,))
        with pytest.raises(psycopg.errors.LockNotAvailable):
            apply(conn, lock_timeout="100ms")
    still_0031(conn)


def test_a_failed_post_check_rolls_back_to_an_intact_0031(cluster, db, at_0031):
    conn, pin, _ = at_0031
    with cluster.connect(db, user="postgres", autocommit=True) as admin:
        admin.execute(
            f"ALTER DEFAULT PRIVILEGES FOR ROLE {OWNER} IN SCHEMA history"
            " GRANT SELECT ON TABLES TO cks_web_reader"
        )
    with pytest.raises(MigrationError, match="unexpected history grants"):
        apply(conn, ledger=pin)
    still_0031(conn)
    assert conn.execute("SELECT count(*) FROM history.result").fetchone() == (0,)


def test_full_check_under_preview_style_ownership(cluster, db):
    migrator = guard.PREVIEW_OWNER_ROLE
    with cluster.connect(db, user="postgres", autocommit=True) as admin:
        admin.execute(
            f"DO $$ BEGIN CREATE ROLE {migrator} LOGIN; EXCEPTION WHEN duplicate_object"
            " THEN NULL; END $$"
        )
        drop_history(admin)
        admin.execute(f"ALTER TABLE public.schema_migrations OWNER TO {migrator}")
        admin.execute(f"GRANT CREATE ON DATABASE {db} TO {migrator}")
    roles = {"owner": migrator, "pipeline": guard.PREVIEW_PIPELINE_ROLE}
    with owner(cluster, db, migrator) as conn:
        rewind_to_0031(conn)
        assert guard.check_history_state(conn, **roles) == "0031"
        assert apply(conn, **roles) == ["0032"]
        assert guard.check_history_state(conn, **roles) == "0032"
        with pytest.raises(MigrationError, match="not all owned by neondb_owner"):
            guard.check_history_state(conn)


@pytest.mark.parametrize("target", ["preview", "production"])
def test_reviewed_targets_check_the_url_before_connecting(monkeypatch, target):
    monkeypatch.setattr(psycopg, "connect", lambda *a, **k: pytest.fail("connected"))
    conn_url = "postgresql://u:p@ep-x.us-east-1.aws.neon.tech/neondb?sslmode=require"
    release = "rel" if target == "production" else None
    with pytest.raises(MigrationError, match=f"not the pinned {target.title()}"):
        guard.apply_restricted_target(
            conn_url, MIGRATIONS, "0032", target, expected_active_release=release
        )
    if target == "production":
        with pytest.raises(MigrationError, match="expected active release"):
            guard.apply_restricted_target(conn_url, MIGRATIONS, "0032", target)


# -- CLI -----------------------------------------------------------------------


@pytest.fixture
def cli(monkeypatch):
    monkeypatch.setattr(migrate_db, "load_dotenv", lambda: None)

    def run(*args):
        monkeypatch.setattr(
            "sys.argv", ["migrate_db.py", "--migrations", str(MIGRATIONS), *args]
        )
        migrate_db.main()

    return run


def test_the_two_local_commands(cli, cluster, server, capsys):
    name = "local_bootstrap_test"
    cli("--database-url", server, "--bootstrap-local", name)
    try:
        assert "0032" in capsys.readouterr().out
        target = url(cluster, name, "postgres")
        with psycopg.connect(target, autocommit=True) as conn:
            rewind_to_0031(conn)
        cli("--database-url", target)
        assert "Held migrations: 0032" in capsys.readouterr().out
        cli("--database-url", target, "--restricted", "0032", "--target", "local")
        assert "Applied migrations: 0032" in capsys.readouterr().out
        cli("--database-url", target, "--restricted", "0032", "--target", "local")
        assert "Applied migrations: none" in capsys.readouterr().out
        with pytest.raises(psycopg.errors.DuplicateDatabase):
            cli("--database-url", server, "--bootstrap-local", name)
    finally:
        drop_database(server, name)


@pytest.mark.parametrize(
    "command",
    [("--bootstrap-local", "x1"), ("--restricted", "0032", "--target", "local")],
)
def test_local_commands_refuse_a_remote_host(cli, monkeypatch, command):
    monkeypatch.setattr(psycopg, "connect", lambda *a, **k: pytest.fail("connected"))
    with pytest.raises(MigrationError, match="loopback"):
        cli("--database-url", "postgresql://u@db.example.com/x", *command)


@pytest.mark.parametrize(
    "command",
    [
        ("--restricted", "0032"),
        ("--target", "local"),
        ("--restricted", "0031", "--target", "local"),
        ("--restricted", "0032", "--target", "preview"),
        ("--restricted", "0032", "--target", "production"),
    ],
)
def test_cli_refuses_incomplete_or_unisolated_restricted_commands(cli, command):
    with pytest.raises(SystemExit) as error:
        cli("--database-url", "host=/nonexistent", *command)
    assert error.value.code == 2
