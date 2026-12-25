"""Preview outcome projection tool: synthetic ledger, fake R2, disposable PostgreSQL."""

from __future__ import annotations

import dataclasses
import json
import stat
from pathlib import Path

import pytest

from cks_picks_cfb.db import production_history as guard
from cks_picks_cfb.season.archive import (
    DisposablePgCluster,
    PgBinaryNotFoundError,
    find_postgres_binaries,
)
from cks_picks_cfb.season.history.events import sha256_hex
from cks_picks_cfb.season.history.finalize import PROBE_REL_PATH
from cks_picks_cfb.season.history.outcomes import append as ap
from cks_picks_cfb.season.history.projection import HistoryProjector, ordered_hash
from scripts.ops import history_preview_outcomes as runner
from tests.season_history_fixtures import PREFIX, Remote, batch
from tests.test_season_history_outcome_append import _outcomes

try:
    PG_BIN = find_postgres_binaries()
except PgBinaryNotFoundError:
    PG_BIN = None

needs_pg = pytest.mark.skipif(PG_BIN is None, reason="PostgreSQL binaries not found")

ROOT = Path(__file__).resolve().parents[1]
PIPELINE = runner.ROLE
URL = f"postgresql://{PIPELINE}:x@ep-prev-1.us-east-1.aws.neon.tech/neondb?sslmode=require"
SHA = "f" * 40


# -- pinned constants --------------------------------------------------------


def test_pinned_expectations_equal_the_committed_evidence():
    evidence = ROOT / "docs/plans"
    e = runner.pinned()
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
    assert e.baseline_objects == json.loads((track_l / "objects.json").read_bytes())
    assert set(e.objects) == set(e.baseline_objects) | {
        o.key for o in ap.APPROVED.objects
    }
    assert len(e.objects) == 39
    assert sum(o["size"] for o in e.objects.values()) == 74_802_195
    assert sum(e.added_by_type.values()) == e.events - e.baseline_events == 11_248
    assert (e.ceiling_bytes, e.growth_bytes) == (2_147_483_648, 15_600_000)


# -- synthetic ledger and database -------------------------------------------


def _synthetic() -> tuple[Remote, runner.Expected]:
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
    expected = runner.Expected(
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
        yield running


@dataclasses.dataclass
class Case:
    cluster: DisposablePgCluster
    db: str
    remote: Remote
    expected: runner.Expected
    out: Path

    def run(self, stage, expected=None, *extra):
        argv = ["--stage", stage, "--out-dir", str(self.out)]
        if stage != "check":
            argv += ["--reviewed-commit", SHA]
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("CKS_CREDENTIAL_SCOPE", runner.STAGE_SCOPE[stage])
            return runner.main([*argv, *extra], expected or self.expected)

    def ok(self, *stages):
        for stage in stages:
            assert self.run(stage) == 0, stage

    def read(self, name):
        return json.loads((self.out / name).read_bytes())

    def sql(self, *statements, user="postgres"):
        with self.cluster._connect_raw(self.db, user=user, autocommit=True) as conn:
            return [
                conn.execute(s).fetchall()
                if s.startswith("SELECT")
                else conn.execute(s)
                for s in statements
            ]

    def counts(self):
        return self.sql(
            "SELECT (SELECT count(*) FROM history.event),"
            " (SELECT count(*) FROM history.manifest_head)"
        )[0][0]


@pytest.fixture
def case(cluster, tmp_path, monkeypatch):
    remote, expected = _synthetic()
    db = cluster.create_database("preview")
    # Preview starts at the sequence-6 (here 2) baseline.
    baseline = {k: remote.bucket.objects[PREFIX + k] for k in expected.baseline_objects}
    with cluster.connect(db, user=PIPELINE, autocommit=True) as conn:
        HistoryProjector(conn).load(runner.LedgerReader(ap.DictStore(baseline)))
        digest = runner.serving_digest(conn)
    expected = dataclasses.replace(expected, serving_digest=digest)

    def connect(url, *, read_only):
        conn = cluster.connect(db, user=PIPELINE, autocommit=True)
        if read_only:
            conn.read_only = True
        return conn

    monkeypatch.setattr(runner, "connect", connect)
    monkeypatch.setattr(runner, "open_reader", remote.reader_store)
    monkeypatch.setattr(runner, "require_reviewed_commit", lambda sha: None)
    for name in ("PGHOST", "PGPORT", "PGUSER", "PGDATABASE", "PGPASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATABASE_URL", URL)
    yield Case(cluster, db, remote, expected, tmp_path / "out")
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
    loaded, verified = case.read("loaded.json"), case.read("verified.json")
    assert (loaded["manifests_loaded"], loaded["events_added"]) == ([3, 4], 4)
    assert loaded["head_before"] == list(case.expected.baseline_head)
    assert verified["events"] == 16 and verified["database_growth_bytes"] >= 0
    assert case.read("repeat.json")["events_added"] == 0
    assert stat.S_IMODE(case.out.stat().st_mode) == 0o700
    for name in ("check", "preflight", "loaded", "verified", "repeat"):
        assert stat.S_IMODE((case.out / f"{name}.json").stat().st_mode) == 0o600
    output = capsys.readouterr().out
    assert "target_digest" not in output and "neon.tech" not in output
    assert '"profit_units"' not in output and '"home_points"' not in output
    _refused(case, capsys, "load", "refusing to overwrite")


@needs_pg
def test_stages_require_scope_and_earlier_receipts(case, capsys, monkeypatch):
    monkeypatch.setenv("CKS_CREDENTIAL_SCOPE", "offline")
    assert runner.main(["--stage", "load", "--out-dir", str(case.out)]) == 2
    _refused(case, capsys, "load", "earlier stage receipts missing")


@needs_pg
def test_download_refuses_an_extra_live_object(case, capsys):
    case.remote.bucket.objects[PREFIX + "ledger/manifests/00000009.json"] = b"x"
    _refused(case, capsys, "download", "live ledger keys or sizes differ")
    assert not (case.out / "ledger").exists()


@needs_pg
@pytest.mark.parametrize(
    "change",
    [
        {"baseline_hash": "0" * 64},
        {"baseline_head": (2, "0" * 64)},
        {"head": (4, "0" * 64)},
    ],
)
def test_wrong_pinned_head_or_hash_stops_at_check(case, capsys, change):
    case.ok("download")
    expected = dataclasses.replace(case.expected, **change)
    _refused(case, capsys, "check", "differs", expected)
    assert not (case.out / "check.json").exists()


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
            "history.manifest_head",
            "UPDATE history.manifest_head SET event_count = 99 WHERE seq = 4",
            "manifest headers differ",
        ),
    ],
)
def test_verify_detects_stored_drift(case, capsys, table, change, message):
    _ready(case)
    case.ok("load")
    case.sql(
        f"ALTER TABLE {table} DISABLE TRIGGER no_mutation",
        change,
        f"ALTER TABLE {table} ENABLE TRIGGER no_mutation",
    )
    _refused(case, capsys, "verify", message)
    assert not (case.out / "verified.json").exists()


