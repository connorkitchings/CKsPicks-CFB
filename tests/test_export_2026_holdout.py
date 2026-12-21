"""Holdout inventory: lineage, timing, outcome-blindness, determinism, pin stops."""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest

from cks_picks_cfb.season.manifest import canonical, sha
from tests.season_fixtures import MemoryReader

ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "scripts/research/export_2026_holdout.py"
spec = importlib.util.spec_from_file_location("export_2026_holdout", SCRIPT)
export = importlib.util.module_from_spec(spec)
spec.loader.exec_module(export)

REAL = ROOT / "conf/season/2026"
EARLY, LATE = "2026-09-01T00:00:00+00:00", "2026-12-31T00:00:00+00:00"


class StampedReader(MemoryReader):
    """In-memory lake with object stamps; records every object fetched."""

    def __init__(self) -> None:
        super().__init__()
        self.stamps: dict[str, str] = {}
        self.fetched: list[str] = []

    def add(self, name: str, value, stamp: str = EARLY) -> dict:
        self.stamps[name] = stamp
        return super().add(name, value)

    def pin_only(self, name: str, stamp: str = EARLY) -> dict:
        """A pin whose bytes are absent: any fetch fails."""
        self.stamps[name] = stamp
        return {"uri": name, "sha256": "f" * 64}

    def read_bytes(self, path: str) -> bytes:
        self.fetched.append(path)
        return super().read_bytes(path)

    def object_metadata(self, path: str) -> dict:
        return {"last_modified": self.stamps[path]}


def games_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "game_id": [1, 2],
            "season": 2026,
            "season_type": "regular",
            "week": [0, 15],
            "home_classification": "fbs",
            "away_classification": "fbs",
            "kickoff_utc": ["2026-09-05T12:00:00Z", "2026-12-05T12:00:00Z"],
            # outcome and rating columns that must never be read
            "home_points": [31, 17],
            "away_points": [10, 20],
            "home_postgame_elo": [1500.0, 1400.0],
        }
    )


def quotes_frame(stamp_by_game: dict[int, str]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "game_id": list(stamp_by_game),
            "quote_id": [f"q{g}" for g in stamp_by_game],
            "captured_at": list(stamp_by_game.values()),
            "__captured_at": list(stamp_by_game.values()),
        }
    )


def manifest(
    reader, week_last: int, name: str, late: set[str] = frozenset(), quotes=None
):
    stamp = lambda key: LATE if key in late else EARLY  # noqa: E731
    inputs = {
        "schedule": reader.add(f"{name}/schedule", games_frame(), stamp("schedule")),
        "finals": reader.pin_only(f"{name}/finals", stamp("finals")),
        "byplay": reader.add(f"{name}/byplay", {"k": 1}, stamp("byplay")),
        "drives": reader.add(f"{name}/drives", {"k": 2}, stamp("drives")),
        "reconciliation": reader.add(f"{name}/rec", {"k": 3}, stamp("reconciliation")),
        "market_quotes": reader.add(
            f"{name}/quotes",
            quotes_frame({1: "2026-08-30T00:00:00Z", 2: "2026-12-30T00:00:00Z"})
            if quotes is None
            else quotes,
            LATE,  # a late market object must never block
        ),
    }
    cutoffs = {str(w): f"2026-10-{w + 1:02d}T00:00:00Z" for w in range(week_last + 1)}
    return {
        "schema_version": "season_revision_v1",
        "season": 2026,
        "revision_id": name,
        "captured_at": "2026-09-30T00:00:00Z",
        "pre_week_cutoffs": cutoffs,
        "inputs": inputs,
    }


@pytest.fixture
def lake():
    reader = StampedReader()
    model = {
        "model_id": "m",
        "inputs": {"priors": reader.add("model/priors", {"p": 1}, EARLY)},
    }
    revisions = {
        "w8_v1": manifest(reader, 8, "w8_v1"),
        "w16_v1": manifest(reader, 16, "w16_v1"),
    }
    return reader, revisions, model


