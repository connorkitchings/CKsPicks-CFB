"""Behaviour tests for the pure coverage-inventory logic (Step 1.4)."""

from __future__ import annotations

import copy
import json

import pytest

from cks_picks_cfb.season.archive import coverage as cov
from cks_picks_cfb.season.archive.coverage import (
    Category,
    SourceInspection,
)
from cks_picks_cfb.season.archive.coverage import (
    EvidenceStatus as S,
)
from cks_picks_cfb.season.archive.errors import ArchiveValidationError
from tests.coverage_fixtures import (
    G_ALIAS,
    G_FCS,
    G_FLIPPED,
    G_HIST_FBS,
    G_HIST_FCS,
    G_MOVED,
    G_NEUTRAL_FCS,
    G_ORPHAN,
    G_PLAIN,
    D,
    K,
    build_world,
    digest,
    forecast,
    make_entry,
    market,
    schedule_row,
)


@pytest.fixture
def world():
    return build_world()


def attach(world, extra_entries=(), inspections=None):
    universe = cov.build_game_universe(world.schedule_versions)
    return cov.attach_evidence(
        universe,
        [*world.entries, *extra_entries],
        world.inspections if inspections is None else inspections,
    )


def derive(world, **kw):
    return cov.derive_all(attach(world, **kw), world.applicable)


def conflicts_of(world, kind, **kw):
    attached = attach(world, **kw)
    found, _ = cov.find_conflicts(
        attached, derivations=cov.derive_all(attached, world.applicable)
    )
    return {
        (c["season"], c["game_id"]): c["reasons"] for c in found if c["kind"] == kind
    }


# ------------------------------------------------------------------ universe


def test_universe_has_one_identity_per_game_with_population(world):
    universe = cov.build_game_universe(world.schedule_versions)
    assert len(universe.games) == 8
    assert universe.games[G_NEUTRAL_FCS].population == "fbs_fcs"
    assert universe.games[G_NEUTRAL_FCS].neutral_site is True
    assert universe.games[G_PLAIN].population == "fbs_fbs"
    assert not universe.conflicts


def test_week_move_is_tracked_and_identity_uses_latest_version(world):
    game = cov.build_game_universe(world.schedule_versions).games[G_MOVED]
    assert [r.week for r in game.schedule_revisions] == [3, 4, 4]
    assert game.week == 4


def test_home_away_flip_is_a_revision_orientation(world):
    game = cov.build_game_universe(world.schedule_versions).games[G_FLIPPED]
    assert [r.orientation for r in game.schedule_revisions] == [
        "as_identity",
        "flipped",
        "as_identity",
    ]


def test_alias_rename_is_not_a_flip(world):
    game = cov.build_game_universe(world.schedule_versions).games[G_ALIAS]
    assert [r.orientation for r in game.schedule_revisions] == ["as_identity"] * 3
    assert [r.alias_renamed for r in game.schedule_revisions] == [True, False, False]
    assert game.home_team == "UMass"


def test_stable_team_ids_prefer_provider_ids_over_names():
    rows = [schedule_row((2026, 1), 1, "Alpha", "Bravo", home_id=11, away_id=22.0)]
    game = cov.build_game_universe([cov.ScheduleVersion("v", rows)]).games[(2026, 1)]
    assert (game.home_team_id, game.away_team_id) == ("11", "22")


def test_duplicate_within_a_version_is_a_conflict_not_a_second_identity():
    row = schedule_row((2026, 1), 1, "Alpha", "Bravo")
    universe = cov.build_game_universe([cov.ScheduleVersion("v", [row, row])])
    assert len(universe.games) == 1
    assert universe.conflicts[0]["kind"] == "duplicate_identity"


# ------------------------------------------------------------------ entries


def test_entry_validation_rules():
    with pytest.raises(ArchiveValidationError):
        make_entry(G_MOVED, status=S.MISSING, absence_evidence=None)
    with pytest.raises(ArchiveValidationError):
        make_entry(G_MOVED, status=S.NOT_VERIFIED, reason=None)
    with pytest.raises(ArchiveValidationError):
        make_entry(G_MOVED, status=S.NOT_APPLICABLE, reason=None)
    with pytest.raises(ArchiveValidationError):
        make_entry(G_MOVED, status=S.VERIFIED_EQUIVALENT_COPY, digest_verified=False)
    with pytest.raises(ArchiveValidationError):
        SourceInspection("s", Category.MARKET, frozenset({2026}), False, D.LAKE)


