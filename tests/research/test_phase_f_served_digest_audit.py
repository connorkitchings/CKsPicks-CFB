from __future__ import annotations

import hashlib
import json

import pandas as pd
import pytest

from cks_picks_cfb.season.release import projection_check
from scripts.research import phase_f_served_digest_audit as audit


def ts(value: str) -> pd.Timestamp:
    return pd.Timestamp(value, tz="UTC")


def event(activation_id, action, release, when):
    return {
        "activation_id": activation_id,
        "action": action,
        "release_id": f"production-season-2026-{release}0000",
        "ts": ts(when),
        "source": "test",
    }


def test_extract_predictions_never_parses_other_keys():
    text = (
        '{"game_results": [{"final": NOT JSON <<<}, "predictions": [{"game_id": 1, "x": 2.5}], '
        '"grades": @@garbage@@}'
    )
    # Garbage surrounds the array, so a whole-file decode would fail.
    with pytest.raises(json.JSONDecodeError):
        json.loads(text)
    rows = audit.extract_predictions(text)
    assert rows == [{"game_id": 1, "x": 2.5}]


def test_extract_predictions_requires_exactly_one_array():
    with pytest.raises(ValueError):
        audit.extract_predictions('{"a": 1}')
    with pytest.raises(ValueError):
        audit.extract_predictions('{"predictions": [], "predictions": []}')


def test_recomputed_digest_is_order_independent_and_matches_projection_check():
    rows = [
        {"game_id": 2, "m": 1.5, "release_id": "a"},
        {"game_id": 1, "m": 0.5, "release_id": "a"},
    ]
    shuffled = list(reversed(rows))
    assert projection_check(rows) == projection_check(shuffled)
    assert projection_check(rows)["rows"] == 2


def test_prune_csv_typed_conversion(tmp_path):
    path = tmp_path / "season_release_predictions.csv"
    path.write_text(
        "release_id,game_id,high_confidence,spread_lean,margin\nr1,7,t,,1.5\nr1,8,f,home,2\n"
    )
    rows = audit.read_prediction_csv(path)["r1"]
    assert rows[0] == {
        "release_id": "r1",
        "game_id": 7,
        "high_confidence": True,
        "spread_lean": None,
        "margin": 1.5,
    }
    assert rows[1]["high_confidence"] is False and rows[1]["margin"] == 2.0


def test_authenticated_flag_true_and_false_on_tampered_checks(tmp_path):
    checks = {
        "predictions": {"rows": 1, "sha256": "ab"},
        "games": {"rows": 2, "sha256": "cd"},
    }
    good = audit.checks_sha256(checks)
    registered = {
        "releases": {
            ("production", "production-season-2026-aaaaaaaa00"): {
                "sources": ["s"],
                "checks": {"s": checks},
                "active_week": 7,
                "status": "superseded",
            },
            ("production", "production-season-2026-bbbbbbbb00"): {
                "sources": ["s"],
                "checks": {
                    "s": {**checks, "predictions": {"rows": 1, "sha256": "TAMPERED"}}
                },
                "active_week": 8,
                "status": "superseded",
            },
            ("production", "production-season-2026-cccccccc00"): {
                "sources": ["s"],
                "checks": {"s": checks},
                "active_week": 9,
                "status": "superseded",
            },
        },
        "history": {
            "production": {
                1: {
                    "activation_id": 1,
                    "action": "activate",
                    "release_id": "production-season-2026-aaaaaaaa00",
                    "readback_sha256": good,
                },
                2: {
                    "activation_id": 2,
                    "action": "activate",
                    "release_id": "production-season-2026-bbbbbbbb00",
                    "readback_sha256": good,
                },
            },
            "preview": {},
        },
    }
    by_release = {r["release"]: r for r in audit.registered_table(registered)}
    assert by_release["aaaaaaaa"]["authenticated"] is True
    assert by_release["bbbbbbbb"]["authenticated"] is False
    assert by_release["cccccccc"]["authenticated"] is None