def build(reader, revisions, model, git_times=None, near=()):
    return export.build_inventory(
        {n: canonical(r) for n, r in revisions.items()},
        canonical(model),
        reader,
        git_times or {},
        list(near),
    )


# ------------------------------------------------------------------ lineage


def test_epa_revisions_are_excluded_and_listed_with_a_reason():
    names = [
        p.stem.removeprefix("revision_manifest_")
        for p in REAL.glob("revision_manifest_w*_v*.json")
    ]
    included, excluded = export.select_lineage(names)

    assert set(excluded) == {"w16_epa_v1", "w16_epa_v2"}
    assert all(excluded.values())
    assert not set(excluded) & set(included)
    assert included[0] == "w7_v1" and included[-1] == "w16_v1" and len(included) == 17


def test_unrecognized_or_post_close_manifest_name_is_rejected():
    with pytest.raises(ValueError, match="neither in the lineage"):
        export.select_lineage(["w16_v1", "w16_epa_v3"])
    with pytest.raises(ValueError, match="past the final close"):
        export.select_lineage(["w16_v1", "w17_v1"])
    with pytest.raises(ValueError, match="final close"):
        export.select_lineage(["w15_v1"])


def test_real_week7_manifest_is_inventoried_not_rejected_and_flagged():
    raw = (REAL / "revision_manifest_w7_v1.json").read_bytes()
    section = export.manifest_section("w7_v1", raw)

    assert section["guards"]["captured_after_newest_cutoff"] is True
    assert section["manifest_sha256"] == sha(raw)


def test_week_sources_use_last_revision_and_mark_weeks_zero_to_six_retrospective():
    names = [
        p.stem.removeprefix("revision_manifest_")
        for p in REAL.glob("revision_manifest_w*_v*.json")
    ]
    included, _ = export.select_lineage(names)
    revisions = {
        n: json.loads((REAL / f"revision_manifest_{n}.json").read_bytes())
        for n in included
    }
    sources = export.week_sources(revisions)

    assert all(
        sources[w] == {"manifest": "w7_v1", "retrospective": True} for w in range(7)
    )
    assert sources[7] == {"manifest": "w7_v1", "retrospective": False}
    assert sources[8]["manifest"] == "w8_v3" and sources[11]["manifest"] == "w11_v2"
    assert sources[13]["manifest"] == "w13_v2" and sources[15]["manifest"] == "w15_v1"


# ------------------------------------------------------------------- timing


def test_timing_row_distinguishes_verified_late_and_unverifiable():
    cutoff = "2026-10-01T00:00:00Z"

    def row(stamp):
        return export.timing_row(1, "m", "i", "football_input", stamp, "b", cutoff)

    assert row("2026-09-30T00:00:00+00:00")["state"] == "verified"
    assert row("2026-10-02T00:00:00+00:00")["reason"] == "stamped after the cutoff"
    unknown = row(None)
    assert (
        unknown["state"] == "unverified"
        and unknown["reason"] == "no availability record"
    )


def test_late_football_input_blocks_and_is_named_by_week(lake):
    reader, revisions, model = lake
    revisions["w8_v1"] = manifest(reader, 8, "w8_v1", late={"byplay"})
    _, inventory = build(reader, revisions, model)

    assert inventory["verdict"]["confirmation"] == "confirmation blocked"
    assert inventory["verdict"]["inventory"] == "inventory complete"
    assert inventory["verdict"]["affected"]["8"] == ["byplay"]
    assert inventory["verdict"]["remediation_options"]


def test_missing_availability_record_is_listed_not_passed(lake):
    reader, revisions, model = lake
    revisions["w8_v1"]["score_reconciliation_exceptions"] = {
        "uri": "conf/x.json",
        "sha256": "e" * 64,
    }
    _, inventory = build(reader, revisions, model, git_times={"e" * 64: None})

    assert "score_reconciliation_exceptions" in inventory["verdict"]["affected"]["8"]


