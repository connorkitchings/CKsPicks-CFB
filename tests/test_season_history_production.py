"""Production history guard and runner: disposable PostgreSQL and fake R2 only.

The URL check is replaced for database tests (the disposable cluster is socket-only);
its own tests use a synthetic pinned digest and never connect.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import psycopg
import pytest

from cks_picks_cfb.db import production_history as guard
from cks_picks_cfb.db.migrations import (
    MigrationError,
    MigrationResult,
    apply_migrations,
    discover_migrations,
)
from cks_picks_cfb.season.archive import (
    DisposablePgCluster,
    PgBinaryNotFoundError,
    find_postgres_binaries,
)
from cks_picks_cfb.season.history.projection import HistoryProjector, ordered_hash
from scripts.ops import history_preview
from scripts.ops import history_production as runner
from scripts.pipeline import migrate_db
from tests.history_schema_helpers import drop_history
from tests.season_history_fixtures import PREFIX, Remote, batch

try:
    PG_BIN = find_postgres_binaries()
except PgBinaryNotFoundError:
    PG_BIN = None

needs_pg = pytest.mark.skipif(PG_BIN is None, reason="PostgreSQL binaries not found")

MIGRATIONS = Path(__file__).resolve().parents[1] / "contracts/migrations"
OWNER = guard.OWNER_ROLE
PIPELINE = guard.PIPELINE_ROLE
RELEASE = "rel-active"
CEILING = 10**12
HOST = "ep-test-123.us-east-1.aws.neon.tech"
BARE_URL = f"postgresql://u:secret@{HOST}/neondb"
URL = BARE_URL + "?sslmode=require"


# -- URL check ---------------------------------------------------------------


@pytest.fixture
def pinned(monkeypatch):
    digest = hashlib.sha256(b"ep-test-123.us-east-1.aws.neon.tech/neondb").hexdigest()
    monkeypatch.setattr(guard, "PRODUCTION_TARGET_DIGEST", digest)
    return digest


def test_url_check_accepts_direct_and_pooler_and_matches_preview_digest(pinned):
    pooler = URL.replace("ep-test-123", "ep-test-123-pooler")
    params = "&channel_binding=require&connect_timeout=5&application_name=x"
    for url in (
        URL,
        pooler,
        URL + params,
        BARE_URL + "?sslmode=verify-ca",
        BARE_URL + "?sslmode=verify-full",
        URL.replace("/neondb", ":5432/neondb"),
    ):
        assert guard.check_production_url(url, {}) == pinned
        assert history_preview.target(url) == pinned


@pytest.mark.parametrize(
    "url",
    [
        URL.replace("ep-test-123", "ep-other-9"),
        URL.replace("/neondb", "/other"),
        URL.replace("neon.tech", "neon.example"),
        URL.replace("/neondb", ":6543/neondb"),
        URL.replace("postgresql://", "https://"),
        URL.replace("@", "@elsewhere,"),
        URL.replace("/neondb", "/neon%64b"),
        URL.replace("ep-test-123", "ep-test-12%33"),
        URL.replace("secret@", "secret@elsewhere@"),
        URL.replace("/neondb", "@elsewhere.example/neondb"),
        URL + "#fragment",
        f"host={HOST} dbname=neondb sslmode=require",
        BARE_URL,
        *(
            f"{BARE_URL}?sslmode={mode}"
            for mode in ("disable", "allow", "prefer", "require&sslmode=disable")
        ),
        *(
            f"{URL}&{name}=x"
            for name in ("options", "host", "hostaddr", "dbname", "user", "service")
        ),
    ],
)
def test_url_check_refuses(pinned, url):
    with pytest.raises(MigrationError) as error:
        guard.check_production_url(url, {})
    assert "secret" not in str(error.value) and "ep-" not in str(error.value)


@pytest.mark.parametrize("name", ["PGHOST", "PGOPTIONS", "PGSERVICE"])
def test_url_check_refuses_pg_environment(pinned, name):
    with pytest.raises(MigrationError, match="PG"):
        guard.check_production_url(URL, {name: "x"})


def test_library_checks_the_url_before_connecting(monkeypatch):
    monkeypatch.setattr(psycopg, "connect", lambda *a, **k: pytest.fail("connected"))
    with pytest.raises(MigrationError):
        apply_migrations(
            URL, MIGRATIONS, production_history_only=True, expected_active_release="r"
        )


# -- migrate_db CLI ----------------------------------------------------------


@pytest.fixture
def cli(monkeypatch):
    for key in list(os.environ):
        if key.startswith(("CFB_R2", "PG")) or any(
            word in key.upper()
            for word in (
                "SECRET",
                "PASSWORD",
                "TOKEN",
                "_KEY",
                "DATABASE_URL",
                "ACCOUNT_ID",
            )
        ):
            monkeypatch.delenv(key)
    monkeypatch.setenv("CKS_CREDENTIAL_SCOPE", "history-read")
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setattr(migrate_db, "load_dotenv", lambda: None)
    calls = []
    monkeypatch.setattr(
        migrate_db,
        "apply_migrations",
        lambda url, path, **kwargs: calls.append(kwargs) or MigrationResult([], []),
    )

    def run(*args):
        monkeypatch.setattr("sys.argv", ["migrate_db.py", *args])
        migrate_db.main()
        return calls

    return run


BASE = ("--database-env", "DATABASE_URL", "--production-history-only")
EXPECT = ("--expected-active-release", RELEASE)


def test_cli_passes_the_expected_release(cli):
    assert cli(*BASE, *EXPECT) == [
        {"production_history_only": True, "expected_active_release": RELEASE}
    ]


@pytest.mark.parametrize(
    "args",
    [
        BASE,
        ("--database-url", URL, "--production-history-only", *EXPECT),
        (
            "--database-env",
            "PREVIEW_DATABASE_URL",
            "--production-history-only",
            *EXPECT,
        ),
        (*BASE, *EXPECT, "--preview-history-only"),
        (*BASE, *EXPECT, "--migrations", "tests"),
        (*BASE, *EXPECT, "--target-digest", "a" * 64),
        ("--database-env", "DATABASE_URL", *EXPECT),
    ],
)
def test_cli_refuses_arguments(cli, monkeypatch, args):
    monkeypatch.setenv("PREVIEW_DATABASE_URL", URL)
    with pytest.raises(SystemExit) as error:
        cli(*args)
    assert error.value.code == 2


@pytest.mark.parametrize("name", ["CKS_CREDENTIAL_SCOPE", "PYTHON_DOTENV_DISABLED"])
def test_cli_requires_the_isolated_environment(cli, monkeypatch, name):
    monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as error:
        cli(*BASE, *EXPECT)
    assert error.value.code == 2


@pytest.mark.parametrize(
    ("url", "message"),
    [
        (URL.replace("ep-test-123", "ep-other-9"), "not the pinned Preview target"),
        (URL.replace("/neondb", "/other"), "not the pinned Preview target"),
        (BARE_URL, "URL must require SSL"),
        (BARE_URL + "?sslmode=disable", "URL must require SSL"),
        (BARE_URL + "?sslmode=prefer", "URL must require SSL"),
    ],
)
def test_cli_preview_history_checks_the_url_before_connecting(
    cli, monkeypatch, capsys, url, message
):
    digest = hashlib.sha256(f"{HOST}/neondb".encode()).hexdigest()
    monkeypatch.setattr(guard, "PREVIEW_TARGET_DIGEST", digest)
    monkeypatch.setattr(migrate_db, "apply_migrations", apply_migrations)
    monkeypatch.setattr(psycopg, "connect", lambda *a, **k: pytest.fail("connected"))
    monkeypatch.setenv("DATABASE_URL", url)
    with pytest.raises(MigrationError, match=message) as error:
        cli("--database-env", "DATABASE_URL", "--preview-history-only")
    output = "".join(capsys.readouterr()) + str(error.value)
    assert "secret" not in output and "neon" not in output


def test_cli_preview_history_connects_to_the_pinned_target(cli, monkeypatch):
    digest = hashlib.sha256(f"{HOST}/neondb".encode()).hexdigest()
    monkeypatch.setattr(guard, "PREVIEW_TARGET_DIGEST", digest)
    monkeypatch.setattr(migrate_db, "apply_migrations", apply_migrations)

    def connect(url):
        assert url == URL
        raise ConnectionAbortedError

    monkeypatch.setattr(psycopg, "connect", connect)
    with pytest.raises(ConnectionAbortedError):
        cli("--database-env", "DATABASE_URL", "--preview-history-only")


# -- disposable database -----------------------------------------------------


@pytest.fixture(scope="module")
def cluster():
    with DisposablePgCluster(pg_bin_dir=PG_BIN) as running:
        name = running.create_database("roles")
        with running.connect(name, user="postgres") as admin:
            admin.execute(f"CREATE ROLE {OWNER} LOGIN")
            admin.execute("CREATE ROLE cks_prod_web LOGIN IN ROLE cks_web")
            admin.execute("CREATE ROLE other_owner LOGIN")
        running.drop_database(name)
        yield running


def sql(cluster, db, statement, *, user="postgres"):
    with cluster.connect(db, user=user) as conn:
        cursor = conn.execute(statement)
        return cursor.fetchall() if cursor.description else None


def rewrite_release(cluster, db, assignment):
    """Change a release row, bypassing the immutability triggers."""
    with cluster.connect(db, user="postgres") as admin:
        admin.execute("SET session_replication_role = replica")
        admin.execute(f"UPDATE public.season_releases SET {assignment}")


def add_release(cluster, db, release, *, environment="production", season=2026):
    digest = "a" * 64
    with cluster.connect(db, user="postgres") as admin:
        admin.execute("SET session_replication_role = replica")
        admin.execute(
            "INSERT INTO public.season_releases (release_id, environment, season,"
            " model_manifest_sha256, revision_manifest_sha256, workflow_version,"
            " grading_policy_sha256, code_sha, config_sha, run_manifest_uri,"
            " run_manifest_sha256, verification_uri, verification_sha256, active_week,"
            " status, projection_checks) VALUES (%s, %s, %s, %s, %s, 'w', %s, 'c',"
            " 'c', 'u', %s, 'u', %s, 1, 'active', '{}')",
            (release, environment, season, *([digest] * 5)),
        )


@pytest.fixture
def db(cluster, monkeypatch):
    """A Production-like database at migration 0030, owned by neondb_owner."""
    name = cluster.create_database("prod")
    with cluster.connect(name, user="postgres") as admin:
        drop_history(admin)
        admin.execute(f"ALTER TABLE public.schema_migrations OWNER TO {OWNER}")
        admin.execute(f"GRANT CREATE ON DATABASE {name} TO {OWNER}")
        admin.execute(f"GRANT SELECT ON public.season_releases TO {OWNER}")
    add_release(cluster, name, RELEASE)
    monkeypatch.setattr(guard, "check_production_url", lambda url, env: "digest")
    yield name
    cluster.drop_database(name)


def dsn(cluster, db, user):
    with cluster.connect(db, user=user) as conn:
        return conn.info.dsn


def migrate(
    cluster, db, *, user=OWNER, release=RELEASE, directory=MIGRATIONS, url=None
):
    return apply_migrations(
        url or dsn(cluster, db, user),
        directory,
        production_history_only=True,
        expected_active_release=release,
    ).applied


def upgrade(cluster, db):
    """0031 through the Production path, then 0032 through the restricted core."""
    migrate(cluster, db)
    with cluster.connect(db, user=OWNER, autocommit=True) as conn:
        guard.apply_restricted(
            conn,
            discover_migrations(MIGRATIONS),
            "0032",
            owner=OWNER,
            pipeline=PIPELINE,
            ledger=None,
        )


def untouched(cluster, db):
    return sql(
        cluster,
        db,
        "SELECT to_regnamespace('history') IS NULL, NOT EXISTS"
        " (SELECT 1 FROM public.schema_migrations WHERE version = '0031')",
    ) == [(True, True)]


@needs_pg
def test_migration_applies_once_and_matches_the_pinned_state(cluster, db):
    assert migrate(cluster, db) == ["0031"]
    assert migrate(cluster, db) == []
    with cluster.connect(db, user=PIPELINE) as conn:
        assert guard.history_fingerprint(conn) == guard.PINNED_FINGERPRINT
        guard.check_history_state(conn)


@needs_pg
@pytest.mark.parametrize("user", ["other_owner", PIPELINE, "cks_owner"])
def test_migration_refuses_other_roles(cluster, db, user):
    with pytest.raises(MigrationError, match="requires role"):
        migrate(cluster, db, user=user)
    assert untouched(cluster, db)


@needs_pg
def test_migration_refuses_set_role(cluster, db):
    url = psycopg.conninfo.make_conninfo(
        dsn(cluster, db, "postgres"), options=f"-c role={OWNER}"
    )
    with pytest.raises(MigrationError, match="requires role"):
        migrate(cluster, db, url=url)
    assert untouched(cluster, db)


@needs_pg
def test_migration_requires_exactly_the_expected_active_release(cluster, db):
    with pytest.raises(MigrationError, match="differs from the expected"):
        migrate(cluster, db, release="rel-other")
    add_release(cluster, db, "rel-second", season=2025)
    with pytest.raises(MigrationError, match="exactly one"):
        migrate(cluster, db)
    rewrite_release(cluster, db, "environment = 'preview'")
    with pytest.raises(MigrationError, match="exactly one"):
        migrate(cluster, db)
    assert untouched(cluster, db)


@needs_pg
@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO public.schema_migrations VALUES ('9999', 'x', repeat('a', 64))",
        "DELETE FROM public.schema_migrations WHERE version = '0030'",
        "UPDATE public.schema_migrations SET checksum = repeat('a', 64)"
        " WHERE version = '0030'",
        "INSERT INTO public.schema_migrations VALUES ('0031', 'x', repeat('a', 64))",
    ],
)
def test_migration_refuses_unreviewed_history(cluster, db, statement):
    sql(cluster, db, statement)
    with pytest.raises(MigrationError, match="differs from reviewed state"):
        migrate(cluster, db)
    assert sql(cluster, db, "SELECT to_regnamespace('history') IS NULL") == [(True,)]


@needs_pg
def test_migration_refuses_a_changed_0031_file(cluster, db, tmp_path):
    directory = tmp_path / "migrations"
    directory.mkdir()
    for path in MIGRATIONS.glob("*.sql"):
        (directory / path.name).write_bytes(path.read_bytes())
    changed = directory / "0031_history_schema.sql"
    changed.write_text(changed.read_text() + "-- edited\n")
    with pytest.raises(MigrationError, match="reviewed migration"):
        migrate(cluster, db, directory=directory)
    assert untouched(cluster, db)


@needs_pg
@pytest.mark.parametrize("owner", [OWNER, "other_owner"])
def test_migration_refuses_a_preexisting_empty_schema(cluster, db, owner):
    sql(cluster, db, f"CREATE SCHEMA history AUTHORIZATION {owner}")
    with pytest.raises(MigrationError, match="already exists"):
        migrate(cluster, db)


@needs_pg
def test_failed_post_apply_check_rolls_back_schema_and_ledger_row(cluster, db):
    sql(
        cluster,
        db,
        f"ALTER DEFAULT PRIVILEGES FOR ROLE {OWNER} GRANT SELECT ON TABLES"
        " TO cks_prod_web",
    )
    with pytest.raises(MigrationError, match="cks_prod_web has history table"):
        migrate(cluster, db)
    assert untouched(cluster, db)


DRIFT = {
    "missing trigger": ("DROP TRIGGER no_truncate ON history.event", "triggers"),
    "disabled trigger": (
        "ALTER TABLE history.event DISABLE TRIGGER no_mutation",
        "triggers",
    ),
    "altered function": (
        "CREATE OR REPLACE FUNCTION history.reject_mutation() RETURNS trigger"
        " LANGUAGE plpgsql AS 'BEGIN RETURN NEW; END;'",
        "functions",
    ),
    "extra table": ("CREATE TABLE history.extra (id int)", "relations"),
    "extra type": ("CREATE TYPE history.extra AS ENUM ('a')", "other"),
    "extra rule": (
        "CREATE RULE swallow AS ON INSERT TO history.event DO INSTEAD NOTHING",
        "other",
    ),
    "extra column": ("ALTER TABLE history.event ADD extra int", "columns"),
    "dropped constraint": (
        "ALTER TABLE history.event DROP CONSTRAINT event_payload_check",
        "constraints",
    ),
    "dropped index": ("DROP INDEX history.idx_history_event_type_key", "indexes"),
    "web table grant": (
        "GRANT SELECT ON history.event TO cks_web",
        "web has history table",
    ),
    "web column grant": (
        "GRANT SELECT (event_id) ON history.event TO cks_prod_web",
        "cks_prod_web has",
    ),
    "web usage": ("GRANT USAGE ON SCHEMA history TO cks_web", "web has history schema"),
    "pipeline update": (
        "GRANT UPDATE ON history.event TO cks_pipeline",
        "UPDATE privilege",
    ),
    "pipeline column update": (
        "GRANT UPDATE (payload) ON history.event TO cks_prod_pipeline",
        "UPDATE privilege",
    ),
    "pipeline create": (
        "GRANT CREATE ON SCHEMA history TO cks_pipeline",
        "schema privileges",
    ),
    "public function": (
        "GRANT EXECUTE ON FUNCTION history.try_timestamptz(text) TO PUBLIC",
        "PUBLIC",
    ),
    "public table": (
        "GRANT SELECT ON history.forecast TO PUBLIC",
        "web has history table",
    ),
    "view filtered": (
        "CREATE OR REPLACE VIEW history.forecast AS"
        " SELECT * FROM history.forecast_as_of(NULL) WHERE false",
        "view definition",
    ),
    "view as of": (
        "CREATE OR REPLACE VIEW history.market_snapshot AS"
        " SELECT * FROM history.market_snapshot_as_of(1)",
        "view definition",
    ),
    "strict function": (
        "ALTER FUNCTION history.effective_events(bigint) STRICT",
        "functions",
    ),
    "parallel function": (
        "ALTER FUNCTION history.effective_events(bigint) PARALLEL SAFE",
        "functions",
    ),
    "leakproof function": (
        "ALTER FUNCTION history.try_timestamptz(text) LEAKPROOF",
        "functions",
    ),
    "argument default": (
        "DO $do$ BEGIN EXECUTE replace("
        "pg_get_functiondef('history.result_record_as_of(bigint)'::regprocedure),"
        " 'DEFAULT NULL::bigint', 'DEFAULT 1'); END $do$",
        "functions",
    ),
    "repointed trigger": (
        "CREATE FUNCTION public.reject_mutation() RETURNS trigger LANGUAGE plpgsql"
        " AS 'BEGIN RETURN NEW; END;';"
        "DROP TRIGGER no_mutation ON history.event;"
        "CREATE TRIGGER no_mutation BEFORE UPDATE OR DELETE ON history.event"
        " FOR EACH ROW EXECUTE FUNCTION public.reject_mutation()",
        "triggers",
    ),
    "unlogged table": ("ALTER TABLE history.event SET UNLOGGED", "relations"),
    "table option": ("ALTER TABLE history.event SET (fillfactor = 50)", "relations"),
    "view option": (
        "ALTER VIEW history.forecast SET (security_barrier = true)",
        "relations",
    ),
    "inherited by a public table": (
        "CREATE TABLE public.child () INHERITS (history.event)",
        "inherits",
    ),
    "inherits a public table": (
        "CREATE TABLE public.parent (); ALTER TABLE history.event"
        " INHERIT public.parent",
        "inherits",
    ),
    "partial index": (
        "DROP INDEX history.idx_history_event_type_key;"
        "CREATE INDEX idx_history_event_type_key ON history.event"
        " (event_type, logical_key) WHERE false",
        "indexes",
    ),
    "index opclass": (
        "DROP INDEX history.idx_history_event_type_key;"
        "CREATE INDEX idx_history_event_type_key ON history.event"
        " (event_type text_pattern_ops, logical_key)",
        "indexes",
    ),
    "missing view grant": (
        "REVOKE SELECT ON history.forecast FROM cks_pipeline",
        "missing view forecast cks_pipeline SELECT",
    ),
    "missing execute grant": (
        "REVOKE EXECUTE ON FUNCTION history.try_timestamptz(text) FROM cks_pipeline",
        "missing function",
    ),
    "other grantee": (
        "GRANT SELECT ON history.event TO other_owner",
        "extra table event other_owner",
    ),
    "grant option": (
        "GRANT SELECT ON history.event TO cks_pipeline WITH GRANT OPTION",
        "unexpected history grants",
    ),
    "wrong owner": ("ALTER TABLE history.event OWNER TO other_owner", "owned by"),
}


OWNER_CASES = {"extra table", "extra type"}


@needs_pg
@pytest.mark.parametrize("case", DRIFT)
def test_recovery_refuses_a_changed_schema(cluster, db, case):
    upgrade(cluster, db)
    statement, message = DRIFT[case]
    # New objects must be owner-created, or the ownership check would fire first.
    sql(cluster, db, statement, user=OWNER if case in OWNER_CASES else "postgres")
    with pytest.raises(MigrationError, match=message):
        migrate(cluster, db)


@needs_pg
@pytest.mark.parametrize("group", ["cks_pipeline", PIPELINE, OWNER])
def test_web_login_may_not_be_a_noinherit_member(cluster, db, group):
    migrate(cluster, db)
    sql(cluster, db, "ALTER ROLE cks_prod_web NOINHERIT")
    try:
        sql(cluster, db, f"GRANT {group} TO cks_prod_web")
        with pytest.raises(MigrationError, match="is a member of"):
            migrate(cluster, db)
    finally:
        sql(cluster, db, f"REVOKE {group} FROM cks_prod_web")
        sql(cluster, db, "ALTER ROLE cks_prod_web INHERIT")


@needs_pg
def test_recovery_refuses_a_recorded_0031_without_its_schema(cluster, db):
    migrate(cluster, db)
    sql(cluster, db, "DROP SCHEMA history CASCADE")
    with pytest.raises(MigrationError, match="schema is missing"):
        migrate(cluster, db)


# -- runner ------------------------------------------------------------------


def make_ledger(root: Path, starts) -> runner.Baseline:
    """Download a synthetic ledger into ``root/ledger`` and describe it."""
    remote = Remote()
    writer = remote.writer()
    for start in starts:
        writer.commit(batch(1, start=start))
    objects = {}
    for key, raw in remote.snapshot().items():
        rel = key.removeprefix(PREFIX)
        if not rel.startswith(("ledger/segments/", "ledger/manifests/")):
            continue
        path = root / "ledger" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        objects[rel] = {"sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw)}
    entries = list(remote.reader().read())
    rows = [
        (e["event_id"], *e["ledger_position"])
        for entry in entries
        for e in entry.events
    ]
    return runner.Baseline(
        objects,
        (entries[-1].seq, entries[-1].manifest_sha256),
        len(rows),
        ordered_hash(rows),
    )


def private(path: Path) -> Path:
    path.mkdir(mode=0o700)
    return path


@pytest.fixture
def run(cluster, db, monkeypatch, tmp_path):
    """Invoke the runner's CLI against the disposable database."""
    root = private(tmp_path / "root")
    baseline = make_ledger(root, range(1, 7))
    current = {"baseline": baseline}
    monkeypatch.setattr(runner, "committed_baseline", lambda: current["baseline"])
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")

    def invoke(*args, role=PIPELINE, root=root, baseline=None):
        current["baseline"] = baseline or current["baseline"]
        offline = "--check-ledger" in args
        monkeypatch.setenv(
            "CKS_CREDENTIAL_SCOPE", "offline" if offline else "history-read"
        )
        if not offline:
            monkeypatch.setenv("DATABASE_URL", dsn(cluster, db, role))
        runner.main(["--root", str(root), *args])

    invoke.root = root
    return invoke


