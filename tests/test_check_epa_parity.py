"""EPA migration parity: a ``resume_v1`` release against its ``resume_v2`` rebuild."""

from __future__ import annotations

import copy
import functools
import json
import re
from pathlib import Path

import pytest

from cks_picks_cfb.season import runner
from cks_picks_cfb.season.projection import build_projections
from scripts.pipeline.check_epa_parity import compare_epa_release
from scripts.pipeline.check_release_parity import load_candidate
from tests.season_fixtures import build_season
from tests.test_season_epa_input import _add_epa


def _run(output: Path) -> tuple[dict, dict]:
    """The prepared tables and run manifest of the one run under ``output``."""
    path = next(output.rglob("run-manifest.json"))
    return load_candidate(path.parent), json.loads(path.read_bytes())


@pytest.fixture(scope="module")
def releases(tmp_path_factory):
    """Real prepares of one season: base revision, then the derived EPA revision."""
    base_dir = tmp_path_factory.mktemp("base")
    candidate_dir = tmp_path_factory.mktemp("candidate")
    build_season(base_dir)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            runner,
            "build_projections",
            functools.partial(build_projections, projection_set="resume_v2"),
        )
        build_season(candidate_dir, _add_epa)
    base, base_manifest = _run(base_dir)
    candidate, manifest = _run(candidate_dir)
    assert base_manifest["release_id"] != manifest["release_id"]
    return {
        "base": base,
        "candidate": candidate,
        "base_revision_sha": base_manifest["revision_manifest_sha256"],
        "output_shas": {k: r["sha256"] for k, r in manifest["output_refs"].items()},
    }


def _compare(releases, *, candidate=None, **overrides):
    arguments = {
        key: releases[key] for key in ("base_revision_sha", "output_shas")
    } | overrides
    return compare_epa_release(
        releases["base"], candidate or releases["candidate"], **arguments
    )


def test_epa_rebuild_of_the_same_season_passes(releases):
    report = _compare(releases)

    assert report["failures"] == []
    assert report["passed"]
    assert all(report["ppa_rows_removed"].values())
    assert report["new_rows"]["team_game_epa"] > 0
    assert report["rows_compared"]["predictions"] > 0


def _change_prediction(tables):
    tables["predictions"][0]["predicted_spread"] += 1e-6


def _change_measure(tables):
    next(r for r in tables["team_season_stats"] if r["value"] is not None)["value"] += (
        1.0
    )


def _drop_rating(tables):
    tables["v5_rating_snapshots"].pop()


def _restore_ppa_columns(tables):
    tables["team_game_stats"][0]["off_epa_n"] = 3


def _change_success(tables):
    tables["team_game_stats"][0]["off_success_n"] += 1


def _empty_snapshots(tables):
    tables["team_epa_snapshots"] = []


def _miscount_publication(tables):
    counts = tables["matchup_data_publications"][0]["row_counts"]
    counts[next(iter(counts))] += 1


@pytest.mark.parametrize(
    ("fault", "message"),
    [
        (_change_prediction, "predictions .*predicted_spread"),
        (_change_measure, "team_season_stats .*value"),
        (_drop_rating, "v5_rating_snapshots .*missing"),
        (_restore_ppa_columns, "EPA columns are not NULL"),
        (_change_success, "team_game_stats .*off_success_n"),
        (_empty_snapshots, "team_epa_snapshots: candidate has no rows"),
        (_miscount_publication, "row_counts differ"),
    ],
)
def test_unexpected_difference_fails(releases, fault, message):
    candidate = copy.deepcopy(releases["candidate"])
    fault(candidate)

    report = _compare(releases, candidate=candidate)

    assert not report["passed"]
    assert any(re.search(message, f) for f in report["failures"])


def test_ppa_row_left_in_the_candidate_fails(releases):
    candidate = copy.deepcopy(releases["candidate"])
    ppa = next(
        r
        for r in releases["base"]["team_season_stats"]
        if r["metric"] == "ppa_per_play"
    )
    candidate["team_season_stats"].append(ppa)

    report = _compare(releases, candidate=candidate)

    assert "team_season_stats: candidate carries 1 PPA rows" in report["failures"]


def test_changed_measurement_outputs_fail(releases):
    shas = {**releases["output_shas"], "measurements": "0" * 64}

    report = _compare(releases, output_shas=shas)

    assert report["failures"] == [
        "measurement outputs differ from the active release's"
    ]


def test_a_non_epa_candidate_is_refused(releases):
    report = _compare(releases, candidate=releases["base"])

    assert not report["passed"]
    assert "candidate is not exactly resume_v2" in report["failures"][0]
