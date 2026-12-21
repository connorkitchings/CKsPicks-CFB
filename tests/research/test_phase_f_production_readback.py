from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from cks_picks_cfb.season.release import projection_check
from scripts.research import phase_f_production_readback as rb

APPROVED = "production-season-2026-98cfabfdcd828de9679efb38"
OTHER = "production-season-2026-deadbeefcd828de9679efb38"
HASHES = {i: f"{i:064x}" for i in range(1, 16)}
# Tests anchor on an approved release so the run proceeds to the prediction digests;
# the pinned production anchor is covered by the default-constants tests.
ANCHOR = APPROVED
ANCHOR_SHA = rb.ANCHOR_READBACK_SHA256
R_98 = "production-season-2026-98cfabfdcd828de9679efb38"
R_49 = "production-season-2026-49d16064cd828de9679efb38"
R_82 = "production-season-2026-82cd9df4cd828de9679efb38"


def ts(day: int) -> datetime:
    return datetime(2026, 12, day, tzinfo=timezone.utc)


def history_row(activation_id, action, release, day, prior=APPROVED, sha=None):
    return (
        activation_id,
        "production",
        2026,
        prior,
        release,
        action,
        "ref",
        sha or f"{activation_id:064x}",
        ts(day),
    )


def default_history():
    """Activations 16-18 only (rows 1..15 pruned); 18 is the pinned anchor."""
    return [
        history_row(16, "activate", R_49, 1, prior=R_98),
        history_row(17, "activate", R_82, 2, prior=R_49),
        history_row(18, "activate", ANCHOR, 3, prior=R_82, sha=ANCHOR_SHA),
    ]


class FakeCursor:
    def __init__(
        self,
        *,
        session_user=rb.ROLE,
        identity_user=None,
        read_only="on",
        history=None,
        active=None,
        columns=None,
        pred_rows=None,
        registered=None,
    ):
        self.session_user = session_user
        self.identity_user = identity_user or session_user
        self.read_only = read_only
        self.history = default_history() if history is None else list(history)
        self.active = [ANCHOR] if active is None else active
        self.columns = columns or {t: set(c) for t, c in rb.ALLOWLIST.items()}
        self.pred_rows = pred_rows if pred_rows is not None else [self._pred(1)]
        self.registered = registered
        self.log: list[tuple[str, tuple]] = []
        self._result: list = []

    @staticmethod
    def _pred(game_id: int) -> tuple:
        row = dict.fromkeys(rb.PREDICTION_COLUMNS, "x")
        row.update(game_id=game_id, total_line=51.5, created_at=ts(1))
        return tuple(row[c] for c in rb.PREDICTION_COLUMNS)

    def execute(self, sql, params=()):
        self.log.append((sql, params))
        if sql == rb.SQL_TARGET:
            self._result = [
                (self.session_user, self.session_user, self.read_only, "db1")
            ]
        elif sql == rb.SQL_IDENTITY:
            self._result = [(self.session_user, self.identity_user)]
        elif sql == rb.SQL_COLUMNS:
            self._result = [
                (t, c) for t, cs in self.columns.items() for c in sorted(cs)
            ]
        elif sql == rb.SQL_ACTIVE:
            self._result = [(r,) for r in self.active]
        elif sql == rb.SQL_HISTORY_LATEST:
            last = max(self.history, key=lambda r: r[0]) if self.history else None
            self._result = [(last[0], last[4], last[5], last[7])] if last else []
        elif sql == rb.SQL_HISTORY:
            self._result = sorted(self.history)
        elif sql == rb.SQL_RELEASES:
            checks = self.registered
            if checks is None:
                checks = {"predictions": projection_check(self._pred_dicts())}
            self._result = [
                (
                    APPROVED,
                    "production",
                    2026,
                    "m",
                    "r",
                    15,
                    "active",
                    json.dumps(checks),
                    ts(1),
                    ts(2),
                )
            ]
        elif sql == rb.SQL_PREDICTIONS:
            self._result = self.pred_rows
        else:
            self._result = []

    def _pred_dicts(self):
        return [
            dict(zip(rb.PREDICTION_COLUMNS, r, strict=True)) for r in self.pred_rows
        ]

    def fetchone(self):
        return self._result[0] if self._result else None

    def fetchall(self):
        return self._result


class FakeConn:
    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor

    def close(self):
        pass


def go(cursor, tmp_path, retained=HASHES, **kwargs):
    kwargs.setdefault("anchor_release_id", ANCHOR)
    kwargs.setdefault("anchor_sha256", ANCHOR_SHA)
    return rb.run(lambda: FakeConn(cursor), retained, tmp_path, **kwargs)


# History/prediction queries that must never run when target verification fails.
DATA_QUERIES = (rb.SQL_HISTORY, rb.SQL_RELEASES, rb.SQL_PREDICTIONS)


