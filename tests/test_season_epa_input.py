"""Derived revision manifest -> season inputs -> team-game EPA -> ``resume_v2``."""

from __future__ import annotations

import functools
import json
from pathlib import Path

import pandas as pd
import pytest

from cks_picks_cfb.data.play_filters import scrimmage_play_mask
from cks_picks_cfb.epa.team_input import TeamInputError, build_epa_team_games
from cks_picks_cfb.preseason_features import canonical_team
from cks_picks_cfb.season import runner
from cks_picks_cfb.season.inputs import epa_team_games, frame
from cks_picks_cfb.season.manifest import validate_revision
from cks_picks_cfb.season.projection import build_projections
from tests.season_fixtures import MemoryReader, build_season, raw_tables
from tests.test_build_epa_candidate import Env, models  # noqa: F401 - fixture

MODEL_VERSION = "cfbfastr-ep-1.0.0-0123456789ab"


def _epa_datasets(byplay: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """``byplay_v2`` and its EPA companion for the fixture season's plays."""
    kind = byplay.play_type
    v2 = byplay.assign(
        source_play_id=[
            f"{p.game_id}{p.drive_number:02}{p.play_number:02}"
            for p in byplay.itertuples()
        ],
        drive_id=(byplay.game_id * 100 + byplay.drive_number).astype(str),
        drive_ambiguous=False,
        play_order_unresolved=False,
        play_order_reason=None,
        dropback=kind.str.startswith("Pass").astype(int),
        rush_attempt=kind.str.startswith("Rush").astype(int),
    )
    eligible = scrimmage_play_mask(v2).to_numpy(dtype=bool)
    epa = v2.ppa.astype(float).fillna(0.0) * 2
    companion = v2[["season", "game_id", "source_play_id"]].assign(
        ppa=v2.ppa.astype(float),
        ep_before=1.0,
        ep_after=1.0 + epa,
        epa=epa,
        epa_eligible=eligible,
        epa_missing_reason=None,
        epa_model_version=MODEL_VERSION,
    )
    return v2, companion


def _add_epa(tables: dict) -> None:
    tables["byplay_v2"], tables["byplay_epa"] = _epa_datasets(tables["byplay"])


def _prepared_payload(output: Path) -> tuple[dict, dict]:
    manifest = json.loads(next(output.rglob("run-manifest.json")).read_bytes())
    ref = manifest["output_refs"]["serving_projections"]
    payload = json.loads(Path(ref["uri"]).read_bytes())
    return payload, json.loads(Path(manifest["verification_uri"]).read_bytes())


@pytest.fixture(scope="module")
def season(tmp_path_factory):
    output = tmp_path_factory.mktemp("epa")
    return {**build_season(output, _add_epa), "output": output}


def test_derived_revision_loads_team_games_under_provider_names(season):
    metrics = season["inputs"].epa_team_games

    validate_revision(season["revision"])
    assert set(metrics.game_id) == {1, 2, 3, 4}
    # The ledger keys teams canonically; the chart tables use provider names.
    assert canonical_team("App State") != "App State"
    assert set(metrics.team) == set(metrics.opponent)
    assert "App State" in set(metrics.team)
    one = metrics.set_index(["game_id", "team", "role", "metric"]).loc[
        (1, "App State", "offense", "cfbfastr_epa_per_play")
    ]
    plays = season["inputs"].byplay
    mine = plays[plays.game_id.eq(1) & plays.offense.eq("App State") & plays.st.eq(0)]
    assert one.denominator == len(mine) > 0
    assert one.numerator == pytest.approx(2 * mine.ppa.sum())


def test_revision_without_epa_inputs_is_unchanged(tmp_path):
    assert build_season(tmp_path)["inputs"].epa_team_games is None


def test_prepare_of_a_derived_revision_still_builds_resume_v1_by_default(season):
    payload, report = _prepared_payload(season["output"])

    assert report["state"] == "passed"
    assert "team_adjusted_epa" in payload
    assert "team_game_epa" not in payload


def test_resume_v2_prepare_of_a_derived_revision_passes_verification(
    tmp_path, monkeypatch
):
    """The post-flip ``prepare``: the real runner and verification, set ``resume_v2``."""
    monkeypatch.setattr(
        runner,
        "build_projections",
        functools.partial(build_projections, projection_set="resume_v2"),
    )

    build_season(tmp_path, _add_epa)  # raises unless every check passes

    payload, report = _prepared_payload(tmp_path)
    assert report["state"] == "passed"
    assert report["checks"]["team_epa_reconciliation"]["passed"]
    assert len(payload["team_game_epa"]) == len(payload["team_game_stats"]) == 8
    assert payload["team_epa_snapshots"]


def _schedule_row(game_id: int, home: str, away: str, week: int = 0) -> dict:
    return {
        "season": 2026,
        "week": week,
        "game_id": game_id,
        "home_team": canonical_team(home),
        "away_team": canonical_team(away),
        "home_team_provider": home,
        "away_team_provider": away,
    }


def _pinned():
    """Game 1 of the fixture season as pinned refs and its schedule row."""
    plays = raw_tables()["byplay"]
    v2, companion = _epa_datasets(plays[plays.game_id.eq(1)].reset_index(drop=True))
    reader = MemoryReader()
    refs = {
        "byplay_v2": reader.add("byplay_v2", v2),
        "byplay_epa": reader.add("byplay_epa", companion),
    }
    games = pd.DataFrame([_schedule_row(1, "App State", "Bravo")])
    return reader, refs, games, v2, companion


@pytest.mark.parametrize("name", ["byplay_v2", "byplay_epa"])
def test_tampered_epa_ref_stops(name):
    reader, refs, games, *_ = _pinned()
    reader.objects[name] += b"changed"

    with pytest.raises(ValueError, match="checksum changed"):
        epa_team_games(reader, refs, games)


@pytest.mark.parametrize("name", ["byplay_v2", "byplay_epa"])
def test_missing_epa_object_or_pin_stops(name):
    reader, refs, games, *_ = _pinned()
    with pytest.raises(ValueError, match=f"lacks .*{name}"):
        epa_team_games(reader, {k: v for k, v in refs.items() if k != name}, games)
    del reader.objects[name]
    with pytest.raises(KeyError):
        epa_team_games(reader, refs, games)


def test_play_without_a_companion_row_stops():
    *_, games, v2, companion = _pinned()

    with pytest.raises(TeamInputError, match="differ in 1 play key"):
        build_epa_team_games(v2, companion.iloc[1:], games)


def test_play_that_maps_to_no_possession_stops():
    *_, games, v2, companion = _pinned()
    v2 = v2.copy()
    v2.loc[0, "drive_id"] = None  # the ledger cannot group this play

    with pytest.raises(ValueError, match="map to no possession"):
        build_epa_team_games(v2, companion, games)


def test_game_absent_from_byplay_v2_stops():
    *_, games, v2, companion = _pinned()
    games = pd.concat([games, games.assign(game_id=99)])

    with pytest.raises(TeamInputError, match="lacks games"):
        build_epa_team_games(v2, companion, games)


def test_games_after_week_15_are_out_of_scope():
    reader, refs, games, *_ = _pinned()
    late = pd.concat([games, games.assign(game_id=99, week=16)])

    assert set(epa_team_games(reader, refs, late).game_id) == {1}


def test_candidate_build_output_loads_through_the_pinned_refs(tmp_path, models):  # noqa: F811
    """Real engine output: ``build_epa_candidate`` refs read back by the season loader."""
    env = Env(tmp_path)
    derived = json.loads(Path(env.run(**models)["manifest"]).read_text())
    validate_revision(derived)
    refs = {k: derived["inputs"][k] for k in ("byplay_v2", "byplay_epa")}
    v2 = frame(env.sink, refs["byplay_v2"])
    home, away = sorted(set(v2.offense) | set(v2.defense))
    game_id = int(v2.game_id.iloc[0])
    completed = pd.DataFrame([_schedule_row(game_id, home, away, week=13)])

    metrics = epa_team_games(env.sink, refs, completed)

    assert len(metrics) == 2 * 2 * 5  # two teams, two roles, five metrics
    assert set(metrics.team) == {home, away}
    assert metrics.denominator.gt(0).any()