def test_all_inputs_in_time_is_eligible_and_late_market_never_blocks(lake):
    reader, revisions, model = lake
    export_manifest, inventory = build(reader, revisions, model)
    # every week's cutoff is in October, the football objects are stamped September
    # except the retrospective manifest capture; market objects are stamped December.
    weeks = {r["week"]: r for r in inventory["coverage_table"]}

    assert weeks[0]["quotes"]["fbs_vs_fbs"] == {"lined": 1, "total": 1}
    assert weeks[15]["quotes"]["fbs_vs_fbs"] == {
        "lined": 0,
        "total": 1,
    }  # late quote kept missing
    assert weeks[15]["quotes"]["late_rows_excluded"] == 1
    assert inventory["verdict"]["confirmation"] == "confirmation-eligible"
    assert export_manifest["excluded_manifests"] == {}


# --------------------------------------------------------- outcome blindness


def test_outcomes_are_never_fetched_and_scores_never_appear(lake):
    reader, revisions, model = lake
    export_manifest, inventory = build(reader, revisions, model)
    text = json.dumps(inventory) + json.dumps(export_manifest)

    assert not any(uri.endswith("/finals") for uri in reader.fetched)
    for forbidden in ("home_points", "away_points", "elo"):
        assert forbidden not in text
    assert not set(export.SCHEDULE_COLUMNS) & {"home_points", "away_points"}
    assert inventory["coverage_table"][0]["outcomes"]["read"] == "hash only, never read"


# ------------------------------------------------------------------ pin stops


def test_pin_with_changed_hash_stops_the_inventory(lake):
    reader, revisions, model = lake
    revisions["w8_v1"]["inputs"]["byplay"]["sha256"] = "0" * 64

    with pytest.raises(export.PinError, match="input checksum changed") as stop:
        build(reader, revisions, model)
    assert stop.value.evidence["input"] == "byplay"


def test_unresolvable_pin_stops_the_inventory_and_names_it(lake):
    reader, revisions, model = lake
    revisions["w16_v1"]["inputs"]["drives"] = {"uri": "gone/drives", "sha256": "1" * 64}

    with pytest.raises(export.PinError) as stop:
        build(reader, revisions, model)
    assert stop.value.evidence["manifest"] == "w16_v1"
    assert stop.value.evidence["uri"] == "gone/drives"


def test_exceptions_pin_absent_from_history_stops(lake):
    reader, revisions, model = lake
    revisions["w8_v1"]["score_reconciliation_exceptions"] = {
        "uri": "conf/x.json",
        "sha256": "d" * 64,
    }

    with pytest.raises(export.PinError, match="repository history"):
        build(reader, revisions, model, git_times={})


# -------------------------------------------------------------- determinism


def test_two_runs_write_identical_hashes(lake, tmp_path):
    reader, revisions, model = lake
    first = export.write_outputs(tmp_path / "a", *build(reader, revisions, model))
    second = export.write_outputs(
        tmp_path / "b", *build(reader, copy.deepcopy(revisions), model)
    )

    assert first == second
    assert export.compare_runs(tmp_path / "a", tmp_path / "b")["identical"] is True
    assert (tmp_path / "a/SHA256SUMS").read_text() == (
        tmp_path / "b/SHA256SUMS"
    ).read_text()


# ------------------------------------------------------------------ exposure


def test_exposure_audit_shares_only_the_v5_forecast():
    audit = export.exposure_audit()

    assert all(
        shared == ["v5_forecast"] for shared in audit["shared_with_exposed"].values()
    )
    assert set(audit["exposed_candidates"]) == {
        "baseline",
        "B1s",
        "B3",
        "P1",
        "P2",
        "P3",
        "P4",
    }
    assert "public" in export.comparator_disclosure()["statement"]


# ------------------------------------------------------------ near-kickoff


def test_near_kickoff_captures_are_listed_only_as_analysis_only(lake):
    reader, revisions, model = lake
    capture = {"capture_id": "c1", "uri": "bronze/nk", "sha256": "b" * 64}
    _, inventory = build(reader, revisions, model, near=[capture])

    assert inventory["analysis_only"]["near_kickoff_captures"] == [capture]


def test_near_kickoff_capture_that_is_a_pinned_input_is_rejected(lake):
    reader, revisions, model = lake
    pinned = revisions["w8_v1"]["inputs"]["byplay"]["uri"]

    with pytest.raises(ValueError, match="pinned input"):
        build(reader, revisions, model, near=[{"capture_id": "c1", "uri": pinned}])


