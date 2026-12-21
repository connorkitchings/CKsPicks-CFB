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


def ts(day: int) -> datetime:
    return datetime(2026, 12, day, tzinfo=timezone.utc)


class FakeCursor:
    def __init__(
        self,
        *,
        session_user=rb.ROLE,
        read_only="on",
        hashes=None,
        history_after=(),
        columns=None,
        pred_rows=None,
        registered=None,
        serving_release=APPROVED,
    ):
        self.session_user = session_user
        self.read_only = read_only
        self.hashes = hashes or HASHES
        self.history_after = list(history_after)
        self.columns = columns or {t: set(c) for t, c in rb.ALLOWLIST.items()}
        self.pred_rows = pred_rows if pred_rows is not None else [self._pred(1)]
        self.registered = registered
        self.serving_release = serving_release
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
        elif sql == rb.SQL_COLUMNS:
            self._result = [
                (t, c) for t, cs in self.columns.items() for c in sorted(cs)
            ]
        elif sql == rb.SQL_HISTORY_RETAINED:
            self._result = [
                (i, APPROVED, h, ts(1)) for i, h in sorted(self.hashes.items())
            ]
        elif sql == rb.SQL_HISTORY_AFTER:
            self._result = self.history_after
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
        return self._result[0]

    def fetchall(self):
        return self._result


class FakeConn:
    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor

    def close(self):
        pass


def history_row(activation_id, action, release, day):
    return (
        activation_id,
        "production",
        2026,
        APPROVED,
        release,
        action,
        "ref",
        f"{activation_id:064x}",
        ts(day),
    )


def go(cursor, tmp_path):
    return rb.run(lambda: FakeConn(cursor), HASHES, tmp_path)


def test_happy_path_matches_digest_and_writes_hashed_files(tmp_path):
    cursor = FakeCursor(history_after=[history_row(16, "activate", APPROVED, 3)])
    evidence, status = go(cursor, tmp_path)
    assert status == 0
    digest = evidence["projection_digests"][0]
    assert digest["rows_match"] and digest["sha256_match"]
    assert evidence["week15_serving_release"]["approved"]
    for info in evidence["files"].values():
        assert len(info["sha256"]) == 64 and (tmp_path / info["file"]).exists()
    assert (tmp_path / "production-readback-evidence.json").exists()
    assert set(cursor.log[i][0] for i in range(len(cursor.log))) <= set(rb.STATEMENTS)


def test_digest_mismatch_is_reported(tmp_path):
    cursor = FakeCursor(registered={"predictions": {"rows": 1, "sha256": "0" * 64}})
    evidence, status = go(cursor, tmp_path)
    assert status == 0
    digest = evidence["projection_digests"][0]
    assert digest["rows_match"] and not digest["sha256_match"]


def test_wrong_session_user_aborts_before_any_data_query(tmp_path):
    cursor = FakeCursor(session_user="neondb_owner")
    evidence, status = go(cursor, tmp_path)
    assert status == 2 and "role" in evidence["aborted"]
    assert rb.SQL_HISTORY_RETAINED not in evidence["statements_executed"]


def test_writable_transaction_aborts(tmp_path):
    evidence, status = go(FakeCursor(read_only="off"), tmp_path)
    assert status == 2 and "read-only" in evidence["aborted"]
    assert rb.SQL_HISTORY_RETAINED not in evidence["statements_executed"]


def test_readback_hash_mismatch_aborts_without_data_queries(tmp_path):
    cursor = FakeCursor(hashes={**HASHES, 7: "f" * 64})
    evidence, status = go(cursor, tmp_path)
    assert status == 2 and "[7]" in evidence["aborted"]
    assert rb.SQL_HISTORY_AFTER not in evidence["statements_executed"]
    assert rb.SQL_PREDICTIONS not in evidence["statements_executed"]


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
    cursor = FakeCursor(history_after=[history_row(16, "activate", OTHER, 3)])
    evidence, status = go(cursor, tmp_path)
    assert status == 3
    assert evidence["week15_serving_release"]["release_id"] == OTHER
    assert "stopped_for_approval" in evidence
    assert rb.SQL_PREDICTIONS not in evidence["statements_executed"]
    assert "projection_digests" not in evidence


def test_rollback_in_window_is_detected(tmp_path):
    cursor = FakeCursor(
        history_after=[
            history_row(16, "rollback", APPROVED, 3),
            history_row(17, "activate", APPROVED, 20),
        ]
    )
    evidence, _ = go(cursor, tmp_path)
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