def preflight(run, *, role="pipeline", ceiling=CEILING, release=RELEASE, **kwargs):
    extra = ("--capacity-limit-bytes", str(ceiling)) if ceiling else ()
    run(
        "--preflight",
        "--role",
        role,
        "--expected-active-release",
        release,
        *extra,
        role=runner.ROLES[role],
        **kwargs,
    )


def load(run, **kwargs):
    run("--load", "--capacity-limit-bytes", str(CEILING), **kwargs)


def receipt(run, name):
    return json.loads((run.root / name).read_bytes())


def rows(cluster, db):
    return sql(
        cluster,
        db,
        "SELECT (SELECT count(*) FROM history.event),"
        " (SELECT count(*) FROM history.manifest_head)",
    )[0]


@needs_pg
def test_preflight_load_and_verify(cluster, db, run):
    preflight(run, role="owner")
    preflight(run)
    assert receipt(run, "preflight-owner.json")["pending"] == ["0031"]
    assert "serving_digest" not in receipt(run, "preflight-owner.json")
    migrate(cluster, db)
    preflight(run, role="owner")
    load(run)
    assert receipt(run, "loaded.json")["loaded"] == [1, 2, 3, 4, 5, 6]
    load(run)
    assert receipt(run, "loaded.json")["loaded"] == []
    assert receipt(run, "loaded.json")["capacity_before"]["expected_growth_bytes"] == 0
    run("--verify")
    verified = receipt(run, "verified.json")
    assert verified["events"] == 18 and sum(verified["events_by_type"].values()) == 18
    preflight(run)
    status = receipt(run, "preflight-pipeline.json")
    assert status["capacity"]["expected_growth_bytes"] == 0 and not status["problems"]