@needs_pg
def test_partial_load_resumes_from_the_verified_prefix(case, monkeypatch):
    _ready(case)
    real = HistoryProjector._load_manifest

    def fail_at_grades(self, entry, previous):
        if entry.seq == 4:
            raise RuntimeError("connection lost")
        return real(self, entry, previous)

    monkeypatch.setattr(HistoryProjector, "_load_manifest", fail_at_grades)
    assert case.run("load") == 1
    assert case.counts() == (14, 3) and not (case.out / "loaded.json").exists()
    assert stat.S_IMODE((case.out / "error.log").stat().st_mode) == 0o600
    monkeypatch.setattr(HistoryProjector, "_load_manifest", real)
    case.ok("load", "verify")
    assert case.read("loaded.json")["manifests_loaded"] == [4]


@needs_pg
def test_serving_change_before_load_writes_nothing(case, capsys, monkeypatch):
    _ready(case)
    monkeypatch.setattr(runner, "serving_digest", lambda conn: "0" * 64)
    _refused(case, capsys, "load", "serving or activation metadata differs")
    assert case.counts() == (12, 2)


@needs_pg
def test_serving_change_during_load_stops_without_a_receipt(case, capsys, monkeypatch):
    _ready(case)
    digests = iter([case.expected.serving_digest, "0" * 64])
    monkeypatch.setattr(runner, "serving_digest", lambda conn: next(digests))
    _refused(case, capsys, "load", "serving or activation metadata differs")
    assert not (case.out / "loaded.json").exists()


@needs_pg
def test_unknown_or_insufficient_capacity_stops(case, capsys, monkeypatch):
    case.ok("download", "check")
    small = dataclasses.replace(case.expected, ceiling_bytes=1)
    _refused(case, capsys, "preflight", "capacity gate", small)
    monkeypatch.setattr(runner.production, "cluster_bytes", lambda conn: None)
    _refused(case, capsys, "preflight", "capacity gate")
    assert case.counts() == (12, 2)


@needs_pg
@pytest.mark.parametrize(
    ("statement", "message"),
    [
        (f"GRANT UPDATE ON history.event TO {PIPELINE}", "UPDATE privilege"),
        (
            f"GRANT UPDATE (logical_key) ON history.event TO {PIPELINE}",
            "UPDATE privilege",
        ),
        ("GRANT USAGE ON SCHEMA history TO cks_web", "web role"),
        (
            "ALTER TABLE history.event DISABLE TRIGGER no_mutation",
            "trigger missing or disabled",
        ),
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
def test_preflight_gates_stop_the_load(case, capsys, statement, message):
    _ready(case)
    case.sql(statement)
    _refused(case, capsys, "load", message)
    assert case.counts() == (12, 2)


@needs_pg
def test_wrong_serving_digest_stops_preflight(case, capsys):
    case.ok("download", "check")
    other = dataclasses.replace(case.expected, serving_digest="0" * 64)
    _refused(case, capsys, "preflight", "serving or activation metadata", other)
    assert not (case.out / "preflight.json").exists()


@needs_pg
def test_wrong_target_is_refused(case, capsys, monkeypatch):
    case.ok("download", "check")
    for url, message in (
        (URL.replace(PIPELINE, "cks_preview_migrator"), "not the cks_preview_pipeline"),
        (URL + "&host=elsewhere.example", "ambiguous database URL"),
    ):
        monkeypatch.setenv("DATABASE_URL", url)
        _refused(case, capsys, "preflight", message)
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setattr(
        guard, "PRODUCTION_TARGET_DIGEST", runner.preview_target(URL, {})
    )
    _refused(case, capsys, "preflight", "Production target refused")


@needs_pg
def test_target_change_after_preflight_is_refused(case, capsys, monkeypatch):
    _ready(case)
    monkeypatch.setenv("DATABASE_URL", URL.replace("ep-prev-1", "ep-other-2"))
    _refused(case, capsys, "load", "differs from preflight")
    assert case.counts() == (12, 2)