def test_phase_f_tiers_map_to_statuses():
    assert (
        cov.status_for_phase_f_tier("tier1_direct_production_rows")
        is S.ORIGINAL_PUBLISHED
    )
    assert (
        cov.status_for_phase_f_tier("tier2_digest_verified_equivalent")
        is S.VERIFIED_EQUIVALENT_COPY
    )
    assert (
        cov.status_for_phase_f_tier("tier3_reconstructed_verified") is S.RECONSTRUCTED
    )
    with pytest.raises(ArchiveValidationError):
        cov.status_for_phase_f_tier("unresolved")


def test_orphan_evidence_is_excluded_and_counted(world):
    attached = attach(world)
    assert [e.key for e in attached.orphans] == [G_ORPHAN]
    assert G_ORPHAN not in attached.entries
    doc = cov.build_inventory(
        world.schedule_versions, world.entries, world.inspections, world.applicable
    )
    assert doc["orphan_evidence"]["count"] == 1
    assert len(doc["games"]) == 8


def test_multiple_releases_are_kept_as_separate_entries(world):
    attached = attach(world)
    forecasts = [e for e in attached.entries[G_MOVED] if e.kind is K.FORECAST]
    assert {e.release_id or e.run_id for e in forecasts} == {
        "rel-a",
        "rel-b",
        "legacy-run",
    }


# ------------------------------------------------------- derivation semantics


def test_summary_precedence_picks_best_status(world):
    d = derive(world)
    assert d[G_MOVED].summary[Category.FORECAST] is S.ORIGINAL_PUBLISHED
    assert d[G_PLAIN].summary[Category.FORECAST] is S.RECONSTRUCTED
    assert d[G_MOVED].summary[Category.IDENTITY] is S.RAW_INPUTS_ONLY


def test_global_missing_needs_every_applicable_source_complete(world):
    d = derive(world)
    # lake is the only applicable market/result source and was completely inspected.
    assert d[G_FCS].summary[Category.MARKET] is S.MISSING
    assert d[G_FLIPPED].summary[Category.RESULT_AND_GRADING] is S.MISSING
    # forecast has three applicable sources; neon_legacy was not completely inspected.
    assert d[G_FCS].summary[Category.FORECAST] is S.NOT_VERIFIED
    assert "neon_legacy" in d[G_FCS].explanations[Category.FORECAST]
    assert "release_archive" not in d[G_FCS].explanations[Category.FORECAST]


def test_per_source_absence_alone_never_becomes_global_missing(world):
    only_one = [i for i in world.inspections if i.source_id == "release_archive"]
    d = cov.derive_all(attach(world, inspections=only_one), world.applicable)
    status = d[G_NEUTRAL_FCS].summary[Category.FORECAST]
    assert status is S.NOT_VERIFIED
    why = d[G_NEUTRAL_FCS].explanations[Category.FORECAST]
    assert "neon_release" in why and "neon_legacy" in why
    # the one complete source is still recorded as a per-source absence
    assert d[G_NEUTRAL_FCS].absent_sources[Category.FORECAST] == ("release_archive",)


def test_completing_the_last_source_yields_global_missing(world):
    done = [
        *world.inspections,
        SourceInspection(
            "neon_legacy", Category.FORECAST, frozenset({2026}), True, D.NEON_ONLY
        ),
    ]
    d = cov.derive_all(attach(world, inspections=done), world.applicable)
    assert d[G_NEUTRAL_FCS].summary[Category.FORECAST] is S.MISSING
    assert d[G_NEUTRAL_FCS].absent_sources[Category.FORECAST] == (
        "neon_legacy",
        "neon_release",
        "release_archive",
    )


def test_explicit_not_verified_entry_beats_missing(world):
    held = make_entry(
        G_FCS,
        K.FORECAST,
        S.NOT_VERIFIED,
        source_id="held_key",
        release_id="rel-held",
        reason="existence_check_only",
    )
    d = derive(world, extra_entries=[held])
    assert d[G_FCS].summary[Category.FORECAST] is S.NOT_VERIFIED


def test_historical_forecast_is_not_applicable_unless_reconstruction_exists(world):
    d = derive(world)
    assert d[G_HIST_FCS].summary[Category.FORECAST] is S.NOT_APPLICABLE
    assert d[G_HIST_FBS].summary[Category.FORECAST] is S.RECONSTRUCTED
    assert d[G_HIST_FCS].explanations[Category.FORECAST]