def assert_no_data_queries(evidence):
    for sql in DATA_QUERIES:
        assert sql not in evidence["statements_executed"]


def test_history_starting_at_16_passes_and_reports_findings(tmp_path):
    cursor = FakeCursor(history=default_history()[:3])
    evidence, status = go(cursor, tmp_path)
    assert status == 0
    found = evidence["findings"]
    assert found["min_activation_id"] == 16 and found["min_activation_gt_15"] is True
    assert found["retained_rows_present"] == []
    assert found["f1_prediction_comparison"]["all_match"] is True
    digest = evidence["projection_digests"][0]
    assert digest["rows_match"] and digest["sha256_match"]
    assert evidence["week15_serving_release"]["activation_id"] == 18
    for info in evidence["files"].values():
        assert len(info["sha256"]) == 64 and (tmp_path / info["file"]).exists()
    assert (tmp_path / "production-readback-evidence.json").exists()


def test_surviving_retained_rows_are_reported_with_hash_differences(tmp_path):
    rows = [
        history_row(i, "activate", APPROVED, 1, sha=("f" * 64 if i == 7 else None))
        for i in (5, 7)
    ] + default_history()
    evidence, status = go(FakeCursor(history=rows), tmp_path)
    found = evidence["findings"]
    assert status == 0
    assert found["min_activation_gt_15"] is False
    assert found["retained_rows_present"] == [5, 7]
    assert found["retained_hash_differs"] == [7]


def test_retained_hashes_are_optional(tmp_path):
    evidence, status = go(FakeCursor(), tmp_path, retained=None)
    assert status == 0
    assert evidence["findings"]["retained_hashes_available"] is False
    assert evidence["findings"]["retained_hash_differs"] is None


def test_load_retained_hashes_returns_none_when_files_absent(tmp_path):
    assert rb.load_retained_hashes(tmp_path) is None


def test_f1_prediction_mismatch_is_a_finding_not_an_abort(tmp_path):
    history = [
        history_row(16, "activate", R_82, 1, prior=R_98),
        history_row(17, "activate", R_82, 2, prior=R_49),
        history_row(18, "activate", ANCHOR, 3, prior=R_82, sha=ANCHOR_SHA),
    ]
    evidence, status = go(FakeCursor(history=history), tmp_path)
    assert status == 0 and "aborted" not in evidence
    comparison = evidence["findings"]["f1_prediction_comparison"]
    assert comparison["all_match"] is False
    assert comparison["observed"]["16"]["release_matches"] is False
    assert comparison["observed"]["17"]["release_matches"] is True


def test_digest_mismatch_is_reported(tmp_path):
    cursor = FakeCursor(registered={"predictions": {"rows": 1, "sha256": "0" * 64}})
    evidence, status = go(cursor, tmp_path)
    assert status == 0
    digest = evidence["projection_digests"][0]
    assert digest["rows_match"] and not digest["sha256_match"]


def test_wrong_session_user_aborts_before_any_data_query(tmp_path):
    evidence, status = go(FakeCursor(session_user="neondb_owner"), tmp_path)
    assert status == 2 and "role" in evidence["aborted"]
    assert_no_data_queries(evidence)
    assert rb.SQL_ACTIVE not in evidence["statements_executed"]


def test_set_role_identity_failure_aborts_before_any_data_query(tmp_path):
    cursor = FakeCursor(identity_user="neondb_owner")
    evidence, status = go(cursor, tmp_path)
    assert status == 2 and "database role check failed" in evidence["aborted"]
    assert_no_data_queries(evidence)


def test_role_assertion_failure_is_converted_to_abort(tmp_path, monkeypatch):
    def boom(cur, environment):
        raise rb.V5ReleaseError("nope")

    monkeypatch.setattr(rb, "assert_v5_database_environment", boom)
    evidence, status = go(FakeCursor(), tmp_path)
    assert status == 2 and "nope" in evidence["aborted"]
    assert_no_data_queries(evidence)


def test_writable_transaction_aborts(tmp_path):
    evidence, status = go(FakeCursor(read_only="off"), tmp_path)
    assert status == 2 and "read-only" in evidence["aborted"]
    assert_no_data_queries(evidence)


@pytest.mark.parametrize("active", [[OTHER], [], [ANCHOR, OTHER]])
def test_active_release_not_anchor_aborts_before_data_queries(tmp_path, active):
    evidence, status = go(FakeCursor(active=active), tmp_path)
    assert status == 2 and "anchor mismatch" in evidence["aborted"]
    assert rb.SQL_HISTORY_LATEST not in evidence["statements_executed"]
    assert_no_data_queries(evidence)


def test_latest_history_readback_not_anchor_aborts(tmp_path):
    history = default_history()[:2] + [
        history_row(18, "activate", ANCHOR, 3, prior=R_82, sha="e" * 64)
    ]
    evidence, status = go(FakeCursor(history=history), tmp_path)
    assert status == 2 and "anchor mismatch" in evidence["aborted"]
    assert_no_data_queries(evidence)