@needs_pg
def test_preflight_stops_on_mismatch(cluster, db, run):
    with pytest.raises(SystemExit, match="preflight failed"):
        preflight(run, release="rel-other")
    assert receipt(run, "preflight-pipeline.json")["problems"]
    sql(cluster, db, f"CREATE SCHEMA history AUTHORIZATION {OWNER}")
    with pytest.raises(SystemExit, match="preflight failed"):
        preflight(run)
    with pytest.raises(SystemExit, match="unexpected role"):
        run(
            "--preflight",
            "--role",
            "owner",
            "--expected-active-release",
            RELEASE,
            role=PIPELINE,
        )
    assert not (run.root / "preflight-owner.json").exists()


@needs_pg
def test_owner_preflight_gates_on_roles_and_database_create(cluster, db, run):
    preflight(run, role="owner")
    assert receipt(run, "preflight-owner.json")["cks_prod_web"] == "present"
    sql(cluster, db, f"REVOKE CREATE ON DATABASE {db} FROM {OWNER}")
    sql(cluster, db, "ALTER ROLE cks_prod_web RENAME TO cks_web_renamed")
    sql(cluster, db, f"REVOKE cks_pipeline FROM {PIPELINE}")
    try:
        with pytest.raises(SystemExit, match="preflight failed"):
            preflight(run, role="owner")
    finally:
        sql(cluster, db, f"GRANT cks_pipeline TO {PIPELINE}")
        sql(cluster, db, "ALTER ROLE cks_web_renamed RENAME TO cks_prod_web")
    status = receipt(run, "preflight-owner.json")
    assert status["cks_prod_web"] == "absent"
    assert set(status["problems"]) == {
        "owner lacks database CREATE",
        f"{PIPELINE} is not a member of cks_pipeline",
    }