def test_quote_at_or_after_kickoff_does_not_count_even_before_the_cutoff():
    games = games_frame().iloc[[0]]  # kickoff 2026-09-05T12:00Z
    quotes = quotes_frame({1: "2026-09-05T13:00:00Z"})

    coverage = export.quote_coverage(games, quotes, "2026-09-06T00:00:00Z")

    assert coverage["fbs_vs_fbs"] == {"lined": 0, "total": 1}
    assert coverage["late_rows_excluded"] == 1


# ----------------------------------------------------------------- recovery

CUTOFF = "2026-10-13T18:00:00Z"
BEFORE, AFTER = "2026-10-12T00:00:00+00:00", "2026-10-14T00:00:00+00:00"


class FakeGit:
    """Repository history with chosen commit times and blobs."""

    def __init__(self, times=None, blobs=None) -> None:
        self.times = times or {"code": BEFORE, "early": BEFORE, "lock": BEFORE}
        self.blobs = blobs or {}

    def commit_time(self, commit):
        return self.times[commit]

    def blob_id(self, commit, path):
        raw = self.blobs.get((commit, path))
        return None if raw is None else sha(raw)

    def blob_bytes(self, commit, path):
        return self.blobs.get((commit, path))


def recovery_world(**stamps):
    """A Week 7 revision with a derived input, venues, and a schedule around the cutoff."""
    reader = StampedReader()
    games = pd.DataFrame(
        {
            "game_id": [1, 2, 3],
            "season": 2026,
            "season_type": "regular",
            "week": [6, 7, 7],
            "home_classification": "fbs",
            "away_classification": "fbs",
            "kickoff_utc": [
                "2026-10-10T20:00:00Z",
                "2026-10-13T23:00:00Z",
                "2026-10-17T20:00:00Z",
            ],
            "venue_id": [10, 11, 12],
        }
    )
    pin = lambda name, value, key=None: reader.add(  # noqa: E731
        name, value, stamps.get(key or name, EARLY)
    )
    current = pd.DataFrame(
        {
            "venue_id": [10, 11, 12],
            "name": ["A", "B", "C"],
            "city": ["x", "y", "z"],
            "constructionYear": [1900.0, 1950.0, 2000.0],
        }
    )
    older = current.drop(columns="constructionYear").assign(construction_year=None)
    inputs = {
        "schedule": pin("w7/schedule", games, "schedule"),
        "byplay": pin("w7/byplay", {"k": 1}, "byplay"),
        "observations": pin("w7/observations", {"k": 2}, "observations"),
        "venue_games": pin("w7/schedule", games, "schedule"),
        "venues": pin("w7/venues", current, "venues"),
    }
    older_ref = pin("older/venues", older, "older")
    revision = {
        "captured_at": "2026-10-14T14:00:00Z",
        "pre_week_cutoffs": {"6": "2026-10-11T12:00:00Z", "7": CUTOFF},
        "inputs": inputs,
    }
    rows = [
        export.timing_row(7, "w7_v1", name, "football_input", stamp, "b", CUTOFF)
        for name, stamp in (
            ("byplay", BEFORE),
            ("schedule", BEFORE),
            ("venue_games", BEFORE),
            ("observations", AFTER),
            ("venues", AFTER),
            ("revision_manifest", AFTER),
        )
    ]
    pins = export.PinnedReader(reader)
    return reader, revision, older_ref, rows, pins


def recover(entries, world, git=None, root=ROOT):
    reader, revision, _, rows, pins = world
    return export.apply_recovery(
        rows,
        {"entries": entries},
        {"w7_v1": revision},
        {7: {"manifest": "w7_v1"}},
        pins,
        git or FakeGit(),
        root,
    )


def state_of(rows, name):
    return next(r["state"] for r in rows if r["input"] == name)