def test_class_flags_are_independent(world):
    d = derive(world)
    moved, flipped, hist = d[G_MOVED], d[G_FLIPPED], d[G_HIST_FBS]
    assert (
        moved.publication_evidence,
        moved.pit_reconstruction_capability,
        moved.prospective_freeze,
    ) == (True, True, True)
    assert (
        flipped.publication_evidence,
        flipped.pit_reconstruction_capability,
        flipped.prospective_freeze,
    ) == (True, False, False)
    assert not (hist.publication_evidence or hist.prospective_freeze)


def test_pit_capability_requires_every_pinned_artifact_verified(world):
    unverified = make_entry(
        G_MOVED,
        K.SOURCE,
        S.RAW_INPUTS_ONLY,
        artifact_role="model_digest",
        digest_verified=False,
        label="extra-model",
    )
    assert derive(world)[G_MOVED].pit_reconstruction_capability
    assert not derive(world, extra_entries=[unverified])[
        G_MOVED
    ].pit_reconstruction_capability


# ------------------------------------------------------------------ conflicts


def test_same_key_different_prediction_digest_is_a_divergent_forecast(world):
    assert set(conflicts_of(world, "divergent_forecast")) == {G_ALIAS}


def test_same_prediction_digest_with_different_row_digest_is_not_a_conflict(world):
    moved = [
        e for e in attach(world).entries[G_MOVED] if e.release_id in ("rel-a", "rel-b")
    ]
    assert moved[0].sha256 != moved[1].sha256
    assert G_MOVED not in conflicts_of(world, "divergent_forecast")


@pytest.mark.parametrize(
    ("override", "reason"),
    [
        ({"model_id": "v7"}, "model_version"),
        ({"cutoff_at": "2026-09-02T00:00:00+00:00"}, "forecast_cutoff"),
        ({"market_snapshot_id": "snap-2"}, "market_snapshot"),
        ({"orientation": "flipped"}, "administrative_orientation"),
    ],
)
def test_differences_across_keys_are_legitimate_not_conflicts(world, override, reason):
    other = forecast(G_PLAIN, "rel-x", pd_label="different", **override)
    base = forecast(G_PLAIN, "rel-y", pd_label="plain-base")
    attached = attach(world, extra_entries=[base, other])
    found, legit = cov.find_conflicts(attached)
    assert not [
        c
        for c in found
        if c["kind"] == "divergent_forecast" and c["game_id"] == G_PLAIN[1]
    ]
    plain = [d for d in legit if (d["season"], d["game_id"]) == G_PLAIN]
    assert plain and reason in plain[0]["reasons"]


def test_legacy_run_with_other_model_is_recorded_as_legitimate_difference(world):
    _, legit = cov.find_conflicts(attach(world))
    assert {"season": 2026, "game_id": 1, "reasons": ["model_version"]} in legit


def test_duplicate_record_same_source_and_release(world):
    twin = forecast(G_MOVED, "rel-a", pd_label="moved-v6", label="twin")
    assert set(conflicts_of(world, "duplicate_record", extra_entries=[twin])) == {
        G_MOVED
    }
    assert not conflicts_of(world, "duplicate_record")


def test_orientation_flips_come_from_schedule_and_entries(world):
    assert conflicts_of(world, "orientation_flip") == {
        G_FLIPPED: ["entry_orientation_flip", "schedule_revision_flip"]
    }


def test_no_forecast_any_source_only_in_forecast_scope(world):
    assert set(conflicts_of(world, "no_forecast_any_source")) == {G_NEUTRAL_FCS, G_FCS}


def test_incomplete_market_is_reported_per_target(world):
    found = conflicts_of(world, "incomplete_market")
    assert found[G_FLIPPED] == ["target_total"]
    assert found[G_HIST_FCS] == ["target_total"]
    assert found[G_PLAIN] == ["target_spread", "target_total"]
    assert G_MOVED not in found and G_NEUTRAL_FCS not in found


def test_single_location_flags_fragile_only_storage(world):
    found = conflicts_of(world, "single_location")
    assert G_PLAIN in found and G_HIST_FBS in found
    assert G_MOVED not in found  # also in a locked archive


# ------------------------------------------------------------------- matrices


def build_matrices(world):
    attached = attach(world)
    derivations = cov.derive_all(attached, world.applicable)
    return attached, cov.build_matrices(attached, derivations)