@needs_pg
def test_unreadable_database_size_fails_the_gate(cluster, db, run):
    hidden = cluster.create_database("hidden")
    try:
        sql(cluster, db, f"REVOKE CONNECT ON DATABASE {hidden} FROM PUBLIC")
        with pytest.raises(SystemExit, match="preflight failed"):
            preflight(run)
        gate = receipt(run, "preflight-pipeline.json")["capacity"]
        assert gate["current_bytes"] is None and not gate["passes"]
    finally:
        cluster.drop_database(hidden)
    preflight(run)
    total = sql(cluster, db, "SELECT sum(pg_database_size(oid)) FROM pg_database")
    gate = receipt(run, "preflight-pipeline.json")["capacity"]
    current = sql(cluster, db, f"SELECT pg_database_size('{db}')")[0][0]
    assert current < gate["current_bytes"] <= total[0][0] + 1024**2


@needs_pg
def test_preflight_and_verify_read_only_inside_transactions(
    cluster, db, run, monkeypatch
):
    preflight(run)
    migrate(cluster, db)
    load(run)
    outside, attempts = [], []

    class Recording(psycopg.Cursor):
        def execute(self, query, params=None, **kwargs):
            status = self.connection.info.transaction_status
            if status == psycopg.pq.TransactionStatus.IDLE:
                outside.append(str(query))
            return super().execute(query, params, **kwargs)

    connect, check = runner.connect, guard.check_history_state

    def recording(url, *, read_only):
        conn = connect(url, read_only=read_only)
        conn.cursor_factory = Recording
        return conn

    def try_write(conn):
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            with conn.transaction():
                conn.execute("CREATE TABLE public.written (id int)")
        attempts.append(1)
        check(conn)

    monkeypatch.setattr(runner, "connect", recording)
    monkeypatch.setattr(guard, "check_history_state", try_write)
    preflight(run)
    preflight(run, role="owner")
    run("--verify")
    assert len(attempts) == 3 and not outside


