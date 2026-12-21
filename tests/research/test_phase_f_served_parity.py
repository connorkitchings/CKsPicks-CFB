from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pandas as pd
import pytest

from scripts.research import phase_f_served_parity as gate

T1, T2 = "tier1_direct_production_rows", "tier2_digest_verified_equivalent"
T4, META = "tier4_reconstructed_unverified", "metadata_only_digest_registered"


def event(activation_id, action, release, since):
    return {
        "activation_id": activation_id,
        "action": action,
        "release": release,
        "since": since,
        "source": "test",
    }


def make_evidence(events, tiers, bound=None):
    return {
        "production_timeline": {
            "events": events,
            "history_gap": {"lower_bound_for_a_new_production_release": bound},
        },
        "evidence_tiers": {
            "release_evidence": {r: {"tier": t} for r, t in tiers.items()}
        },
        "recomputed_digests": {"local_candidates": []},
    }


def make_inputs(tmp_path, kickoffs_by_week):
    """kickoffs_by_week: {week: {game_id: kickoff}}; weeks missing get one far-future game."""
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    files, next_id = {}, 9000
    for week in gate.WEEKS:
        games = kickoffs_by_week.get(week)
        if games is None:
            games = {next_id: "2026-12-01T00:00:00+00:00"}
            next_id += 1
        rows = []
        for game_id, kickoff in games.items():
            for is_home in (True, False):
                rows.append(
                    {
                        "season": 2026,
                        "week": week,
                        "game_id": game_id,
                        "is_home": is_home,
                        "team": f"t{game_id}{is_home}",
                        "kickoff_utc": pd.Timestamp(kickoff),
                        "v5": 1.0 if is_home else 0.5,
                        "v5_sigma": 2.0,
                    }
                )
        name = f"inputs_week{week:02d}.parquet"
        pd.DataFrame(rows).to_parquet(inputs / name)
        files[name] = hashlib.sha256((inputs / name).read_bytes()).hexdigest()
    (inputs / "manifest.json").write_text(json.dumps({"files": files}))
    return inputs


def run(tmp_path, kickoffs, events, tiers, bound=None):
    inputs = make_inputs(tmp_path, kickoffs)
    evidence = tmp_path / "evidence.json"
    evidence.write_text(json.dumps(make_evidence(events, tiers, bound)))
    return gate.build_gate(inputs, evidence, None), inputs, evidence


EARLY = "2026-09-01T00:00:00+00:00"


def by_id(result):
    return {g["game_id"]: g for g in result["games"]}


def test_first_kickoff_release_wins_when_it_exists(tmp_path):
    events = [event(1, "activate", "aaaaaaaa", "2026-10-01T00:00:00+00:00")]
    kicks = {7: {1: "2026-10-10T00:00:00+00:00", 2: "2026-10-12T00:00:00+00:00"}}
    result, *_ = run(tmp_path, kicks, events, {"aaaaaaaa": T1})
    games = by_id(result)
    assert (
        games[1]["comparator_release"] == games[2]["comparator_release"] == "aaaaaaaa"
    )
    assert not games[1]["differs_first_vs_own"]


def test_partial_coverage_falls_through_to_own_kickoff(tmp_path):
    # Week-7-like: first kickoff precedes the only activation.
    events = [event(1, "activate", "aaaaaaaa", "2026-10-15T02:09:01+00:00")]
    kicks = {
        7: {
            1: "2026-10-13T23:00:00+00:00",
            2: "2026-10-14T20:00:00+00:00",
            3: "2026-10-15T20:00:00+00:00",
            4: "2026-10-16T20:00:00+00:00",
        }
    }
    result, *_ = run(tmp_path, kicks, events, {"aaaaaaaa": T2})
    games = by_id(result)
    assert games[1]["comparator_release"] == gate.UNCOVERED
    assert games[2]["comparator_release"] == gate.UNCOVERED
    assert (
        games[3]["comparator_release"] == games[4]["comparator_release"] == "aaaaaaaa"
    )
    assert games[3]["first_kickoff_release"] == gate.UNCOVERED
    assert games[3]["differs_first_vs_own"]
    assert games[3]["pass"] and not games[1]["pass"]
    assert result["summary"]["uncovered_game_ids"] == [1, 2]
    assert result["summary"]["per_week"]["7"] == {gate.UNCOVERED: 2, T2: 2}