def test_timeline_across_rollback_window_and_pre_activation_games():
    events = [
        event(1, "activate", "aaaaaaaa", "2026-10-15T00:00:00Z"),
        event(2, "activate", "bbbbbbbb", "2026-10-20T00:00:00Z"),
        event(3, "rollback", "aaaaaaaa", "2026-10-22T00:00:00Z"),
        event(4, "activate", "cccccccc", "2026-10-25T00:00:00Z"),
    ]
    games = pd.DataFrame(
        {
            "game_id": [1, 2, 3, 4, 5],
            "kickoff_utc": [
                ts("2026-10-14T12:00:00Z"),  # before the first activation
                ts("2026-10-21T00:00:00Z"),  # bbbbbbbb
                ts("2026-10-23T00:00:00Z"),  # inside the rollback window
                ts("2026-10-24T23:59:59Z"),  # still inside, aaaaaaaa
                ts("2026-10-25T00:00:00Z"),  # activation instant belongs to cccccccc
            ],
        }
    )
    out = audit.week_timeline(games, ts("2026-10-14T00:00:00Z"), events, None)
    assert out["games_preceding_first_retained_activation"] == [1]
    assert out["release_at_cutoff"] == {"status": "pre_activation"}
    assert out["release_at_first_kickoff"]["status"] == "pre_activation"
    assert out["release_at_last_kickoff"]["release"] == "cccccccc"
    assert out["own_kickoff_release_counts"] == {
        "aaaaaaaa": 2,
        "bbbbbbbb": 1,
        "cccccccc": 1,
        "pre_activation": 1,
    }
    assert out["any_kickoff_inside_rollback_window"] is True
    (window,) = out["rollback_windows_with_kickoffs"]
    assert window["kickoffs_inside"] == 2 and window["rolled_back_to"] == "aaaaaaaa"
    assert out["games_differing_from_first_kickoff_release"] is None


def test_timeline_marks_times_after_gap_bound_unresolved():
    events = [event(1, "activate", "aaaaaaaa", "2026-10-15T00:00:00Z")]
    preview = [
        {**event(1, "activate", "aaaaaaaa", "2026-10-14T00:00:00Z")},
        {**event(2, "activate", "dddddddd", "2026-11-01T00:00:00Z")},
    ]
    bound = audit.history_gap_bound(events, preview)
    assert bound == ts("2026-11-01T00:00:00Z")
    games = pd.DataFrame(
        {
            "game_id": [1, 2],
            "kickoff_utc": [ts("2026-10-20T00:00:00Z"), ts("2026-11-02T00:00:00Z")],
        }
    )
    out = audit.week_timeline(games, ts("2026-10-19T00:00:00Z"), events, bound)
    assert out["own_kickoff_release_counts"] == {"aaaaaaaa": 1, "unresolved": 1}
    assert out["games_unresolved_history_gap"] == [2]
    assert out["games_differing_from_first_kickoff_release"] == 1


def write_chain(directory, count, protocol=audit.LEDGER_PROTOCOL):
    directory.mkdir(parents=True, exist_ok=True)
    previous = None
    for look in range(1, count + 1):
        data = json.dumps(
            {
                "schema_version": audit.LEDGER_SCHEMA,
                "protocol_id": protocol,
                "look_count": look,
                "run_id": f"run{look}",
                "family": "fam",
                "previous_entry_sha256": previous,
            },
            sort_keys=True,
        ).encode()
        (directory / f"{look:06d}.json").write_bytes(data)
        previous = hashlib.sha256(data).hexdigest()
    return previous


def test_ledger_chain_verifies_and_reports_head(tmp_path):
    head = write_chain(tmp_path, 3)
    out = audit.verify_ledger_chain(tmp_path)
    assert out["entries"] == 3 and out["head_sha256"] == head
    assert [e["run_id"] for e in out["per_entry"]] == ["run1", "run2", "run3"]


def test_ledger_chain_detects_tampered_entry(tmp_path):
    write_chain(tmp_path, 3)
    path = tmp_path / "000002.json"
    payload = json.loads(path.read_bytes())
    payload["family"] = "changed"
    path.write_bytes(json.dumps(payload, sort_keys=True).encode())
    with pytest.raises(ValueError, match="chain broken at look 3"):
        audit.verify_ledger_chain(tmp_path)


def test_ledger_chain_detects_missing_predecessor(tmp_path):
    write_chain(tmp_path, 3)
    (tmp_path / "000002.json").unlink()
    with pytest.raises(ValueError, match="outside the contiguous chain"):
        audit.verify_ledger_chain(tmp_path)


def test_write_canonical_is_deterministic(tmp_path):
    evidence = {"b": [3, 2, 1], "a": {"z": 1, "y": None}}
    first = audit.write_canonical(evidence, tmp_path / "one.json")
    second = audit.write_canonical(
        dict(reversed(list(evidence.items()))), tmp_path / "two.json"
    )
    assert first == second
    assert (tmp_path / "one.json").read_bytes() == (tmp_path / "two.json").read_bytes()