@needs_pg
def test_load_refuses_a_receipt_for_another_target(cluster, db, run):
    preflight(run)
    migrate(cluster, db)
    status = receipt(run, "preflight-pipeline.json")
    status["target_digest"] = "another"
    (run.root / "preflight-pipeline.json").write_text(json.dumps(status))
    with pytest.raises(SystemExit, match="changed since preflight"):
        load(run)
    assert rows(cluster, db) == (0, 0)


@needs_pg
def test_runner_errors_name_only_the_class(cluster, db, run, monkeypatch):
    def refuse(url, *, read_only):
        raise psycopg.OperationalError(f"could not reach {HOST}")

    monkeypatch.setattr(runner, "connect", refuse)
    with pytest.raises(SystemExit) as error:
        preflight(run)
    assert error.value.code == "OperationalError"


@needs_pg
def test_capacity_gate_needs_a_known_limit(cluster, db, run):
    with pytest.raises(SystemExit, match="preflight failed"):
        preflight(run, ceiling=None)
    gate = receipt(run, "preflight-pipeline.json")["capacity"]
    assert gate["limit_bytes"] is None and not gate["passes"]
    preflight(run)
    migrate(cluster, db)
    with pytest.raises(SystemExit, match="capacity gate"):
        run("--load")
    with pytest.raises(SystemExit, match="capacity gate"):
        run("--load", "--capacity-limit-bytes", "1000")
    assert rows(cluster, db) == (0, 0)
    sql(cluster, db, f"ALTER DATABASE {db} SET neon.max_cluster_size = '16TB'")
    run("--load")
    gate = receipt(run, "loaded.json")["capacity_before"]
    assert gate["limit_source"] == "neon.max_cluster_size"
    assert gate["limit_bytes"] == 16 * 1024**4


