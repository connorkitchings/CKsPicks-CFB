"""``scripts/ops/history_outcomes_dry_run.py`` and the draft 0032 views (synthetic only)."""

import contextlib
import importlib.util
import json
import os
import stat
import subprocess
from pathlib import Path

import pytest

from cks_picks_cfb.ops import credential_scope
from cks_picks_cfb.season.archive.pg_disposable import (
    DisposablePgCluster,
    PgBinaryNotFoundError,
    find_postgres_binaries,
)
from cks_picks_cfb.season.history.events import (
    build_correction,
    build_forecast_recorded,
    build_grade_recorded,
    build_result_recorded,
    build_schedule_game,
    sha256_hex,
)
from cks_picks_cfb.season.history.finalize import COMMITTED, build_final_bytes
from cks_picks_cfb.season.history.manifest import (
    build_manifest_bytes,
    final_rel_path,
    manifest_rel_path,
)
from cks_picks_cfb.season.history.outcomes.population import (
    Game,
    Population,
    load_population,
)
from cks_picks_cfb.season.history.projection import HistoryProjector
from cks_picks_cfb.season.history.segments import segment_rel_path, split_segments

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/ops/history_outcomes_dry_run.py"
POPULATION = Population(
    games=tuple(Game(2026, i, 1, "regular", "fbs_fbs", True) for i in (1, 2)),
    held=frozenset({(2026, 90)}),
    cfp_excluded=frozenset({(2026, 99)}),
    held_weeks={(2026, 90): 7},
)