def reproduction(world, **change):
    _, revision, *_ = world
    entry = {
        "week": 7,
        "input": "observations",
        "method": "reproduction",
        "reproduced_sha256": revision["inputs"]["observations"]["sha256"],
        "derived_from": ["byplay"],
        "code": {"commit": "code", "pre_cutoff_commit": "early", "files": ["f.py"]},
        "git_inputs": [{"commit": "lock", "path": "lock.json", "sha256": sha(b"L")}],
    }
    return entry | change


def code_git(change=None):
    blobs = {
        ("code", "f.py"): b"x",
        ("early", "f.py"): b"x",
        ("lock", "lock.json"): b"L",
    }
    return FakeGit(blobs=blobs | (change or {}))


def test_reproduced_input_with_timely_sources_and_code_is_verified_by_evidence():
    world = recovery_world()
    rows, results = recover([reproduction(world)], world, code_git())

    assert state_of(rows, "observations") == "verified_by_evidence"
    assert results[0]["result"]["status"] == "verified_by_evidence"
    # the original timing facts are untouched
    assert all(r["stamp"] for r in rows if r["input"] == "observations")


def test_reproduction_is_rejected_when_the_hash_source_code_or_inputs_do_not_hold():
    cases = {
        "hash": (reproduction(recovery_world(), reproduced_sha256="0" * 64), {}),
        "code": (reproduction(recovery_world()), {("early", "f.py"): b"changed"}),
        "lock": (reproduction(recovery_world()), {("lock", "lock.json"): b"other"}),
    }
    for entry, blobs in cases.values():
        world = recovery_world()
        rows, results = recover([entry], world, code_git(blobs))
        assert state_of(rows, "observations") == "unverified"
        assert results[0]["result"]["status"] == "rejected"

    late = recovery_world(byplay=AFTER)
    rows, _ = recover([reproduction(late)], late, code_git())
    assert state_of(rows, "observations") == "unverified"
    late_code = FakeGit(times={"code": BEFORE, "early": AFTER, "lock": BEFORE})
    world = recovery_world()
    rows, _ = recover([reproduction(world)], world, late_code)
    assert state_of(rows, "observations") == "unverified"


def venues_entry(world, **change):
    entry = {
        "week": 7,
        "input": "venues",
        "method": "earlier_version",
        "earlier": world[2],
        "renamed_columns": {},
        "unread_columns": ["constructionYear"],
        "unread_column_patterns": ["zzz_no_such_token_zzz"],
    }
    return entry | change


def test_earlier_venues_version_with_identical_rows_resolves_the_input():
    world = recovery_world(older=BEFORE)
    rows, results = recover([venues_entry(world)], world)

    assert state_of(rows, "venues") == "verified_by_evidence"
    detail = results[0]["result"]
    assert detail["venues_in_scope"] == 2
    assert "constructionYear" not in detail["compared_columns"]
    assert detail["unread_columns_not_compared"] == ["constructionYear"]


def test_earlier_venues_version_is_rejected_when_late_incomplete_or_different():
    late = recovery_world(older=AFTER)
    assert state_of(recover([venues_entry(late)], late)[0], "venues") == "unverified"

    world = recovery_world(older=BEFORE)
    reader = world[0]
    changed = pd.DataFrame(
        {"venue_id": [11], "name": ["B"], "city": ["y"], "construction_year": [None]}
    )
    partial = reader.add("older/partial", changed, BEFORE)
    for ref in (partial,):
        rows, results = recover([venues_entry(world, earlier=ref)], world)
        assert state_of(rows, "venues") == "unverified"
        assert "absent" in results[0]["result"]["reason"]

    renamed = reader.add(
        "older/renamed",
        pd.DataFrame(
            {
                "venue_id": [10, 11, 12],
                "name": ["A", "B", "other"],
                "city": ["x", "y", "z"],
                "construction_year": [None] * 3,
            }
        ),
        BEFORE,
    )
    rows, results = recover([venues_entry(world, earlier=renamed)], world)
    assert state_of(rows, "venues") == "unverified"
    assert "name" in results[0]["result"]["reason"]