@pytest.mark.parametrize(
    ("value", "unit", "expected"),
    [
        (None, None, None),
        ("-1", "MB", None),
        ("0", None, None),
        ("unknown", None, None),
        ("16TB", None, 16 * 1024**4),
        ("512", None, 512 * 1024**2),
        ("512", "MB", 512 * 1024**2),
        ("4", "8kB", 4 * 8192),
    ],
)
def test_capacity_setting_parsing(value, unit, expected):
    assert runner._parse_size(value, unit) == expected


def test_capacity_uses_the_smaller_limit_with_a_margin():
    needed = 3 * runner.EXPECTED_GROWTH_BYTES
    exact = runner.capacity(100, None, 100 + needed, False)
    assert exact["passes"] and exact["limit_source"] == "owner"
    assert not runner.capacity(100, None, 99 + needed, False)["passes"]
    both = runner.capacity(100, 10**12, 200, False)
    assert both["limit_bytes"] == 200 and not both["passes"]
    assert not runner.capacity(100, None, None, True)["passes"]


@needs_pg
@pytest.mark.parametrize("committed", [0, 1, 2, 3, 4, 5])
def test_interrupted_load_resumes_on_a_new_connection(
    cluster, db, run, monkeypatch, committed
):
    preflight(run)
    migrate(cluster, db)
    if committed:
        original = HistoryProjector._load_manifest

        def failing(self, entry, previous):
            if entry.seq > committed:
                raise psycopg.OperationalError("connection lost")
            return original(self, entry, previous)

        monkeypatch.setattr(HistoryProjector, "_load_manifest", failing)
        with pytest.raises(SystemExit, match="^OperationalError$"):
            load(run)
        assert rows(cluster, db) == (3 * committed, committed)
        assert not (run.root / "loaded.json").exists()
        monkeypatch.setattr(HistoryProjector, "_load_manifest", original)
    load(run)
    assert receipt(run, "loaded.json")["loaded"] == list(range(committed + 1, 7))
    assert rows(cluster, db) == (18, 6)
    load(run)
    assert receipt(run, "loaded.json")["loaded"] == []
    run("--verify")