def test_first_kickoff_release_used_even_when_own_kickoff_differs(tmp_path):
    events = [
        event(1, "activate", "aaaaaaaa", "2026-10-01T00:00:00+00:00"),
        event(2, "activate", "bbbbbbbb", "2026-10-11T00:00:00+00:00"),
    ]
    kicks = {8: {1: "2026-10-10T00:00:00+00:00", 2: "2026-10-12T00:00:00+00:00"}}
    result, *_ = run(tmp_path, kicks, events, {"aaaaaaaa": T1, "bbbbbbbb": T4})
    late = by_id(result)[2]
    assert late["comparator_release"] == "aaaaaaaa"
    assert late["own_kickoff_release"] == "bbbbbbbb"
    assert late["differs_first_vs_own"] and late["pass"]


def test_rollback_counts_as_activation_and_lists_window_kickoffs(tmp_path):
    events = [
        event(1, "activate", "aaaaaaaa", "2026-10-01T00:00:00+00:00"),
        event(2, "activate", "bbbbbbbb", "2026-10-05T00:00:00+00:00"),
        event(3, "rollback", "aaaaaaaa", "2026-10-10T00:00:00+00:00"),
        event(4, "activate", "cccccccc", "2026-10-20T00:00:00+00:00"),
    ]
    kicks = {
        9: {
            1: "2026-10-11T00:00:00+00:00",
            2: "2026-10-21T00:00:00+00:00",
        },
        10: {3: "2026-10-12T00:00:00+00:00"},
    }
    tiers = {"aaaaaaaa": T1, "bbbbbbbb": T1, "cccccccc": T1}
    result, *_ = run(tmp_path, kicks, events, tiers)
    games = by_id(result)
    assert games[1]["comparator_release"] == "aaaaaaaa"  # rollback target is active
    assert games[3]["comparator_release"] == "aaaaaaaa"
    assert 1 in result["summary"]["rollback_window_kickoff_game_ids"]
    assert 3 in result["summary"]["rollback_window_kickoff_game_ids"]
    assert 2 not in result["summary"]["rollback_window_kickoff_game_ids"]


def test_history_gap_kickoffs_are_uncovered(tmp_path):
    events = [event(1, "activate", "aaaaaaaa", "2026-10-01T00:00:00+00:00")]
    kicks = {15: {1: "2026-12-12T20:00:00+00:00"}}
    result, *_ = run(
        tmp_path, kicks, events, {"aaaaaaaa": T1}, bound="2026-12-06T23:30:38+00:00"
    )
    game = by_id(result)[1]
    assert game["comparator_release"] == gate.UNCOVERED
    assert game["uncovered_reason"] == "history_gap"
    assert not game["pass"]


@pytest.mark.parametrize("tier", [T4, META, "unresolved"])
def test_non_proving_tiers_fail_with_exit_1(tmp_path, tier):
    events = [event(1, "activate", "aaaaaaaa", EARLY)]
    inputs = make_inputs(tmp_path, {})
    evidence = tmp_path / "evidence.json"
    evidence.write_text(json.dumps(make_evidence(events, {"aaaaaaaa": tier})))
    out = tmp_path / "out.json"
    code = gate.main(
        [
            "--inputs-dir",
            str(inputs),
            "--audit-evidence",
            str(evidence),
            "--output",
            str(out),
        ]
    )
    assert code == 1
    assert not json.loads(out.read_text())["summary"]["gate_passed"]


def test_uncovered_game_blocks_gate_with_exit_1(tmp_path):
    events = [event(1, "activate", "aaaaaaaa", "2026-12-02T00:00:00+00:00")]
    inputs = make_inputs(tmp_path, {})  # all games kick off before the activation
    evidence = tmp_path / "evidence.json"
    evidence.write_text(json.dumps(make_evidence(events, {"aaaaaaaa": T1})))
    out = tmp_path / "out.json"
    args = ["--inputs-dir", str(inputs), "--audit-evidence", str(evidence)]
    assert gate.main([*args, "--output", str(out)]) == 1


def test_all_tier1_to_3_exit_0_only_with_445_games(tmp_path, monkeypatch):
    events = [event(1, "activate", "aaaaaaaa", EARLY)]
    inputs = make_inputs(tmp_path, {})
    evidence = tmp_path / "evidence.json"
    evidence.write_text(json.dumps(make_evidence(events, {"aaaaaaaa": T1})))
    args = ["--inputs-dir", str(inputs), "--audit-evidence", str(evidence)]
    # Nine synthetic games: every game passes its tier but the population is not 445.
    assert gate.main([*args, "--output", str(tmp_path / "a.json")]) == 1
    monkeypatch.setattr(gate, "EXPECTED_GAMES", 9)
    assert gate.main([*args, "--output", str(tmp_path / "b.json")]) == 0