def test_an_omitted_venue_column_must_not_be_read_outside_ingestion():
    world = recovery_world(older=BEFORE)
    entry = venues_entry(world, unread_column_patterns=["Path\\(__file__\\)"])
    rows, results = recover([entry], world)

    assert state_of(rows, "venues") == "unverified"
    assert "outside ingestion" in results[0]["result"]["reason"]


def exceptions_entry(week=7):
    return {
        "week": week,
        "input": "score_reconciliation_exceptions",
        "method": "ruling",
        "ruling_id": "verification_only_input",
    }


def exceptions_world(**stamps):
    world = recovery_world(**stamps)
    rows = world[3]
    rows.append(
        export.timing_row(
            7, "w7_v1", "score_reconciliation_exceptions", "football_input",
            AFTER, "git", CUTOFF,
        )
    )  # fmt: skip
    return world


def test_every_current_reader_of_the_exceptions_file_is_classified_and_none_feeds_a_forecast():
    found = export.scan_repository(export.EXCEPTIONS_TOKENS)

    assert set(found) == set(export.EXCEPTIONS_READERS)
    assert not set(export.EXCEPTIONS_READERS.values()) & export.FORECAST_CLASSES
    # the loaded exceptions reach exactly one consumer, the verification gate
    consumers = export.scan_repository([r"\.score_exceptions\b"])
    assert set(consumers) - {SCRIPT.relative_to(ROOT).as_posix()} == {
        "src/cks_picks_cfb/season/verification.py"
    }


def test_verification_only_ruling_resolves_the_exceptions_row(tmp_path):
    world = exceptions_world()
    rows, results = recover([exceptions_entry()], world)

    assert state_of(rows, "score_reconciliation_exceptions") == "verified_by_evidence"
    assert results[0]["result"]["readers"][
        "src/cks_picks_cfb/season/verification.py"
    ] == ("verification_gate")


def test_a_new_unclassified_reader_withdraws_the_ruling(tmp_path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "src").mkdir()
    (tmp_path / "scripts/new_forecast.py").write_text(
        "from pathlib import Path\nPath('conf/season/2026/score_reconciliation_exceptions.json')\n"
    )
    world = exceptions_world()
    rows, results = recover([exceptions_entry()], world, root=tmp_path)

    assert state_of(rows, "score_reconciliation_exceptions") == "unverified"
    assert "unclassified readers" in results[0]["result"]["reason"]


def test_an_unclassified_reader_inside_the_archive_package_withdraws_the_ruling(
    tmp_path,
):
    archive = tmp_path / "src/cks_picks_cfb/season/archive"
    archive.mkdir(parents=True)
    (tmp_path / "scripts").mkdir()
    (archive / "new_reader.py").write_text(
        "from pathlib import Path\nPath('conf/season/2026/score_reconciliation_exceptions.json')\n"
    )
    world = exceptions_world()
    rows, results = recover([exceptions_entry()], world, root=tmp_path)

    assert state_of(rows, "score_reconciliation_exceptions") == "unverified"
    assert "unclassified readers" in results[0]["result"]["reason"]


def manifest_entry():
    return {
        "week": 7,
        "input": "revision_manifest",
        "method": "ruling",
        "ruling_id": "pin_record_not_forecast_input",
    }


def test_manifest_stamp_is_a_provenance_record_only_when_every_pinned_input_is_proven():
    world = exceptions_world(older=AFTER)
    entries = [
        reproduction(world),
        venues_entry(world),
        exceptions_entry(),
        manifest_entry(),
    ]
    rows, results = recover(entries, world, code_git())
    assert state_of(rows, "revision_manifest") == "unverified"  # venues older is late

    world = exceptions_world()
    entries = [
        manifest_entry(),
        exceptions_entry(),
        venues_entry(world),
        reproduction(world),
    ]
    rows, results = recover(entries, world, code_git())

    assert {r["input"]: r["state"] for r in rows if r["week"] == 7} == {
        "byplay": "verified",
        "schedule": "verified",
        "venue_games": "verified",
        "observations": "verified_by_evidence",
        "venues": "verified_by_evidence",
        "revision_manifest": "verified_by_evidence",
        "score_reconciliation_exceptions": "verified_by_evidence",
    }
    window = results[-1]["result"]["allowed_cutoff_window"]
    assert window["from"] < CUTOFF.replace("Z", "+00:00") < window["before"]