def cell(matrix, category, group=None):
    return next(
        c
        for c in matrix["cells"]
        if c["category"] == category and (group is None or c["group"] == group)
    )


def test_season_week_matrix_counts_each_game_once_per_category(world):
    _, matrices = build_matrices(world)
    sw = matrices["all"]["season_week_category"]
    assert sw["counting"] == "unique_games"
    for category in Category:
        cells = [c for c in sw["cells"] if c["category"] == category]
        assert sum(c["universe_total"] for c in cells) == 8
        assert all(sum(c["counts"].values()) == c["universe_total"] for c in cells)


def test_model_matrix_overlaps_and_does_not_hide_lower_evidence(world):
    _, matrices = build_matrices(world)
    mm = matrices["all"]["model_version_category"]
    assert mm["counting"] == "overlapping_groups"
    v6, v5, none = (cell(mm, "forecast", g) for g in ("v6", "v5", "none"))
    assert (v6["group_total"], v5["group_total"], none["group_total"]) == (4, 2, 3)
    # G_MOVED is ORIGINAL_PUBLISHED in v6 and still counted RECONSTRUCTED in v5.
    assert v5["counts"]["RECONSTRUCTED"] == 2
    overlap = mm["overlap"]["forecast"]
    assert overlap == {
        "sum_of_group_totals": 9,
        "unique_games": 8,
        "union_games": 8,
        "extra_memberships": 1,
        "multi_group_games": 1,
    }


def test_storage_matrix_overlap_is_reported(world):
    _, matrices = build_matrices(world)
    sm = matrices["all"]["storage_category"]
    assert cell(sm, "forecast", "locked_archive")["group_total"] == 3
    assert cell(sm, "forecast", "neon_only")["group_total"] == 2
    overlap = sm["overlap"]["forecast"]
    assert overlap["sum_of_group_totals"] > overlap["unique_games"]
    assert overlap["multi_group_games"] == 2


def test_games_without_entries_land_in_group_none_with_derived_status(world):
    _, matrices = build_matrices(world)
    none = cell(matrices["all"]["model_version_category"], "forecast", "none")
    assert none["counts"]["NOT_VERIFIED"] == 2 and none["counts"]["NOT_APPLICABLE"] == 1


def test_populations_are_separate_and_each_reconciles(world):
    attached, matrices = build_matrices(world)
    assert set(matrices) == {"all", "fbs_fbs", "fbs_fcs"}
    totals = {s: m["season_week_category"]["unique_games"] for s, m in matrices.items()}
    assert totals == {"all": 8, "fbs_fbs": 5, "fbs_fcs": 3}
    cov.reconcile_matrices(matrices, totals)


def test_reconcile_fails_when_a_cell_is_corrupted(world):
    _, matrices = build_matrices(world)
    totals = {s: m["season_week_category"]["unique_games"] for s, m in matrices.items()}
    bad = copy.deepcopy(matrices)
    bad["fbs_fcs"]["season_week_category"]["cells"][0]["counts"]["MISSING"] += 1
    with pytest.raises(cov.CoverageReconciliationError):
        cov.reconcile_matrices(bad, totals)
    bad = copy.deepcopy(matrices)
    bad["all"]["storage_category"]["overlap"]["forecast"]["union_games"] -= 1
    with pytest.raises(cov.CoverageReconciliationError):
        cov.reconcile_matrices(bad, totals)
    bad = copy.deepcopy(matrices)
    bad["all"]["model_version_category"]["cells"][0]["group_total"] += 1
    with pytest.raises(cov.CoverageReconciliationError):
        cov.reconcile_matrices(bad, totals)


# ----------------------------------------------------------- outcome-blind guards


def test_forbidden_read_on_outcome_column_and_source():
    with pytest.raises(cov.ForbiddenReadError):
        cov.assert_projectable(["game_id", "home_points"])
    with pytest.raises(cov.ForbiddenReadError):
        cov.assert_value_readable("grades.parquet")
    cov.assert_projectable(["game_id", "result_present"])


@pytest.mark.parametrize(
    "payload",
    [
        {"nested": [{"home_points": 1}]},
        {"note": "31-24"},
        {"note": "went 10-2"},
        {"note": "a win"},
        {"note": "Loss"},
        {"note": "push"},
        {"note": "record 7-3-1"},
        {"note": "rmse"},
        {"list": ["Brier score"]},
        {"mae": 1},
    ],
)
def test_outcome_blind_scanner_rejects_outcomes(payload):
    with pytest.raises(cov.OutcomeBlindError):
        cov.assert_outcome_blind_json(json.dumps(payload))


