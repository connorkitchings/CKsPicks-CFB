"""Certification report from synthetic ledgers on the fake R2 (no database)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cks_picks_cfb.season.history import certification as cert
from cks_picks_cfb.season.history.events import (
    build_correction,
    build_forecast_recorded,
    build_grade_recorded,
    build_market_lineage,
    build_market_snapshot_recorded,
    build_result_recorded,
    build_schedule_game,
    build_source_attestation,
)
from cks_picks_cfb.season.history.projection import ordered_hash
from tests.season_history_fixtures import Remote

ROOT = Path(__file__).resolve().parents[1]
DENOMINATORS = ROOT / "conf/history/certification_denominators_v1.json"
REGULAR = ("2025", "regular", "fbs_fbs")
POST = ("2025", "postseason", "fbs_fbs")


def denominators() -> cert.Denominators:
    """Games 1-3 regular, 4 postseason, 90 held, 95 CFP."""
    return cert.Denominators(
        slices={REGULAR: frozenset({"1", "2", "3"}), POST: frozenset({"4"})},
        held=frozenset({("2026", "90")}),
        cfp=frozenset({("2026", "95")}),
        phase_f_reference=445,
        digests={"synthetic.json": "0" * 64},
    )


def schedule(game: str, season: str = "2025"):
    return build_schedule_game(
        season=season, game_id=game, fields={"season_type": "regular"}
    )


def forecast(game: str, *, mean: str = "-3.5", run: str = "run-a"):
    return build_forecast_recorded(
        season="2025",
        game_id=game,
        target="spread",
        model_id="m",
        model_version=None,
        run_ref=run,
        values={"mean": mean},
    )


def attest(fc, axis: str, status: str, locator: str = "bundle"):
    return build_source_attestation(
        forecast_id=fc.payload["forecast_id"],
        axis=axis,
        status=status,
        locator=locator,
    )


def result(game: str, *, family: str = "release", home: str = "41", source="a"):
    return build_result_recorded(
        season="2025",
        game_id=game,
        source_family=family,
        values={"home_points": home, "away_points": "39", "completion_state": "done"},
        evidence=[{"source_family": family, "source": source}],
    )


def grade(game: str, *, value: str = "win", version: str = "v1", source="a"):
    return build_grade_recorded(
        season="2025",
        game_id=game,
        target="spread",
        forecast_id=None,
        forecast_link="forecast_absent",
        unlinked_run_ref="ref",
        grading_version=version,
        market_snapshot_id=None,
        market_quote_id=None,
        values={"side": "home", "result": value, "profit_units": "0.9091"},
        evidence=[{"source_family": "release", "source": source}],
    )


def rich_batches():
    """Three manifests: conflicts, corrections, lineage, then a schedule increment."""
    fc, other = forecast("1"), forecast("1", mean="-4.5")
    quote = build_market_snapshot_recorded(
        provider="p",
        quote_id="q",
        game_id="1",
        captured_at="2025-09-01T00:00:00Z",
        lines={"spread": "-3"},
    )
    first_result = result("2")
    first = [
        schedule("1"),
        schedule("2"),
        schedule("3"),
        schedule("90", "2026"),
        fc,
        other,
        attest(fc, "publication", "ORIGINAL_PUBLISHED"),
        attest(other, "publication", "RECONSTRUCTED"),
        attest(fc, "reproducibility", "VERIFIED_EQUIVALENT_COPY"),
        quote,
        build_market_lineage(
            forecast_id=fc.payload["forecast_id"],
            snapshot_event_id=quote.event_id,
            policy="p",
        ),
        result("1"),
        result("1", family="lake", home="42"),  # cross-family disagreement
        first_result,
        grade("1"),
        grade("2"),
        grade("2", value="loss", source="b"),  # grade conflict
        grade("3", version="v2"),  # no result
    ]
    second = [
        build_correction(
            head=first_result,
            reason_code="source_corrected",
            replacement=result("2", home="44", source="c").payload,
        )
    ]
    third = [schedule("4")]
    return first, second, third


def published(*batches) -> Remote:
    remote = Remote()
    writer = remote.writer()
    for events in batches:
        writer.commit(events)
    return remote


def pin_of(remote: Remote, seq: int) -> cert.Pin:
    entries = list(remote.reader().read(as_of_seq=seq))
    rows = [(e["event_id"], *e["ledger_position"]) for x in entries for e in x.events]
    return cert.Pin(seq, entries[-1].manifest_sha256, len(rows), ordered_hash(rows))


def report(remote: Remote, seq: int) -> dict:
    pin = pin_of(remote, seq)
    entries = cert.read_ledger(remote.reader(), pin)
    cert.verify_pin(entries, pin)
    return cert.build_report(cert.replay_facts(entries), pin, denominators())


def slice_of(doc: dict, key=REGULAR) -> dict:
    return next(
        s
        for s in doc["slices"]
        if (s["season"], s["season_type"], s["population"]) == key
    )


def test_axes_count_ledger_evidence_and_leave_the_rest_not_verified():
    doc = report(published(*rich_batches()), 2)
    s = slice_of(doc)
    assert s["schedule"]["games"] == {"recorded": 3, "NOT_VERIFIED": 0}
    assert s["forecast"] == {
        "games": {"recorded": 1, "NOT_VERIFIED": 2},
        "game_targets": {"recorded": 1, "NOT_VERIFIED": 5},
        "forecast_versions": 2,
        "conflicted_forecast_keys": 1,
    }
    assert s["market"]["game_targets_with_lineage"]["recorded"] == 1
    assert s["result"]["games"] == {"agreed": 1, "conflicted": 1, "NOT_VERIFIED": 1}
    assert s["result"]["corrected_games"] == 1
    assert s["grade"]["records_by_result_status"] == {
        "absent": 1,
        "agreed": 1,
        "conflicted": 1,
    }
    assert s["grade"]["conflicted_records"] == 1
    assert s["grade"]["records_under_corrected_result"] == 1
    assert s["publication"]["forecast_versions_by_status"] == {
        "ORIGINAL_PUBLISHED": 1,
        "RECONSTRUCTED": 1,
    }
    assert s["reproducibility"]["forecast_versions_by_status"] == {
        "NOT_VERIFIED": 1,
        "VERIFIED_EQUIVALENT_COPY": 1,
    }
    assert s["prospective"]["forecast_versions_by_status"] == {
        "RECONSTRUCTED": 1,
        "NOT_VERIFIED": 1,
    }
    assert doc["ledger"]["outcome_conflicts_by_kind"] == {
        "cross_family_result": 1,
        "grade_recorded": 1,
    }
    assert doc["ledger"]["corrections_by_target_type"] == {"result_recorded": 1}
    assert doc["identity_unmatched"] == "NOT_VERIFIED"


def test_held_games_are_held_not_missing():
    doc = report(published(*rich_batches()), 2)
    assert doc["held"] == {
        "games": 1,
        "disposition": "HELD",
        "schedule_identities_recorded": 1,
    }
    assert doc["ledger"]["outside_slices"]["schedule_games"] == 0


def test_report_follows_the_pin_across_a_schedule_increment():
    remote = published(*rich_batches())
    before, after = report(remote, 2), report(remote, 3)
    assert slice_of(before, POST)["schedule"]["games"]["recorded"] == 0
    assert slice_of(after, POST)["schedule"]["games"]["recorded"] == 1
    assert before == report(published(*rich_batches()[:2]), 2)


def test_no_outcome_value_reaches_the_report():
    text = json.dumps(report(published(*rich_batches()), 3))
    for leaked in ('"41"', '"42"', '"44"', "0.9091", "home_points", "profit", "loss"):
        assert leaked not in text


@pytest.mark.parametrize(
    "event",
    [
        result("1"),  # control: a listed 2025 game is accepted
        build_result_recorded(
            season="2026",
            game_id="90",
            source_family="lake",
            values={"home_points": "1", "away_points": "0", "completion_state": "x"},
            evidence=[{"source_family": "lake"}],
        ),
    ],
)
def test_outcomes_for_held_games_are_refused(event):
    remote = published([event])
    if event.payload["season"] == "2025":
        report(remote, 1)
        return
    with pytest.raises(cert.CertificationError, match="held or excluded"):
        report(remote, 1)


@pytest.mark.parametrize(
    "change",
    [{"manifest_sha256": "f" * 64}, {"events": 1}, {"content_hash": "f" * 64}],
)
def test_a_wrong_pin_is_refused(change):
    remote = published(*rich_batches())
    pin = pin_of(remote, 3)
    wrong = cert.Pin(**{**pin.__dict__, **change})
    with pytest.raises(cert.CertificationError, match="pin"):
        cert.verify_pin(cert.read_ledger(remote.reader(), wrong), wrong)


def test_a_database_difference_fails():
    remote = published(*rich_batches())
    facts = cert.replay_facts(cert.read_ledger(remote.reader(), pin_of(remote, 3)))
    other = {**facts, "grade": facts["grade"][1:]}
    with pytest.raises(cert.CertificationError, match="grade"):
        cert.reconcile_facts(facts, other)


def test_committed_denominators_match_the_contract():
    pinned = cert.load_denominators(DENOMINATORS, ROOT)
    sizes = {k: len(v) for k, v in pinned.slices.items()}
    assert sizes == {
        ("2025", "postseason", "fbs_fbs"): 46,
        ("2025", "regular", "fbs_fbs"): 762,
        ("2025", "regular", "fbs_fcs"): 126,
        ("2026", "regular", "fbs_fbs"): 329,
    }
    assert (len(pinned.held), len(pinned.cfp), pinned.phase_f_reference) == (
        446,
        8,
        445,
    )
    assert cert.load_pin(ROOT / "conf/history/certification_pin_seq8_v1.json").seq == 8


def test_a_changed_population_file_is_refused(tmp_path):
    doc = json.loads(DENOMINATORS.read_bytes())
    doc["population"]["sha256"] = "0" * 64
    path = tmp_path / "d.json"
    path.write_text(json.dumps(doc))
    with pytest.raises(cert.CertificationError, match="pinned digest"):
        cert.load_denominators(path, ROOT)
