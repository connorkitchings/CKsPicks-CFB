"""Outcome projection loader, Preview and Production: synthetic ledger, fake R2,
disposable PostgreSQL. Every database test runs once per target."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import stat
from pathlib import Path

import psycopg
import pytest

from cks_picks_cfb.db import production_history as guard
from cks_picks_cfb.db.migrations import (
    MigrationError,
    apply_migrations,
    discover_migrations,
)
from cks_picks_cfb.season.archive import (
    DisposablePgCluster,
    PgBinaryNotFoundError,
    find_postgres_binaries,
)
from cks_picks_cfb.season.history.events import sha256_hex
from cks_picks_cfb.season.history.finalize import PROBE_REL_PATH
from cks_picks_cfb.season.history.outcomes import append as ap
from cks_picks_cfb.season.history.projection import (
    HistoryProjector,
    ProjectionResult,
    ordered_hash,
)
from scripts.ops import (
    history_preview,
    history_preview_outcomes,
    history_production_outcomes,
)
from tests.history_schema_helpers import drop_history
from tests.season_history_fixtures import PREFIX, Remote, batch
from tests.test_season_history_outcome_append import _outcomes
from tests.test_season_history_production import MIGRATIONS, add_release

try:
    PG_BIN = find_postgres_binaries()
except PgBinaryNotFoundError:
    PG_BIN = None

needs_pg = pytest.mark.skipif(PG_BIN is None, reason="PostgreSQL binaries not found")

ROOT = Path(__file__).resolve().parents[1]
# The shared module object the entry points actually import.
loader = history_preview_outcomes.loader
REVIEWED_COMMIT_CHECK = loader.require_reviewed_commit
ENTRY = {
    "preview": history_preview_outcomes,
    "production": history_production_outcomes,
}
PIN = {
    "preview": "PREVIEW_TARGET_DIGEST",
    "production": "PRODUCTION_TARGET_DIGEST",
}
HOST = "ep-prev-1.us-east-1.aws.neon.tech"
SHA = "f" * 40
RELEASE = "rel-active"
OWNER = guard.OWNER_ROLE


def url_for(role, host=HOST, password="hunter2"):
    return f"postgresql://{role}:{password}@{host}/neondb?sslmode=require"


def digest_of(host=HOST):
    return hashlib.sha256(f"{host}/neondb".encode()).hexdigest()


# -- pinned constants --------------------------------------------------------


def test_pinned_expectations_equal_the_committed_evidence():
    evidence = ROOT / "docs/plans"
    e = history_preview_outcomes.pinned()
    rebuild = json.loads(
        (evidence / "2026-12-24/evidence/track-o-g4b/rebuild.json").read_bytes()
    )
    track_l = evidence / "2026-12-23/evidence/track-l-g2"
    loaded = json.loads((track_l / "preview-load.json").read_bytes())
    preflight = json.loads((track_l / "preview-preflight.json").read_bytes())
    assert (list(e.head), e.events, e.hash) == (
        rebuild["head"],
        rebuild["events"],
        rebuild["content_hash"],
    )
    assert (list(e.baseline_head), e.baseline_events, e.baseline_hash) == (
        loaded["head"],
        loaded["events"],
        loaded["hash"],
    )
    assert e.events_by_type == rebuild["events_by_type"]
    assert e.distinctions == {k: rebuild[k] for k in e.distinctions}
    assert len(e.distinctions) == 4
    assert e.serving_digest == preflight["pipeline"]["serving_digest"]
    assert e.serving_digest.startswith("c208b1fe")
    g3 = (evidence / "2026-12-23/evidence/track-l-g3/README.md").read_text()
    assert guard.PRODUCTION_TARGET_DIGEST.startswith("b44fa60c")
    assert guard.PRODUCTION_TARGET_DIGEST in g3
    used = json.loads(
        (evidence / "2026-12-24/evidence/track-o-preview/preflight.json").read_bytes()
    )
    assert guard.PREVIEW_TARGET_DIGEST == used["target_digest"]
    assert e.active_release is None
    assert e.baseline_objects == json.loads((track_l / "objects.json").read_bytes())
    assert set(e.objects) == set(e.baseline_objects) | {
        o.key for o in ap.APPROVED.objects
    }
    assert len(e.objects) == 39
    assert sum(o["size"] for o in e.objects.values()) == 74_802_195
    assert sum(e.added_by_type.values()) == e.events - e.baseline_events == 11_248
    assert (e.ceiling_bytes, e.growth_bytes) == (2_147_483_648, 15_600_000)


def test_production_expectations_differ_only_in_serving_and_release():
    preview = history_preview_outcomes.pinned()
    production = history_production_outcomes.pinned()
    g3 = ROOT / "docs/plans/2026-12-23/evidence/track-l-g3"
    serving = json.loads((g3 / "reconciliation.json").read_bytes())["serving"]
    assert production == dataclasses.replace(
        preview,
        serving_digest=serving["digest_before"],
        active_release=serving["active_release"],
    )
    assert production.serving_digest.startswith("aa03e457")
    assert production.active_release == (
        "production-season-2026-85c47f754f2351405181a679"
    )


# -- synthetic ledger and database -------------------------------------------


def _synthetic() -> tuple[Remote, loader.Expected]:
    """Baseline seq 2, then results (seq 3) and grades (seq 4)."""
    remote = Remote()
    writer = remote.writer()
    writer.commit(batch(2))
    writer.commit(batch(2, start=3))

    def objects():
        return {
            k: {
                "size": len(remote.bucket.objects[PREFIX + k]),
                "sha256": sha256_hex(remote.bucket.objects[PREFIX + k]),
            }
            for k in remote.ledger_keys()
            if k != PROBE_REL_PATH
        }

    def chain():
        entries = list(remote.reader().read())
        rows = [
            (e["event_id"], *e["ledger_position"]) for x in entries for e in x.events
        ]
        head = (entries[-1].seq, entries[-1].manifest_sha256)
        return head, len(rows), ordered_hash(rows)

    baseline_objects, baseline = objects(), chain()
    for events in _outcomes():
        writer.commit(events)
    head = chain()
    expected = loader.Expected(
        baseline_objects=baseline_objects,
        objects=objects(),
        baseline_head=baseline[0],
        baseline_events=baseline[1],
        baseline_hash=baseline[2],
        head=head[0],
        events=head[1],
        hash=head[2],
        added_by_type={"grade_recorded": 2, "result_recorded": 2},
        distinctions={
            "events_by_type_and_family": {
                "grade_recorded/legacy": 2,
                "result_recorded/release": 2,
            },
            "grades_by_grading_version": {"v1": 2},
            "grades_by_publication_status": {"NOT_VERIFIED": 2},
            "results_by_completion_basis": {"source_stated": 2},
        },
        events_by_type={
            "forecast_recorded": 4,
            "grade_recorded": 2,
            "result_recorded": 2,
            "schedule_game": 4,
            "source_attestation": 4,
        },
        serving_digest="",
        growth_bytes=15_600_000,
        ceiling_bytes=2_147_483_648,
    )
    return remote, expected


@pytest.fixture(scope="module")
def cluster():
    if PG_BIN is None:
        pytest.skip("PostgreSQL binaries not found")
    with DisposablePgCluster(pg_bin_dir=PG_BIN) as running:
        name = running.create_database("roles")
        with running.connect(name, user="postgres", autocommit=True) as admin:
            admin.execute(f"CREATE ROLE {OWNER} LOGIN")
            admin.execute("CREATE ROLE cks_prod_web LOGIN IN ROLE cks_web")
            admin.execute(f"CREATE ROLE {guard.PREVIEW_OWNER_ROLE} LOGIN")
        running.drop_database(name)
        yield running


def _as_preview(cluster, db):
    """``history`` recreated by the Preview path, owned by cks_preview_migrator."""
    migrator = guard.PREVIEW_OWNER_ROLE
    with cluster.connect(db, user="postgres", autocommit=True) as admin:
        drop_history(admin)
        admin.execute(f"ALTER TABLE public.schema_migrations OWNER TO {migrator}")
        admin.execute(f"CREATE SCHEMA history AUTHORIZATION {migrator}")
    with cluster.connect(db, user=migrator) as conn:
        dsn = conn.info.dsn
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(guard, "check_preview_url", lambda url, env: "digest")
        apply_migrations(dsn, MIGRATIONS, preview_history_only=True)


def _as_production(cluster, db):
    """``history`` recreated by the Production migration path, owned by neondb_owner."""
    with cluster.connect(db, user="postgres", autocommit=True) as admin:
        drop_history(admin)
        admin.execute(f"ALTER TABLE public.schema_migrations OWNER TO {OWNER}")
        admin.execute(f"GRANT CREATE ON DATABASE {db} TO {OWNER}")
        admin.execute(f"GRANT SELECT ON public.season_releases TO {OWNER}")
    add_release(cluster, db, RELEASE)
    with cluster.connect(db, user=OWNER) as conn:
        dsn = conn.info.dsn
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(guard, "check_production_url", lambda url, env: "digest")
        apply_migrations(
            dsn,
            MIGRATIONS,
            production_history_only=True,
            expected_active_release=RELEASE,
        )


@dataclasses.dataclass
class Case:
    target: str
    cluster: DisposablePgCluster
    db: str
    remote: Remote
    expected: loader.Expected
    out: Path
    connections: list[bool] = dataclasses.field(default_factory=list)

    @property
    def role(self):
        return ENTRY[self.target].TARGET.role

    @property
    def prefix(self):
        return ENTRY[self.target].TARGET.prefix

    @property
    def url(self):
        return url_for(self.role)

    def argv(self, stage):
        argv = ["--stage", stage, "--out-dir", str(self.out)]
        return argv if stage == "check" else [*argv, "--reviewed-commit", SHA]

    def run(self, stage, expected=None, argv=None):
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("CKS_CREDENTIAL_SCOPE", loader.STAGE_SCOPE[stage])
            return ENTRY[self.target].main(
                argv or self.argv(stage), expected or self.expected
            )

    def ok(self, *stages):
        for stage in stages:
            assert self.run(stage) == 0, stage

    def path(self, name):
        return self.out / f"{self.prefix}{name}"

    def read(self, name):
        return json.loads(self.path(name).read_bytes())

    def sql(self, *statements, user="postgres"):
        with self.cluster._connect_raw(self.db, user=user, autocommit=True) as conn:
            return [
                conn.execute(s).fetchall()
                if s.startswith("SELECT")
                else conn.execute(s)
                for s in statements
            ]

    def tamper(self, table, statement):
        self.sql(
            f"ALTER TABLE {table} DISABLE TRIGGER no_mutation",
            statement,
            f"ALTER TABLE {table} ENABLE TRIGGER no_mutation",
        )

    def drop_newest_manifest(self):
        for table, column in (
            ("history.event", "manifest_seq"),
            ("history.manifest_head", "seq"),
        ):
            self.tamper(
                table,
                f"DELETE FROM {table} WHERE {column} ="
                " (SELECT max(seq) FROM history.manifest_head)",
            )

    def counts(self):
        return self.sql(
            "SELECT (SELECT count(*) FROM history.event),"
            " (SELECT count(*) FROM history.manifest_head)"
        )[0][0]


@pytest.fixture(params=["preview", "production"])
def case(request, cluster, tmp_path, monkeypatch):
    target = request.param
    remote, expected = _synthetic()
    db = cluster.create_database(target)
    if target == "production":
        _as_production(cluster, db)
        expected = dataclasses.replace(expected, active_release=RELEASE)
    else:
        _as_preview(cluster, db)
    role = ENTRY[target].TARGET.role
    # The database starts at the sequence-6 (here 2) baseline.
    baseline = {k: remote.bucket.objects[PREFIX + k] for k in expected.baseline_objects}
    with cluster.connect(db, user=role, autocommit=True) as conn:
        HistoryProjector(conn).load(loader.LedgerReader(ap.DictStore(baseline)))
        digest = loader.serving_digest(conn)
    expected = dataclasses.replace(expected, serving_digest=digest)
    case = Case(target, cluster, db, remote, expected, tmp_path / "out")

    def connect(url, *, read_only):
        case.connections.append(read_only)
        conn = cluster.connect(db, user=role, autocommit=True)
        if read_only:
            conn.read_only = True
        return conn

    monkeypatch.setattr(loader, "connect", connect)
    monkeypatch.setattr(loader, "open_reader", remote.reader_store)
    monkeypatch.setattr(loader, "require_reviewed_commit", lambda sha: None)
    for name in [n for n in os.environ if n.startswith("PG")]:
        monkeypatch.delenv(name)
    monkeypatch.setattr(guard, PIN[target], digest_of())
    monkeypatch.setenv("DATABASE_URL", case.url)
    yield case
    cluster.drop_database(db)


def _ready(case):
    case.ok("download", "check", "preflight")


def _refused(case, capsys, stage, message, expected=None):
    capsys.readouterr()
    assert case.run(stage, expected) == 2
    assert message in capsys.readouterr().err


# -- stages ------------------------------------------------------------------


@needs_pg
def test_every_stage_in_order(case, capsys):
    before = case.counts()
    puts = list(case.remote.put_keys)
    case.ok("download", "check", "preflight")
    assert case.counts() == before == (12, 2)
    case.ok("load", "verify", "repeat")
    assert case.counts() == (16, 4)
    assert case.remote.put_keys == puts
    # preflight and verify are read only; load and repeat are not.
    assert case.connections == [True, False, True, False]
    loaded, verified = case.read("loaded.json"), case.read("verified.json")
    assert (loaded["manifests_loaded"], loaded["events_added"]) == ([3, 4], 4)
    assert loaded["head_before"] == list(case.expected.baseline_head)
    assert case.read("load-intent.json")["events"] == 12
    assert verified["events"] == 16 and verified["database_growth_bytes"] >= 0
    assert case.read("repeat.json")["events_added"] == 0
    assert stat.S_IMODE(case.out.stat().st_mode) == 0o700
    receipts = {p.name for p in case.out.iterdir() if p.is_file()}
    assert receipts == {
        case.prefix + name
        for name in (
            "check.json",
            "preflight.json",
            "load-intent.json",
            "load-attempt-1.json",
            "loaded.json",
            "verified.json",
            "repeat.json",
        )
    }
    assert all(stat.S_IMODE((case.out / n).stat().st_mode) == 0o600 for n in receipts)
    output = capsys.readouterr().out
    assert "target_digest" not in output and "neon.tech" not in output
    assert '"profit_units"' not in output and '"home_points"' not in output
    for stage in ("preflight", "load", "verify", "repeat"):
        _refused(case, capsys, stage, "refusing to overwrite")


@needs_pg
def test_stages_require_scope_and_earlier_receipts(case, capsys, monkeypatch):
    for stage, scope in loader.STAGE_SCOPE.items():
        monkeypatch.setenv("CKS_CREDENTIAL_SCOPE", "lake-read")
        assert ENTRY[case.target].main(case.argv(stage), case.expected) == 2
        assert f"stage {stage} requires scope {scope}" in capsys.readouterr().err
    assert not case.out.exists()
    _refused(case, capsys, "load", "earlier stage receipts missing")


@needs_pg
def test_reviewed_commit_is_required_and_must_be_head(case, capsys, monkeypatch):
    argv = ["--stage", "download", "--out-dir", str(case.out)]
    assert case.run("download", argv=argv) == 2
    assert "--reviewed-commit is required" in capsys.readouterr().err
    monkeypatch.setattr(loader, "require_reviewed_commit", REVIEWED_COMMIT_CHECK)
    _refused(case, capsys, "download", "HEAD differs from --reviewed-commit")
    assert not (case.out / "ledger").exists()


@needs_pg
def test_download_refuses_an_extra_live_object(case, capsys):
    case.remote.bucket.objects[PREFIX + "ledger/manifests/00000009.json"] = b"x"
    _refused(case, capsys, "download", "live ledger keys or sizes differ")
    assert not (case.out / "ledger").exists()


@needs_pg
@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"baseline_hash": "0" * 64}, "baseline head, event count or hash"),
        ({"baseline_head": (2, "0" * 64)}, "baseline head, event count or hash"),
        ({"head": (4, "0" * 64)}, "differs"),
        ({"events_by_type": {}}, "event counts by type differ"),
        ({"added_by_type": {}}, "event counts by type differ"),
        ({"distinctions": {}}, "provenance counts differ"),
    ],
)
def test_wrong_pinned_value_stops_at_check(case, capsys, change, message):
    case.ok("download")
    expected = dataclasses.replace(case.expected, **change)
    _refused(case, capsys, "check", message, expected)
    assert not case.path("check.json").exists()


@needs_pg
def test_extra_local_file_stops(case, capsys):
    case.ok("download")
    (case.out / "ledger/ledger/extra").write_bytes(b"x")
    _refused(case, capsys, "check", "ledger object set differs")
    assert not case.path("check.json").exists()


@needs_pg
def test_symlinked_object_stops_even_with_identical_bytes(case, capsys):
    case.ok("download")
    path = next((case.out / "ledger/ledger/segments/sha256").iterdir())
    copy = case.out / "copy"
    path.rename(copy)
    path.symlink_to(copy)
    _refused(case, capsys, "check", "ledger contains a link")
    assert not case.path("check.json").exists()


@needs_pg
def test_tampered_download_stops(case, capsys):
    case.ok("download")
    path = next((case.out / "ledger/ledger/segments/sha256").iterdir())
    path.write_bytes(path.read_bytes()[:-1] + b"?")
    _refused(case, capsys, "check", "ledger object differs")


@needs_pg
@pytest.mark.parametrize(
    ("table", "change", "message"),
    [
        (
            "history.event",
            'UPDATE history.event SET payload = payload || \'{"x": "1"}\''
            " WHERE manifest_seq = 3 AND event_index = 0",
            "stored events differ",
        ),
        (
            "history.event",
            "UPDATE history.event SET logical_key = 'x'"
            " WHERE manifest_seq = 1 AND event_index = 0",
            "stored events differ",
        ),
        (
            "history.event",
            "UPDATE history.event SET event_version = event_version + 1"
            " WHERE manifest_seq = 3 AND event_index = 0",
            "stored events differ",
        ),
        (
            "history.manifest_head",
            "UPDATE history.manifest_head SET event_count = 99 WHERE seq = 4",
            "manifest headers differ",
        ),
        (
            "history.manifest_head",
            "UPDATE history.manifest_head SET prev_sha256 = repeat('0', 64)"
            " WHERE seq = 4",
            "manifest headers differ",
        ),
    ],
)
def test_verify_detects_stored_drift(case, capsys, table, change, message):
    _ready(case)
    case.ok("load")
    case.tamper(table, change)
    _refused(case, capsys, "verify", message)
    assert not case.path("verified.json").exists()


@needs_pg
def test_verify_and_repeat_require_the_target_state(case, capsys):
    _ready(case)
    case.ok("load", "verify")
    case.drop_newest_manifest()
    message = "head, event count or hash differs from the target"
    _refused(case, capsys, "repeat", message)
    case.path("verified.json").unlink()
    _refused(case, capsys, "verify", message)
    assert case.counts() == (14, 3)


@needs_pg
def test_verify_checks_provenance_counts(case, capsys):
    _ready(case)
    case.ok("load")
    expected = dataclasses.replace(case.expected, distinctions={})
    _refused(case, capsys, "verify", "provenance counts differ", expected)


@needs_pg
def test_repeat_load_that_adds_anything_is_refused(case, capsys, monkeypatch):
    _ready(case)
    case.ok("load", "verify")
    monkeypatch.setattr(
        HistoryProjector,
        "load",
        lambda self, reader: ProjectionResult((4,), (), None),
    )
    _refused(case, capsys, "repeat", "repeat load added manifests")
    assert not case.path("repeat.json").exists()


@needs_pg
def test_interrupted_load_resumes_against_the_original_intent(case, monkeypatch):
    _ready(case)
    real = HistoryProjector._load_manifest

    def fail_at_grades(self, entry, previous):
        if entry.seq == 4:
            raise RuntimeError("connection lost")
        return real(self, entry, previous)

    monkeypatch.setattr(HistoryProjector, "_load_manifest", fail_at_grades)
    assert case.run("load") == 1
    assert case.counts() == (14, 3) and not case.path("loaded.json").exists()
    intent = case.path("load-intent.json").read_bytes()
    assert stat.S_IMODE((case.out / "error.log").stat().st_mode) == 0o600
    monkeypatch.setattr(HistoryProjector, "_load_manifest", real)
    case.ok("load", "verify")
    loaded = case.read("loaded.json")
    assert loaded["manifests_loaded"] == [3, 4]
    assert loaded["manifests_loaded_this_attempt"] == [4]
    assert (loaded["attempt"], loaded["events_added"]) == (2, 4)
    assert case.path("load-intent.json").read_bytes() == intent
    assert case.read("load-attempt-2.json")["events"] == 14


@needs_pg
def test_interruption_between_commit_and_receipt_still_reports_additions(
    case, monkeypatch
):
    _ready(case)
    real = loader._write_receipt

    def fail_on_receipt(path, doc):
        if path.name.endswith("loaded.json"):
            raise OSError("disk full")
        return real(path, doc)

    monkeypatch.setattr(loader, "_write_receipt", fail_on_receipt)
    assert case.run("load") == 1
    assert case.counts() == (16, 4) and not case.path("loaded.json").exists()
    monkeypatch.setattr(loader, "_write_receipt", real)
    case.ok("load", "verify")
    loaded = case.read("loaded.json")
    assert (loaded["events_added"], loaded["manifests_loaded"]) == (4, [3, 4])
    assert loaded["manifests_loaded_this_attempt"] == []
    intent = case.read("load-intent.json")
    assert loaded["database_bytes_before"] == intent["database_bytes"]
    assert (
        case.read("verified.json")["database_bytes_before"]
        == (intent["database_bytes"])
    )


@needs_pg
def test_stored_head_behind_the_load_intent_is_refused(case, capsys, monkeypatch):
    _ready(case)
    digests = iter([case.expected.serving_digest, "0" * 64])
    monkeypatch.setattr(loader, "serving_digest", lambda conn: next(digests))
    _refused(case, capsys, "load", "serving or activation metadata differs")
    assert not case.path("loaded.json").exists()
    intent = case.read("load-intent.json") | {"events": 99}
    case.path("load-intent.json").write_text(json.dumps(intent))
    monkeypatch.setattr(
        loader, "serving_digest", lambda conn: case.expected.serving_digest
    )
    _refused(case, capsys, "load", "differs from the load intent")


@needs_pg
def test_serving_change_before_load_writes_nothing(case, capsys, monkeypatch):
    _ready(case)
    monkeypatch.setattr(loader, "serving_digest", lambda conn: "0" * 64)
    _refused(case, capsys, "load", "serving or activation metadata differs")
    assert case.counts() == (12, 2)
    assert not case.path("load-intent.json").exists()


@needs_pg
def test_capacity_needs_three_times_the_growth_and_known_values(
    case, capsys, monkeypatch
):
    case.ok("download", "check")
    monkeypatch.setattr(loader.production, "cluster_bytes", lambda conn: 1000)

    def with_room(**change):
        return dataclasses.replace(case.expected, growth_bytes=100, **change)

    message = "capacity gate"
    _refused(case, capsys, "preflight", message, with_room(ceiling_bytes=1299))
    _refused(case, capsys, "preflight", message, with_room(ceiling_bytes=None))
    monkeypatch.setattr(loader.production, "cluster_bytes", lambda conn: None)
    _refused(case, capsys, "preflight", message)
    monkeypatch.setattr(loader.production, "cluster_bytes", lambda conn: 1000)
    assert case.run("preflight", with_room(ceiling_bytes=1300)) == 0
    assert case.counts() == (12, 2)


@needs_pg
@pytest.mark.parametrize(
    ("statement", "message"),
    [
        ("GRANT UPDATE ON history.event TO {role}", "UPDATE privilege"),
        (
            "GRANT UPDATE (logical_key) ON history.event TO {role}",
            "UPDATE privilege",
        ),
        ("GRANT USAGE ON SCHEMA history TO cks_web", "web"),
        ("GRANT CREATE ON DATABASE {db} TO {role}", "database CREATE"),
        ("CREATE INDEX extra ON history.event (logical_key)", "history schema differs"),
        ("ALTER TABLE history.event DISABLE TRIGGER no_mutation", "trigger"),
        (
            "DELETE FROM public.schema_migrations WHERE version = '0031'",
            "unexpected migration state",
        ),
        (
            "INSERT INTO public.schema_migrations (version, name, checksum)"
            " VALUES ('0032', 'x', repeat('a', 64))",
            "unexpected migration state",
        ),
    ],
)
def test_database_gates_stop_the_load(case, capsys, statement, message):
    _ready(case)
    case.sql(statement.format(role=case.role, db=case.db))
    # Production's fingerprint covers trigger state and names the section.
    if case.target == "production" and message == "trigger":
        message = "history schema differs in: triggers"
    _refused(case, capsys, "load", message)
    assert case.counts() == (12, 2)


@needs_pg
def test_fake_0032_row_is_refused_by_the_state_check(case, capsys, monkeypatch):
    case.ok("download", "check")
    case.sql(
        "INSERT INTO public.schema_migrations (version, name, checksum)"
        " VALUES ('0032', 'x', repeat('a', 64))"
    )
    # Even if the repository comparison accepted it.
    monkeypatch.setattr(loader.production, "migration_problems", lambda status: [])
    _refused(case, capsys, "preflight", "unreviewed checksum")


@needs_pg
def test_gates_pass_on_an_applied_0032(case):
    owner = guard.PREVIEW_OWNER_ROLE if case.target == "preview" else OWNER
    with case.cluster.connect(case.db, user=owner, autocommit=True) as conn:
        assert guard.apply_restricted(
            conn,
            discover_migrations(MIGRATIONS),
            "0032",
            owner=owner,
            pipeline=case.role,
            ledger=None,
        ) == ["0032"]
    _ready(case)
    assert case.read("preflight.json")["history_version"] == "0032"
    case.ok("load", "verify")
    assert case.counts() == (16, 4)


@needs_pg
def test_stored_head_below_the_baseline_is_refused(case, capsys):
    case.ok("download", "check")
    case.drop_newest_manifest()
    _refused(case, capsys, "preflight", "outside the baseline-to-target range")


@needs_pg
def test_another_login_is_refused(case, capsys, monkeypatch):
    case.ok("download", "check")

    def connect(url, *, read_only):
        return case.cluster.connect(case.db, user="postgres", autocommit=True)

    monkeypatch.setattr(loader, "connect", connect)
    _refused(case, capsys, "preflight", "unexpected role")


@needs_pg
def test_wrong_serving_digest_stops_preflight(case, capsys):
    case.ok("download", "check")
    other = dataclasses.replace(case.expected, serving_digest="0" * 64)
    _refused(case, capsys, "preflight", "serving or activation metadata", other)
    assert not case.path("preflight.json").exists()


@needs_pg
@pytest.mark.parametrize("case", ["production"], indirect=True)
def test_production_requires_the_pinned_active_release(case, capsys):
    case.ok("download", "check")
    other = dataclasses.replace(case.expected, active_release="rel-other")
    _refused(case, capsys, "preflight", "active Production release differs", other)


@needs_pg
def test_wrong_url_is_refused_before_connecting(case, capsys, monkeypatch):
    case.ok("download", "check")
    migrator = url_for("cks_preview_migrator")
    other_host = url_for(case.role, host="ep-other-2.us-east-1.aws.neon.tech")
    for url, message in (
        (migrator, f"not the {case.role} login"),
        (other_host, "not the pinned"),
        (case.url + "&host=elsewhere.example", "URL parameters may only set"),
        (case.url.replace("require", "disable"), "URL must require SSL"),
        (case.url.replace("/neondb", ":6543/neondb"), "unexpected database port"),
        (case.url.replace("@", "@elsewhere.example,"), "refused:"),
        (case.url.replace("hunter2", "hunter2@[bad"), "refused:"),
    ):
        monkeypatch.setenv("DATABASE_URL", url)
        capsys.readouterr()
        assert case.run("preflight") == 2
        error = capsys.readouterr().err
        assert message in error
        assert "hunter2" not in error and "neon.tech" not in error
    monkeypatch.setenv("DATABASE_URL", case.url)
    monkeypatch.setenv("PGHOST", "elsewhere")
    _refused(case, capsys, "preflight", "PG* environment variables")
    assert case.connections == []


@needs_pg
def test_target_change_after_preflight_is_refused(case, capsys, monkeypatch):
    _ready(case)
    host = "ep-other-2.us-east-1.aws.neon.tech"
    monkeypatch.setattr(guard, PIN[case.target], digest_of(host))
    monkeypatch.setenv("DATABASE_URL", url_for(case.role, host=host))
    _refused(case, capsys, "load", "differs from preflight")
    assert case.counts() == (12, 2)


@needs_pg
def test_error_log_has_types_and_locations_but_no_messages(case, capsys, monkeypatch):
    case.ok("download", "check")

    def connect(url, *, read_only):
        try:
            raise KeyError(f"cause {url}")
        except KeyError as exc:
            raise psycopg.OperationalError(f"could not connect to {url}") from exc

    monkeypatch.setattr(loader, "connect", connect)
    capsys.readouterr()
    assert case.run("preflight") == 1
    log = (case.out / "error.log").read_text()
    for text in (log, capsys.readouterr().err):
        assert "OperationalError" in text
        assert "hunter2" not in text and "neon.tech" not in text
    assert "KeyError" in log and " connect\n" in log
    assert "cause" not in log and "could not connect" not in log


@needs_pg
def test_load_that_does_not_reach_the_target_leaves_no_receipt(
    case, capsys, monkeypatch
):
    _ready(case)
    monkeypatch.setattr(
        HistoryProjector, "load", lambda self, reader: ProjectionResult((), (), None)
    )
    _refused(case, capsys, "load", "differs from the target")
    assert not case.path("loaded.json").exists()

    # The intent from that attempt is bound to its database target.
    intent = case.read("load-intent.json") | {"target_digest": "0" * 64}
    case.path("load-intent.json").write_text(json.dumps(intent))
    _refused(case, capsys, "load", "differs from the load intent")


@needs_pg
def test_missing_history_schema_is_refused(case, capsys):
    case.ok("download", "check")
    case.sql("DROP SCHEMA history CASCADE")
    _refused(case, capsys, "preflight", "history schema is missing")


@needs_pg
def test_insert_uses_the_verified_bytes_without_rereading_disk(case, monkeypatch):
    _ready(case)
    real = loader.load_dir

    def read_then_remove(root):
        objects = real(root)
        for key in objects:
            (root / key).unlink()
        return objects

    monkeypatch.setattr(loader, "load_dir", read_then_remove)
    case.ok("load")
    assert case.counts() == (16, 4)


def test_receipts_are_create_only_and_private(tmp_path):
    path = tmp_path / "loaded.json"
    loader._write_receipt(path, {"a": 1})
    with pytest.raises(FileExistsError):
        loader._write_receipt(path, {"a": 2})
    assert json.loads(path.read_bytes()) == {"a": 1}
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert list(tmp_path.iterdir()) == [path]


def test_interrupted_receipt_write_leaves_no_file(tmp_path, monkeypatch):
    def crash(fd):
        raise OSError("crash before the data is durable")

    monkeypatch.setattr(loader.os, "fsync", crash)
    with pytest.raises(OSError):
        loader._write_receipt(tmp_path / "load-intent.json", {"events": 1})
    assert list(tmp_path.iterdir()) == []


# -- history_preview.py ------------------------------------------------------


@pytest.mark.parametrize("extra", [[], ["--migrator"], ["--load"]])
def test_preview_tool_refuses_any_other_target_before_connecting(
    extra, tmp_path, monkeypatch
):
    monkeypatch.setenv("CKS_CREDENTIAL_SCOPE", "history-read")
    for name in [n for n in os.environ if n.startswith("PG")]:
        monkeypatch.delenv(name)
    monkeypatch.setattr(psycopg, "connect", lambda *a, **k: pytest.fail("connected"))
    monkeypatch.setenv("DATABASE_URL", url_for("cks_preview_pipeline"))
    with pytest.raises(SystemExit, match="not the pinned Preview target"):
        history_preview.main(["--root", str(tmp_path), *extra])


def test_preview_pin_accepts_only_its_own_target(monkeypatch):
    monkeypatch.setattr(guard, "PREVIEW_TARGET_DIGEST", digest_of())
    url = url_for("cks_preview_pipeline")
    pooler = url.replace("ep-prev-1", "ep-prev-1-pooler")
    assert guard.check_preview_url(pooler, {}) == history_preview.target(url)
    with pytest.raises(MigrationError, match="not the pinned Preview target"):
        guard.check_preview_url(url.replace("/neondb", "/other"), {})