@needs_pg
@pytest.mark.parametrize("starts", [[7, 8, 9, 10, 11, 12], [1, 2, 3, 4, 5]])
def test_load_stops_on_fork_or_neon_ahead(cluster, db, run, tmp_path, starts):
    preflight(run)
    migrate(cluster, db)
    load(run)
    other = private(tmp_path / "other")
    baseline = make_ledger(other, starts)
    (other / "preflight-pipeline.json").write_bytes(
        (run.root / "preflight-pipeline.json").read_bytes()
    )
    with pytest.raises(SystemExit, match="nothing written"):
        load(run, root=other, baseline=baseline)
    assert rows(cluster, db) == (18, 6)


@needs_pg
def test_load_and_verify_stop_on_payload_drift(cluster, db, run):
    preflight(run)
    migrate(cluster, db)
    load(run)
    with cluster.connect(db, user=OWNER) as conn:
        conn.execute("ALTER TABLE history.event DISABLE TRIGGER no_mutation")
        conn.execute("UPDATE history.event SET payload = payload || '{\"x\":1}'")
        conn.execute("ALTER TABLE history.event ENABLE TRIGGER no_mutation")
    with pytest.raises(SystemExit, match="nothing written"):
        load(run)
    with pytest.raises(SystemExit, match="differs from the ledger"):
        run("--verify")
    assert not (run.root / "verified.json").exists()