def test_cli_offers_no_exception_input():
    source = Path(gate.__file__).read_text()
    flags = set(re.findall(r'add_argument\(\s*"(--[a-z-]+)"', source))
    assert flags == {
        "--lab-root",
        "--repo-main",
        "--inputs-dir",
        "--audit-evidence",
        "--output",
    }


def test_output_is_deterministic(tmp_path):
    events = [event(1, "activate", "aaaaaaaa", EARLY)]
    inputs = make_inputs(tmp_path, {})
    evidence = tmp_path / "evidence.json"
    evidence.write_text(json.dumps(make_evidence(events, {"aaaaaaaa": T1})))
    args = ["--inputs-dir", str(inputs), "--audit-evidence", str(evidence)]
    gate.main([*args, "--output", str(tmp_path / "1.json")])
    gate.main([*args, "--output", str(tmp_path / "2.json")])
    assert (tmp_path / "1.json").read_bytes() == (tmp_path / "2.json").read_bytes()


def test_row_parity_failure_fails_the_game(tmp_path):
    events = [event(1, "activate", "aaaaaaaa", EARLY)]
    inputs = make_inputs(tmp_path, {7: {1: "2026-10-01T00:00:00+00:00"}})
    evidence = json.loads(json.dumps(make_evidence(events, {"aaaaaaaa": T1})))
    rows = [
        {
            "game_id": game_id,
            "predicted_spread": 0.5,
            "predicted_total": 1.5,
            "predicted_spread_std_dev": 2.0,
        }
        for game_id in [1, *range(9000, 9008)]
    ]
    from cks_picks_cfb.season.release import projection_check

    cand = "season-2026-aaaaaaaa0000"
    evidence["recomputed_digests"]["local_candidates"] = [
        {
            "candidate": cand,
            "release": "aaaaaaaa",
            "recomputed": projection_check(rows),
            "registered": [{"environment": "production", "match": True}],
        }
    ]
    path = tmp_path / "main" / gate.CANDIDATE_DIR / cand
    path.mkdir(parents=True)
    (path / "serving-projections.json").write_text(json.dumps({"predictions": rows}))
    evidence_path = tmp_path / "evidence.json"
    evidence_path.write_text(json.dumps(evidence))
    result = gate.build_gate(inputs, evidence_path, tmp_path / "main")
    # Reconstructed margin is 0.5, total 1.5, sigma 2.0: equals the served rows.
    assert result["row_parity"]["aaaaaaaa"]["passed"]
    # Served rows that no longer match the audited digest fail the games.
    rows[0]["predicted_spread"] = 9.0
    (path / "serving-projections.json").write_text(json.dumps({"predictions": rows}))
    result = gate.build_gate(inputs, evidence_path, tmp_path / "main")
    assert result["row_parity"]["aaaaaaaa"]["status"] == "digest_mismatch"
    assert not by_id(result)[1]["pass"]
    # Rows whose digest is audited but differ from the reconstruction also fail.
    evidence["recomputed_digests"]["local_candidates"][0]["recomputed"] = (
        projection_check(rows)
    )
    evidence_path.write_text(json.dumps(evidence))
    result = gate.build_gate(inputs, evidence_path, tmp_path / "main")
    assert not result["row_parity"]["aaaaaaaa"]["passed"]
    assert not by_id(result)[1]["pass"]


def test_allowlisted_columns_are_outcome_blind():
    banned = re.compile(r"points|score|result|grade|final|winner|postgame")
    assert not [c for c in gate.ALLOWED_COLUMNS if banned.search(c)]
    assert not [c for c in gate.SERVED_COLUMNS if banned.search(c)]


def test_forbidden_column_read_is_refused(tmp_path):
    with pytest.raises(gate.ForbiddenReadError):
        gate.read_allowed(tmp_path / "x.parquet", ["game_id", "home_points"])


def test_new_files_hardcode_no_user_paths():
    here = Path(__file__)
    for path in (Path(gate.__file__), here):
        text = path.read_text()
        assert "/" + "Users/" not in text