def test_manifest_ruling_is_rejected_when_the_cutoff_could_change_the_games_played():
    world = exceptions_world()
    world[1]["pre_week_cutoffs"]["7"] = "2026-10-14T00:00:00Z"
    world[3][:] = [
        export.timing_row(
            7, "w7_v1", n, "football_input", BEFORE, "b", "2026-10-14T00:00:00Z"
        )
        for n in ("byplay", "schedule")
    ] + [
        export.timing_row(
            7,
            "w7_v1",
            "revision_manifest",
            "manifest",
            "2026-10-20T00:00:00+00:00",
            "b",
            "2026-10-14T00:00:00Z",
        )
    ]
    rows, results = recover([manifest_entry()], world)

    assert state_of(rows, "revision_manifest") == "unverified"
    assert "outside the window" in results[0]["result"]["reason"]


def test_evidence_without_an_unverified_row_is_rejected_not_applied():
    world = recovery_world()
    rows, results = recover([reproduction(world, input="byplay")], world, code_git())

    assert state_of(rows, "byplay") == "verified"
    assert results[0]["result"]["status"] == "rejected"


def coverage_row(week, games):
    return {
        "week": week,
        "quotes": {"fbs_vs_fbs": {"lined": 0, "total": games}},
    }


def test_weeks_are_verified_or_excluded_and_population_counts_only_verified_weeks():
    rows = [
        {"week": 3, "input": "x", "state": "unverified"},
        {"week": 7, "input": "x", "state": "verified_by_evidence"},
        {"week": 8, "input": "x", "state": "verified"},
        {"week": 9, "input": "y", "state": "unverified"},
    ]
    coverage = [
        coverage_row(3, 40),
        coverage_row(7, 59),
        coverage_row(8, 56),
        coverage_row(9, 56),
    ]
    result = export.determine_weeks(rows, coverage, [], "2026-12-20")

    assert {w["week"]: w["determination"] for w in result["weeks"]} == {
        3: "not recovered (out of scope)",
        7: "verified",
        8: "verified",
        9: "excluded",
    }
    assert result["population"]["fbs_vs_fbs_games"] == 59 + 56
    assert result["weeks"][3]["unproven_inputs"] == ["y"]


def test_inventory_with_recovery_evidence_is_identical_across_runs(lake, tmp_path):
    reader, revisions, model = lake
    revisions["w8_v1"] = manifest(reader, 8, "w8_v1", late={"byplay"})
    recovery = {
        "date": "2026-12-20",
        "entries": [
            reproduction(recovery_world(), week=8, input="byplay", derived_from=[])
            | {"reproduced_sha256": revisions["w8_v1"]["inputs"]["byplay"]["sha256"]}
        ],
    }

    def run(name):
        export_, inventory = export.build_inventory(
            {n: canonical(r) for n, r in revisions.items()},
            canonical(model),
            reader,
            {},
            [],
            recovery,
            FakeGit(
                times=dict.fromkeys(("code", "early", "lock"), EARLY),
                blobs=code_git().blobs,
            ),
        )
        return export.write_outputs(tmp_path / name, export_, inventory)

    first, second = run("a"), run("b")
    inventory = json.loads((tmp_path / "a/inventory.json").read_text())

    assert first == second and "evidence_2026-12-20.json" in first
    assert export.compare_runs(tmp_path / "a", tmp_path / "b")["identical"] is True
    assert inventory["verdict"]["affected"]["8"] == ["byplay"]  # raw verdict untouched
    assert inventory["recovery"]["determinations"][8] == [8, "verified"]
    assert inventory["recovery"]["evidence_sha256"] == first["evidence_2026-12-20.json"]


def test_without_a_recovery_file_no_evidence_is_written(lake, tmp_path):
    hashes = export.write_outputs(tmp_path, *build(*lake))

    assert not any(name.startswith("evidence_") for name in hashes)
    assert "recovery" not in json.loads((tmp_path / "inventory.json").read_text())