def test_outcome_blind_scanner_allows_presence_flag_names():
    cov.assert_outcome_blind_json(
        json.dumps(
            {
                "result_present": True,
                "grade_present": False,
                "category": "result_and_grading",
                "kickoff": "2026-09-13T23:00:00+00:00",
                "release_id": "release-2026-12-13",
            }
        )
    )


def test_diagnostics_never_echo_input():
    sentinel = "SENTINEL-4f9a"
    for payload in ({sentinel: 1, "home_points": sentinel}, {"v": f"{sentinel} 31-24"}):
        with pytest.raises(cov.OutcomeBlindError) as err:
            cov.assert_outcome_blind_json(json.dumps(payload))
        assert sentinel not in str(err.value)
    with pytest.raises(cov.ForbiddenReadError) as err:
        cov.assert_projectable([sentinel, "profit_units"])
    assert sentinel not in str(err.value)


def test_scanner_also_runs_the_sanitized_inventory_check():
    with pytest.raises(ArchiveValidationError):
        cov.assert_outcome_blind_json(json.dumps({"locator": "/Users/someone/x"}))


def test_leaked_score_in_an_entry_fails_the_whole_build(world):
    leaky = forecast(G_PLAIN, "rel-leak", pd_label="leak", reason="31-24")
    with pytest.raises(cov.OutcomeBlindError):
        cov.build_inventory(
            world.schedule_versions, [leaky], world.inspections, world.applicable
        )


# ------------------------------------------------------------------- document


def build_doc(world):
    return cov.build_inventory(
        world.schedule_versions,
        world.entries,
        world.inspections,
        world.applicable,
        source_digests={"export_manifest": digest("manifest")},
    )


def test_clean_document_passes_scanner_and_is_deterministic(world):
    doc = build_doc(world)
    text = cov.canonical_json(doc)
    cov.assert_outcome_blind_json(text)
    assert text == cov.canonical_json(build_doc(build_world()))
    assert doc["schema"] == "game_coverage_inventory_v1"
    assert doc["universe_totals"] == {"all": 8, "fbs_fbs": 5, "fbs_fcs": 3}


def test_document_records_arrays_summaries_flags_and_revisions(world):
    games = {
        (g["identity"]["season"], g["identity"]["game_id"]): g
        for g in build_doc(world)["games"]
    }
    moved = games[G_MOVED]
    assert len(moved["forecasts"]) == 3 and len(moved["markets"]) == 2
    assert moved["results"][0]["result_present"] is True
    assert moved["grades"][0]["grade_present"] is True
    assert moved["category_summary"]["forecast"] == "ORIGINAL_PUBLISHED"
    assert moved["publication_evidence"] and moved["prospective_freeze"]
    assert len(moved["identity"]["schedule_revisions"]) == 3
    assert "forecast" in games[G_FCS]["category_explanations"]
    assert games[G_FCS]["source_absence"]["market"] == ["lake"]


def test_document_lists_conflicts_differences_absence_and_inspections(world):
    doc = build_doc(world)
    kinds = {c["kind"] for c in doc["conflicts"]}
    assert {"divergent_forecast", "orientation_flip", "incomplete_market"} <= kinds
    assert doc["legitimate_differences"]
    assert any(
        a["source_id"] == "lake" and a["category"] == "market"
        for a in doc["source_absence"]
    )
    assert any(not i["complete"] for i in doc["inspections"])
    assert doc["source_digests"] == {"export_manifest": digest("manifest")}


def test_invalid_source_digest_is_rejected(world):
    with pytest.raises(ArchiveValidationError):
        cov.build_inventory(
            world.schedule_versions,
            [],
            [],
            world.applicable,
            source_digests={"x": "nope"},
        )


def test_markdown_report_is_count_only_and_scanned(world):
    text = cov.render_report_markdown(build_doc(world))
    assert "season_week_category" in text and "Orphan evidence entries: 1" in text
    cov.assert_outcome_blind_text(text)


def test_build_matrices_market_cells_for_historical_season(world):
    # a game in a historical week keeps its own season/week cell
    sw = build_matrices(world)[1]["all"]["season_week_category"]
    assert any(c["season"] == 2025 and c["week"] == 4 for c in sw["cells"])
    assert market(G_HIST_FCS, "spread").market_target == "spread"