def test_latest_history_release_not_anchor_aborts(tmp_path):
    history = default_history()[:2] + [
        history_row(18, "activate", OTHER, 3, prior=R_82, sha=ANCHOR_SHA)
    ]
    evidence, status = go(FakeCursor(history=history), tmp_path)
    assert status == 2
    assert_no_data_queries(evidence)


def test_custom_anchor_is_honored_and_empty_anchor_refused(tmp_path):
    history = [history_row(9, "activate", OTHER, 3, sha="d" * 64)]
    cursor = FakeCursor(history=history, active=[OTHER])
    evidence, status = go(
        cursor, tmp_path, anchor_release_id=OTHER, anchor_sha256="d" * 64
    )
    assert status == 3 and "aborted" not in evidence  # unapproved serving release
    assert evidence["findings"]["min_activation_id"] == 9
    evidence, status = go(FakeCursor(), tmp_path, anchor_release_id="")
    assert status == 2 and "required" in evidence["aborted"]


def test_every_executed_statement_is_in_statements(tmp_path):
    cursor = FakeCursor()
    evidence, _ = go(cursor, tmp_path)
    assert {sql for sql, _ in cursor.log} <= set(rb.STATEMENTS)
    assert set(evidence["statements_executed"]) <= set(rb.STATEMENTS)
    assert rb.SQL_IDENTITY in evidence["statements_executed"]


def test_tests_make_no_network_connections(tmp_path, monkeypatch):
    import socket

    def refuse(*args, **kwargs):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    _, status = go(FakeCursor(), tmp_path)
    assert status == 0


def test_missing_allowlisted_column_aborts(tmp_path):
    columns = {t: set(c) for t, c in rb.ALLOWLIST.items()}
    columns["season_release_predictions"].discard("total_line")
    evidence, status = go(FakeCursor(columns=columns), tmp_path)
    assert status == 2 and "total_line" in evidence["aborted"]


def test_non_allowlisted_statement_is_refused():
    cursor = rb.GuardedCursor(FakeCursor())
    with pytest.raises(rb.ReadbackAbortError):
        cursor.execute("SELECT game_id FROM public.season_release_predictions")
    with pytest.raises(rb.ReadbackAbortError):
        cursor.execute(rb.SQL_PREDICTIONS + " ")


def test_unapproved_week15_release_is_flagged_and_predictions_not_fetched(tmp_path):
    pinned = rb.ANCHOR_RELEASE_ID
    history = default_history()[:2] + [
        history_row(18, "activate", pinned, 3, prior=R_82, sha=ANCHOR_SHA)
    ]
    cursor = FakeCursor(history=history, active=[pinned])
    evidence, status = rb.run(lambda: FakeConn(cursor), None, tmp_path)
    assert status == 3
    assert evidence["week15_serving_release"]["release_id"] == pinned
    assert "stopped_for_approval" in evidence
    assert rb.SQL_PREDICTIONS not in evidence["statements_executed"]
    assert "projection_digests" not in evidence


def test_rollback_in_window_is_detected(tmp_path):
    history = [
        history_row(16, "rollback", R_49, 3, prior=R_98),
        history_row(17, "activate", R_82, 20, prior=R_49),
        history_row(18, "activate", ANCHOR, 21, prior=R_82, sha=ANCHOR_SHA),
    ]
    evidence, _ = go(FakeCursor(history=history), tmp_path)
    detection = evidence["rollback_detection"]
    assert detection["rollback_in_window"]
    assert detection["non_activate_in_window"] == [
        {"activation_id": 16, "action": "rollback"}
    ]


def test_dry_run_prints_statements_without_connecting(capsys):
    assert rb.main(["--dry-run"]) == 0
    assert capsys.readouterr().out.strip().splitlines() == list(rb.STATEMENTS)


def test_out_dir_is_required(monkeypatch):
    monkeypatch.delenv("CFB_PROVENANCE_OUT", raising=False)
    with pytest.raises(SystemExit):
        rb.main(["--repo-main", "x"])


def test_allowlists_contain_no_outcome_words():
    for table, columns in rb.ALLOWLIST.items():
        for column in columns:
            assert not any(word in column for word in rb.OUTCOME_WORDS), (table, column)


def test_source_has_no_select_star_or_home_paths():
    sources = [Path(rb.__file__), Path(__file__)]
    banned_star = "SELECT " + "*"
    banned_home = "/Use" + "rs/"
    for path in sources:
        text = path.read_text()
        assert banned_star not in text.upper().replace("SELECT  ", "SELECT ")
        assert banned_home not in text
    assert all("*" not in s.split("FROM")[0] for s in rb.STATEMENTS)