@pytest.fixture
def script(monkeypatch):
    for name in ("CKS_CREDENTIAL_SCOPE", "DATABASE_URL", "PREVIEW_DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)
    for name in list(os.environ):
        if name.startswith("CFB_R2_"):
            monkeypatch.delenv(name)
    spec = importlib.util.spec_from_file_location("history_outcomes_dry_run", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def cluster():
    try:
        binaries = find_postgres_binaries()
    except PgBinaryNotFoundError:
        pytest.skip("PostgreSQL server binaries not found")
    with DisposablePgCluster(pg_bin_dir=binaries) as running:
        yield running


def _schedule():
    games = [("1", "fbs_fbs"), ("2", "fbs_fbs"), ("90", "fbs_fbs"), ("99", "cfp_2026")]
    return [
        build_schedule_game(
            season="2026",
            game_id=game,
            fields={
                "population": population,
                "season_type": "regular",
                "week": "7" if game == "90" else "1",
            },
        )
        for game, population in games
    ]


def _write_ledger(root, events):
    segments = split_segments(events)
    manifest = build_manifest_bytes(1, None, segments)
    head = sha256_hex(manifest)
    objects = {segment_rel_path(s.digest): s.data for s in segments} | {
        manifest_rel_path(1): manifest,
        final_rel_path(1): build_final_bytes(1, COMMITTED, manifest_sha256=head),
    }
    for key, data in objects.items():
        (root / key).parent.mkdir(parents=True, exist_ok=True)
        (root / key).write_bytes(data)
    return head


@pytest.mark.parametrize(
    ("stage", "name"),
    [
        ("neon", "CFB_R2_BUCKET"),
        ("lake", "DATABASE_URL"),
        ("lake", "CFB_R2_ARCHIVE_READ_SECRET_KEY"),
        ("assemble", "DATABASE_URL"),
        ("project", "CFB_R2_BUCKET"),
        ("compare", "PREVIEW_DATABASE_URL"),
    ],
)
def test_foreign_credentials_are_refused_by_name(
    script, monkeypatch, capsys, tmp_path, stage, name
):
    monkeypatch.setenv("CKS_CREDENTIAL_SCOPE", script.STAGE_SCOPE[stage])
    monkeypatch.setenv(name, "hush-value")
    assert script.main(["--stage", stage, "--out-dir", str(tmp_path / "o")]) == 2
    captured = capsys.readouterr()
    assert name in captured.err and "hush-value" not in captured.err + captured.out
    assert not (tmp_path / "o").exists()


def test_out_dir_must_be_private_and_outside_the_repository(script, capsys, tmp_path):
    inside = SCRIPT.parents[2] / "dry-run-out"
    assert script.main(["--stage", "compare", "--out-dir", str(inside)]) == 2
    assert not inside.exists()
    (tmp_path / "open").mkdir(mode=0o755)
    out = str(tmp_path / "open")
    assert script.main(["--stage", "compare", "--out-dir", out]) == 2
    assert "0700" in capsys.readouterr().err


def test_reviewed_commit_mismatch_is_refused(script, monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "postgresql://never-used")
    monkeypatch.setenv("CKS_CREDENTIAL_SCOPE", "history-read")
    args = ["--stage", "neon", "--out-dir", str(tmp_path / "o")]
    args += ["--population-check", "unread"]
    assert script.main([*args, "--reviewed-commit", "0" * 40]) == 2
    assert "reviewed-commit" in capsys.readouterr().err
    assert list((tmp_path / "o").iterdir()) == []
    head = subprocess.check_output(
        ["git", "-C", str(SCRIPT.parent), "rev-parse", "HEAD"], text=True
    ).strip()
    monkeypatch.setattr(script, "_git", lambda *a: head if "HEAD" in a else " M x")
    with pytest.raises(script.RefusedError, match="not clean"):
        script.require_reviewed_commit(head)


@pytest.mark.parametrize(
    ("stage", "scope"),
    [("neon", None), ("lake", None), ("neon", "offline"), ("assemble", "lake-read")],
)
def test_scope_mismatch_or_unscoped_read_stage_is_refused(
    script, monkeypatch, capsys, tmp_path, stage, scope
):
    if scope:
        monkeypatch.setenv("CKS_CREDENTIAL_SCOPE", scope)
    assert script.main(["--stage", stage, "--out-dir", str(tmp_path / "o")]) == 2
    assert "requires scope" in capsys.readouterr().err
    assert not (tmp_path / "o").exists()


def test_exception_prints_type_and_location_only(script, monkeypatch, capsys, tmp_path):
    def boom(args, out):
        raise ValueError("score 7301")

    monkeypatch.setitem(script._STAGES, "compare", boom)
    out = tmp_path / "o"
    argv = [
        "--stage",
        "compare",
        "--out-dir",
        str(out),
        "--first",
        "a",
        "--second",
        "b",
    ]
    assert script.main(argv) == 1
    captured = capsys.readouterr()
    assert captured.err.startswith("ValueError at ") and captured.out == ""
    assert "7301" not in captured.err
    assert "score 7301" in (out / "error.log").read_text()
    assert stat.S_IMODE((out / "error.log").stat().st_mode) == 0o600


def test_compare_reports_differences(script, capsys, tmp_path):
    state = {"database_size_bytes": 1, "tables": {"public.t": {"n_tup_ins": 0}}}
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
        for file in script.COMPARED:
            (tmp_path / name / file).write_text("same")
        (tmp_path / name / "neon-state.json").write_text(
            json.dumps({"before": state, "after": state})
        )

    def run(out):
        argv = ["--stage", "compare", "--out-dir", str(tmp_path / out)]
        argv += ["--first", str(tmp_path / "a"), "--second", str(tmp_path / "b")]
        code = script.main(argv)
        return code, json.loads(capsys.readouterr().out)

    assert run("same")[0] == 0
    (tmp_path / "b" / "plan.json").write_text("other")
    wrote = {"database_size_bytes": 2, "tables": {"public.t": {"n_tup_ins": 1}}}
    (tmp_path / "b" / "neon-state.json").write_text(
        json.dumps({"before": state, "after": wrote})
    )
    code, summary = run("changed")
    assert code == 1
    assert summary["differences"] == [
        "plan.json",
        "database_size_bytes",
        "write_counters:public.t",
    ]


def test_assemble_then_project_end_to_end(
    script, monkeypatch, capsys, tmp_path, cluster
):
    forecast = build_forecast_recorded(
        season="2026",
        game_id="1",
        target="spread",
        model_id="m",
        model_version=None,
        run_ref="run1",
        values={"mean": "1.5"},
    )
    head = _write_ledger(tmp_path / "ledger", [*_schedule(), forecast])
    monkeypatch.setattr(script, "load_population", lambda: POPULATION)
    monkeypatch.setattr(script, "EXPECTED_HEAD", head)
    monkeypatch.setattr(script, "EXPECTED_SEQ", 1)
    releases = [
        {
            "release_id": f"r{n}",
            "environment": "production",
            "season": "2026",
            "active_week": str(n),
            "status": "active",
            "created_at": f"2026-09-0{n}T00:00:00.000000Z",
            "activated_at": f"2026-09-0{n}T01:00:00.000000Z",
        }
        for n in (1, 2)
    ]
    results = [
        {
            "release_id": release,
            "game_id": "1",
            "home_points": home,
            "away_points": "7302",
            "completion_state": "completed",
            "source_dataset_version_id": "v",
            "scored_at": "t",
            "season": "2026",
            "week": "1",
        }
        for release, home in (("r1", "7301"), ("r2", "7303"))
    ]
    neon = {
        "season_releases": releases,
        "season_release_game_results": results,
        "season_release_prediction_grades": [],
        "game_results": [],
        "prediction_grades": [],
    }
    lake = {"status": "NOT_VERIFIED", "reason": "x", "rows": [], "skipped_versions": []}
    (tmp_path / "neon.json").write_text(json.dumps(neon))
    (tmp_path / "lake.json").write_text(json.dumps(lake))
    out = tmp_path / "out"
    assemble = ["--stage", "assemble", "--out-dir", str(out)]
    assemble += ["--neon-file", str(tmp_path / "neon.json")]
    assemble += ["--lake-file", str(tmp_path / "lake.json")]
    assemble += ["--ledger-dir", str(tmp_path / "ledger")]
    assert script.main(assemble) == 0, capsys.readouterr().err
    types = [
        json.loads(line)["event_type"]
        for line in (out / "events.jsonl").read_bytes().splitlines()
    ]
    assert types == ["result_recorded", "correction"]
    assert stat.S_IMODE((out / "events.jsonl").stat().st_mode) == 0o600
    assert script.main(assemble) == 2  # never overwritten

    project = ["--stage", "project", "--out-dir", str(out)]
    project += ["--ledger-dir", str(tmp_path / "ledger")]
    project += ["--planned-dir", str(out / "plan-ledger")]
    capsys.readouterr()
    assert script.main(project) == 0, capsys.readouterr().err
    printed = capsys.readouterr().out
    doc = json.loads((out / "projection.json").read_bytes())
    assert doc["content_hash"] == doc["rebuild_hash"]
    assert doc["appended_manifests"] == [2, 3]
    assert doc["views_draft_0032"]["result_record"] == {
        "rows": 1,
        "conflicted": 0,
        "corrected": 1,
    }
    for text in (printed, (out / "projection.json").read_text()):
        assert not any(value in text for value in ("7301", "7302", "7303"))


def _result(game, family="release", home="10", source="a"):
    return build_result_recorded(
        season="2026",
        game_id=game,
        source_family=family,
        values={"home_points": home, "away_points": "3", "completion_state": "c"},
        evidence=[{"source_family": family, "source": source}],
    )


def test_draft_views(script, tmp_path, cluster):
    corrected = _result("4")
    grade = build_grade_recorded(
        season="2026",
        game_id="5",
        target="spread",
        forecast_id=None,
        forecast_link="forecast_absent",
        unlinked_run_ref="run",
        grading_version="g",
        market_snapshot_id=None,
        market_quote_id=None,
        values={"side": "s", "result": "r", "profit_units": "1"},
        evidence=[{"source_family": "legacy"}],
    )
    events = [
        *_schedule(),
        _result("1", home="10"),  # conflict within one family
        _result("1", home="11", source="b"),
        _result("2", source="a"),  # same content, different evidence
        _result("2", source="b"),
        _result("3", family="release"),  # families disagree
        _result("3", family="legacy", home="12"),
        corrected,
        build_correction(
            head=corrected,
            reason_code="source_corrected",
            replacement=_result("4", home="13").payload,
        ),
        grade,
    ]
    _write_ledger(tmp_path, events)
    name = cluster.create_database("views")
    with cluster.connect(name, user="cks_owner") as conn:
        HistoryProjector(conn).load(script._reader(tmp_path))
        conn.execute(script.DRAFT_SQL.read_text())
        conn.commit()

        def query(sql):
            return conn.execute(sql).fetchall()

        assert query(
            "SELECT game_id, families, conflicted, home_points"
            " FROM history.game_result_current ORDER BY game_id"
        ) == [
            ("1", 1, True, None),
            ("2", 1, False, "10"),
            ("3", 2, True, None),
            ("4", 1, False, "13"),
        ]
        assert query(
            "SELECT game_id, conflicted, chain_length, home_points,"
            " jsonb_array_length(evidence) FROM history.result_record"
            " WHERE game_id IN ('1', '2', '4') ORDER BY game_id"
        ) == [
            ("1", True, 1, None, 2),
            ("2", False, 1, "10", 2),
            ("4", False, 2, "13", 1),
        ]
        assert query(
            "SELECT kind, game_id FROM history.outcome_conflict ORDER BY game_id"
        ) == [("result_recorded", "1"), ("cross_family_result", "3")]
        assert query(
            "SELECT season_type, games, result_present, result_conflicted,"
            " grade_records FROM history.outcome_coverage ORDER BY season_type"
        ) == [("UNKNOWN", 3, 1, 1, 1), ("regular", 4, 1, 1, 0)]
        assert query(
            "SELECT has_table_privilege('cks_pipeline', 'history.result_record',"
            " 'SELECT'), has_table_privilege('cks_web', 'history.result_record',"
            " 'SELECT')"
        ) == [(True, False)]


def test_neon_then_lake_stage_wiring(script, monkeypatch, capsys, tmp_path, cluster):
    """Real queries against empty migrated tables; no network, identity check faked."""
    from cks_picks_cfb.season.archive import coverage_lake, coverage_sources, inventory

    name = cluster.create_database("neon")
    identities = []
    # The developer shell is not a scoped one; sibling scripts re-check it on import.
    monkeypatch.setattr(credential_scope, "enforce_credential_scope", lambda: None)

    @contextlib.contextmanager
    def connect(url):
        with cluster.connect(name, user="cks_owner", read_only=True) as conn:
            yield conn

    monkeypatch.setattr(inventory, "open_readonly_postgres_connection", connect)
    monkeypatch.setattr(
        coverage_sources,
        "assert_neon_identity",
        lambda conn, env: identities.append(env),
    )

    class AbsentObjectError(Exception):
        response = {"Error": {"Code": "404"}}

    class EmptyBucket:
        def head_object(self, **kw):
            raise AbsentObjectError

    monkeypatch.setattr(coverage_lake, "build_lake_client", lambda env: EmptyBucket())
    monkeypatch.setattr(script, "require_reviewed_commit", lambda sha: None)
    _write_ledger(tmp_path / "ledger", _schedule())
    monkeypatch.setattr(script, "load_population", lambda: POPULATION)
    check = tmp_path / "check"
    verify = ["--stage", "verify", "--out-dir", str(check)]
    assert script.main([*verify, "--ledger-dir", str(tmp_path / "ledger")]) == 0
    stale = tmp_path / "stale.json"
    stale.write_text(json.dumps({"population_sha256": "0" * 64}))
    monkeypatch.setattr(script, "load_population", load_population)

    out = tmp_path / "out"
    common = ["--out-dir", str(out), "--reviewed-commit", "x", "--population-check"]
    good = str(check / "population-check.json")
    monkeypatch.setenv("DATABASE_URL", "postgresql://never-used")
    monkeypatch.setenv("CKS_CREDENTIAL_SCOPE", "history-read")
    assert script.main(["--stage", "neon", *common, str(stale)]) == 2
    assert identities == []
    assert script.main(["--stage", "neon", *common, good]) == 0, capsys.readouterr().err
    assert identities == ["production"]
    receipts = json.loads((out / "neon-receipts.json").read_bytes())
    assert "game_results" in receipts["empty_sources"]
    state = json.loads((out / "neon-state.json").read_bytes())
    assert state["before"]["tables"] == state["after"]["tables"]

    monkeypatch.delenv("DATABASE_URL")
    monkeypatch.setenv("CFB_R2_BUCKET", "synthetic-bucket")
    monkeypatch.setenv("CKS_CREDENTIAL_SCOPE", "lake-read")
    lake = ["--stage", "lake", "--neon-file", str(out / "neon.json"), *common]
    assert script.main([*lake, str(stale)]) == 2
    assert script.main([*lake, good]) == 0, capsys.readouterr().err
    doc = json.loads((out / "lake.json").read_bytes())
    assert doc["reason"] == "pinned_object_absent"
    receipts = json.loads((out / "lake-receipts.json").read_bytes())
    assert receipts["catalog_row"] == "absent"
    assert "object_last_modified" not in doc

    def refuse(conn, env):
        raise RuntimeError("wrong role")

    monkeypatch.setattr(coverage_sources, "assert_neon_identity", refuse)
    monkeypatch.setattr(
        script, "read_neon_outcomes", lambda *a: pytest.fail("read before identity")
    )
    monkeypatch.delenv("CFB_R2_BUCKET")
    monkeypatch.setenv("DATABASE_URL", "postgresql://never-used")
    monkeypatch.setenv("CKS_CREDENTIAL_SCOPE", "history-read")
    other = ["--stage", "neon", "--out-dir", str(tmp_path / "other")]
    other += ["--reviewed-commit", "x", "--population-check", good]
    capsys.readouterr()
    assert script.main(other) == 1
    assert capsys.readouterr().err.startswith("RuntimeError at ")
    assert not (tmp_path / "other" / "neon.json").exists()


def test_assemble_refuses_a_ledger_that_differs_from_the_pin(
    script, monkeypatch, capsys, tmp_path
):
    _write_ledger(tmp_path / "ledger", _schedule()[:-1])
    monkeypatch.setattr(script, "load_population", lambda: POPULATION)
    out = tmp_path / "out"
    argv = ["--stage", "assemble", "--out-dir", str(out)]
    argv += ["--ledger-dir", str(tmp_path / "ledger")]
    argv += ["--neon-file", "unread", "--lake-file", "unread"]
    assert script.main(argv) == 1
    assert capsys.readouterr().err.startswith("HistoryForbiddenReadError at ")
    assert not (out / "events.jsonl").exists()


def test_project_refuses_a_rebuild_hash_mismatch(
    script, monkeypatch, capsys, tmp_path, cluster
):
    _write_ledger(tmp_path / "ledger", _schedule())
    hashes = iter(("a", "b"))
    monkeypatch.setattr(script, "content_hash", lambda conn: next(hashes))
    out = tmp_path / "out"
    argv = ["--stage", "project", "--out-dir", str(out)]
    argv += ["--ledger-dir", str(tmp_path / "ledger")]
    argv += ["--planned-dir", str(tmp_path / "ledger")]
    assert script.main(argv) == 2
    assert "rebuild hash differs" in capsys.readouterr().err
    assert not (out / "projection.json").exists()


def test_draft_views_expose_no_value_of_a_conflicted_or_superseded_record(
    script, tmp_path, cluster
):
    def result(game, points, source="a"):
        return build_result_recorded(
            season="2026",
            game_id=game,
            source_family="release",
            values={
                "home_points": points,
                "away_points": points,
                "completion_state": "completed",
            },
            evidence=[{"source_family": "release", "source": source}],
        )

    left, right = result("1", "zz-left"), result("1", "zz-right", source="b")
    old, new = result("2", "zz-old"), result("2", "zz-new")
    correction = build_correction(
        head=old, reason_code="source_corrected", replacement=new.payload
    )
    _write_ledger(tmp_path, [left, right, old, correction])
    name = cluster.create_database("exposure")
    text = ""
    with cluster.connect(name, user="cks_owner") as conn:
        HistoryProjector(conn).load(script._reader(tmp_path))
        conn.execute(script.DRAFT_SQL.read_text())
        conn.commit()
        for view in (
            "outcome_record",
            "result_record",
            "grade_record",
            "game_result_current",
            "outcome_conflict",
            "outcome_coverage",
        ):
            query = f"SELECT row_to_json(v)::text FROM history.{view} v"
            text += "".join(row for (row,) in conn.execute(query).fetchall())
    assert "zz-new" in text
    for hidden in ("zz-left", "zz-right", "zz-old"):
        assert hidden not in text
    for event in (left, right, old):
        assert event.payload["content_digest"] not in text