@needs_pg
def test_load_needs_migration_receipt_and_unchanged_serving(cluster, db, run):
    with pytest.raises(SystemExit, match="receipt missing"):
        load(run)
    preflight(run)
    with pytest.raises(SystemExit, match="not applied cleanly"):
        load(run)
    migrate(cluster, db)
    rewrite_release(cluster, db, "active_week = 2")
    with pytest.raises(SystemExit, match="changed since preflight"):
        load(run)
    assert rows(cluster, db) == (0, 0)


@needs_pg
@pytest.mark.parametrize("damage", ["tampered", "missing", "extra"])
def test_ledger_check(run, damage):
    run("--check-ledger")
    victim = next((run.root / "ledger/ledger/segments").rglob("*/*"))
    if damage == "tampered":
        victim.write_bytes(victim.read_bytes()[:-1] + b" ")
    elif damage == "missing":
        victim.unlink()
    else:
        (run.root / "ledger/stray").write_bytes(b"x")
    with pytest.raises(SystemExit, match="ledger object"):
        run("--check-ledger")


def test_committed_baseline_is_the_approved_head():
    baseline = runner.committed_baseline()
    assert baseline.head[0] == 6 and baseline.head[1].startswith("7e496654")
    assert baseline.events == 91567 and baseline.hash.startswith("ddc04c14")
    assert len(baseline.objects) == 32
