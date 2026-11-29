import json

import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import game_facts as gf
from cks_picks_cfb.ratings_lab.artifacts import (
    LocalLabStore,
    ReadOnlySource,
    ResearchStorage,
    sha256,
)


def _team(team_id, school, classification, conference="Conf"):
    return {
        "id": team_id,
        "school": school,
        "classification": classification,
        "conference": conference,
    }


def _crosswalk():
    return gf.build_team_crosswalk(
        {
            2021: [
                _team(1, "Rise", "fcs"),
                _team(2, "Big", "fbs"),
                _team(3, "Lower", "iii"),
            ],
            2022: [
                _team(1, "Rise", "fbs"),
                _team(2, "Big", "fbs"),
                _team(3, "Lower", "iii"),
                _team(4, "Small", "fcs"),
            ],
        }
    )


def _game(game_id, home, away, hc, ac, *, season=2022, **extra):
    return {
        "season": season,
        "week": 2,
        "game_id": game_id,
        "season_type": "regular",
        "home_id": home,
        "away_id": away,
        "home_classification": hc,
        "away_classification": ac,
        **extra,
    }


def _population(*games):
    return gf.build_game_population(pd.DataFrame(games), _crosswalk()).set_index(
        "game_id"
    )


def test_team_classification_is_season_specific():
    xwalk = _crosswalk().set_index(["season", "team_id"])
    assert xwalk.loc[(2021, 1), "classification"] == "fcs"
    assert xwalk.loc[(2022, 1), "classification"] == "fbs"
    pop = _population(
        _game(1, 1, 2, "fcs", "fbs", season=2021),
        _game(2, 1, 2, "fbs", "fbs", season=2022),
        _game(3, 1, 4, "fbs", "fcs", season=2022),
    )
    assert list(pop.population) == ["fbs_fcs", "fbs_fbs", "fbs_fcs"]


def test_game_class_is_primary_and_crosswalk_is_fallback():
    pop = _population(_game(1, 1, 2, None, "fbs"))
    assert pop.loc[1, "population"] == "fbs_fbs"
    assert pop.loc[1, "home_classification"] == "fbs"
    assert pop.loc[1, "home_game_classification"] is None


def test_missing_team_is_quarantined():
    pop = _population(_game(1, 99, 2, "fbs", "fbs"))
    assert pop.loc[1, "population"] == "quarantined"
    assert pop.loc[1, "quarantine_reason"] == "team_missing_from_crosswalk"


def test_crosswalk_and_game_disagreement_is_quarantined():
    pop = _population(_game(1, 4, 2, "fbs", "fbs"))
    assert pop.loc[1, "quarantine_reason"] == "crosswalk_game_classification_disagree"


def test_below_fcs_opponent_is_kept_out_of_both_populations():
    pop = _population(_game(1, 2, 3, "fbs", "iii"))
    assert pop.loc[1, "population"] == "quarantined"
    assert pop.loc[1, "quarantine_reason"] == "below_fcs"


def test_unresolved_flag_is_quarantined():
    pop = _population(
        _game(1, 2, 4, "fbs", "fcs", population="unresolved"),
        _game(2, 2, 4, "fbs", "fcs", classification_unresolved=True),
    )
    assert set(pop.quarantine_reason) == {"classification_unresolved"}


def test_captured_population_disagreement_is_quarantined():
    pop = _population(
        _game(1, 2, 4, "fbs", "fcs", population="fbs_fbs"),
        _game(2, 2, 4, "fbs", "fcs", population="fbs_fcs"),
    )
    assert pop.loc[1, "quarantine_reason"] == "population_disagrees_with_captured"
    assert pop.loc[2, "population"] == "fbs_fcs"


def test_duplicate_team_id_in_pull_is_refused():
    with pytest.raises(ValueError, match="duplicate team ids"):
        gf.build_team_crosswalk({2022: [_team(1, "A", "fbs"), _team(1, "B", "fcs")]})


def test_non_development_season_pull_is_refused():
    with pytest.raises(ValueError, match="non-development"):
        gf.build_team_crosswalk({2020: [_team(1, "A", "fbs")]})


def test_postseason_and_2026_games_are_refused():
    bad = _game(1, 2, 4, "fbs", "fcs") | {"season_type": "postseason"}
    with pytest.raises(ValueError):
        gf.build_game_population(pd.DataFrame([bad]), _crosswalk())
    with pytest.raises(ValueError):
        gf.build_game_population(
            pd.DataFrame([_game(1, 2, 4, "fbs", "fcs", season=2026)]), _crosswalk()
        )


def test_summary_counts_population_and_reasons():
    pop = gf.build_game_population(
        pd.DataFrame(
            [
                _game(1, 2, 1, "fbs", "fbs"),
                _game(2, 2, 3, "fbs", "iii"),
                _game(3, 2, 4, "fbs", "fcs"),
            ]
        ),
        _crosswalk(),
    )
    assert gf.summarize_population(pop)["2022"] == {
        "games": 3,
        "population": {"fbs_fbs": 1, "fbs_fcs": 1, "quarantined": 1},
        "quarantine_reasons": {"below_fcs": 1},
    }


def _storage(tmp_path, payload: bytes):
    source = LocalLabStore(tmp_path / "source")
    key = "cfbd/teams_2022.json"
    source.create_once(key, payload)
    storage = ResearchStorage(ReadOnlySource(source), LocalLabStore(tmp_path / "out"))
    return storage, key


def test_team_pull_loads_with_matching_pin(tmp_path):
    payload = json.dumps([_team(1, "A", "fbs")]).encode()
    storage, key = _storage(tmp_path, payload)
    pulls = gf.load_team_pulls(storage, {2022: (key, sha256(payload))})
    assert pulls[2022][0]["school"] == "A"


def test_team_pull_pin_mismatch_is_refused(tmp_path):
    payload = json.dumps([_team(1, "A", "fbs")]).encode()
    storage, key = _storage(tmp_path, payload)
    with pytest.raises(ValueError, match="checksum mismatch"):
        gf.load_team_pulls(storage, {2022: (key, "0" * 64)})
