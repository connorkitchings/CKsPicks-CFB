from copy import deepcopy

import pandas as pd
import pytest

from cks_picks_cfb.season.cfp import (
    bracket_schedule,
    build_bracket_topology,
    enrich_rest_days,
    match_quotes,
    project_games,
    validate_projection,
)

KICKOFF = "2026-12-30T23:00:00Z"
BEFORE = "2026-12-29T12:00:00Z"
AFTER = "2026-12-31T06:00:00Z"


def provider_game():
    return {
        "id": 100,
        "season": 2026,
        "season_type": "postseason",
        "home_team": "Texas",
        "away_team": "Iowa",
        "start_date": KICKOFF,
        "completed": False,
        "neutral_site": True,
        "start_time_tbd": False,
    }


def bracket():
    return {"games": [{"round": 2, "teams": ["Iowa", "Texas"], "kickoff": KICKOFF}]}


def forecast():
    return {100: {"predictedSpread": 7.0, "predictedTotal": 50.0, "forecastAt": BEFORE}}


def quote(*, reversed=False, capture=BEFORE):
    return {
        "source_event_id": "fixture-1",
        "home_team": "Iowa Hawkeyes" if reversed else "Texas Longhorns",
        "away_team": "Texas Longhorns" if reversed else "Iowa Hawkeyes",
        "kickoff_utc": KICKOFF,
        "captured_at": capture,
        "provider": "book",
        "spread": 3.5 if reversed else -3.5,
        "total": 45.5,
    }


def test_bracket_selects_only_reviewed_postseason_game():
    unrelated = {**provider_game(), "id": 200, "away_team": "Michigan"}
    regular = {**provider_game(), "id": 300, "season_type": "regular"}
    games = bracket_schedule(bracket(), [provider_game(), unrelated, regular])
    assert [g["gameId"] for g in games] == [100]


def test_official_final_score_disagreement_fails():
    official = bracket()
    official["games"][0]["scores"] = {"Texas": 21, "Iowa": 20}
    with pytest.raises(ValueError, match="official bracket"):
        bracket_schedule(
            official,
            [
                {
                    **provider_game(),
                    "completed": True,
                    "home_points": 0,
                    "away_points": 20,
                }
            ],
        )


def test_reverse_market_mapping_preserves_home_spread_and_rejects_late_quote():
    games = bracket_schedule(bracket(), [provider_game()])
    quotes = match_quotes(
        games, [quote(reversed=True), quote(reversed=True, capture=KICKOFF)]
    )
    assert len(quotes[100]) == 1
    assert quotes[100][0].spread == -3.5


def test_frozen_forecast_and_market_grade_survive_round_refresh():
    games = bracket_schedule(bracket(), [provider_game()])
    old = project_games(games, forecast(), match_quotes(games, [quote()]), as_of=BEFORE)
    assert old["games"][0]["forecastAt"] == BEFORE
    finals = [{**games[0], "homePoints": 28, "awayPoints": 21}]
    after = project_games(
        finals,
        {},
        match_quotes(games, [quote(capture=AFTER)]),
        as_of=AFTER,
        previous=old,
    )
    game = after["games"][0]
    assert game["predictedSpread"] == 7
    assert game["homeTeamSpreadLine"] == -3.5
    assert game["spreadResult"] == "win"
    assert game["totalResult"] == "win"
    validate_projection(after)


def test_missing_quote_does_not_prevent_prospective_forecast():
    games = bracket_schedule(bracket(), [provider_game()])
    out = project_games(games, forecast(), {}, as_of=BEFORE)
    assert out["games"][0]["predictedTotal"] == 50
    assert out["games"][0]["totalLine"] is None
    assert out["games"][0]["totalResult"] is None


def test_already_started_game_has_no_backfilled_forecast():
    games = bracket_schedule(bracket(), [provider_game()])
    final = [{**games[0], "homePoints": 28, "awayPoints": 21}]
    out = project_games(final, {}, {}, as_of=AFTER)
    assert out["games"][0]["forecastAt"] is None
    assert out["games"][0]["spreadResult"] is None
    tampered = deepcopy(out)
    tampered["games"][0].update(forecast()[100], forecastAt=AFTER)
    with pytest.raises(ValueError, match="provenance"):
        validate_projection(tampered)


def test_cfbd_sdk_aliases_are_normalized_for_bracket_matching():
    from cfbd.models.game import Game
    from cfbd.models.season_type import SeasonType

    from scripts.pipeline.publish_cfp import normalize_cfbd_games

    game = Game.construct(**{**provider_game(), "season_type": SeasonType.POSTSEASON})
    assert "seasonType" in game.dict(by_alias=True)
    normalized = normalize_cfbd_games([game])
    assert "season_type" in normalized[0]
    assert normalized[0]["season_type"] == "postseason"
    assert bracket_schedule(bracket(), normalized)[0]["gameId"] == 100


def test_retrospective_round_backfill_is_explicitly_flagged_and_graded():
    games = bracket_schedule(bracket(), [provider_game()])
    final = [{**games[0], "homePoints": 28, "awayPoints": 21}]
    retro_forecast = {
        100: {
            "predictedSpread": 7.0,
            "predictedTotal": 50.0,
            "forecastAt": AFTER,
            "retrospective": True,
        }
    }
    retro_quote = {**quote(capture=AFTER), "retrospective": True}
    # Without allow_retrospective, post-kickoff quote is still rejected.
    assert match_quotes(games, [retro_quote]) == {}
    quotes = match_quotes(games, [retro_quote], allow_retrospective=True)
    out = project_games(
        final,
        retro_forecast,
        quotes,
        as_of=AFTER,
        allow_retrospective=True,
    )
    game = out["games"][0]
    assert game["retrospective"] is True
    assert game["homeTeamSpreadLine"] == -3.5
    assert game["spreadResult"] == "win"
    assert game["totalResult"] == "win"
    validate_projection(out)


def test_zero_edge_grades_as_away_and_under():
    games = bracket_schedule(bracket(), [provider_game()])
    final = [{**games[0], "homePoints": 24, "awayPoints": 22}]
    # predictedSpread + homeLine = 3.5 + (-3.5) = 0 -> away (+3.5) covers 22 vs 24
    # predictedTotal == totalLine = 45.5 -> under 45.5 loses when total is 46
    zero_edge_forecast = {
        100: {"predictedSpread": 3.5, "predictedTotal": 45.5, "forecastAt": BEFORE}
    }
    out = project_games(
        final, zero_edge_forecast, match_quotes(games, [quote()]), as_of=AFTER
    )
    assert out["games"][0]["spreadResult"] == "win"
    assert out["games"][0]["totalResult"] == "loss"


def test_bracket_metadata_rest_days_and_topology_preserve_frozen_forecasts():
    rich_bracket = {
        "seeds": {"Texas": 5, "Iowa": 11},
        "bracketSlots": [
            {
                "id": "qf-1",
                "round": 2,
                "bowlName": "Test Bowl",
                "location": "Dallas, TX",
                "startDate": KICKOFF,
                "feedsInto": "sf-1",
                "feedsSide": "home",
                "byeTeam": "Texas",
            },
            {
                "id": "sf-1",
                "round": 3,
                "bowlName": "Semifinal Bowl",
                "location": "Miami, FL",
                "startDate": "2027-01-15T00:30:00Z",
                "feedsInto": None,
                "feedsSide": None,
            },
        ],
        "games": [
            {
                "slotId": "qf-1",
                "round": 2,
                "teams": ["Iowa", "Texas"],
                "kickoff": KICKOFF,
                "bowlName": "Test Bowl",
                "location": "Dallas, TX",
            }
        ],
    }
    games = bracket_schedule(
        rich_bracket, [{**provider_game(), "venue": "AT&T Stadium"}]
    )
    reg = pd.DataFrame(
        [
            {
                "week": 14,
                "home_team": "Texas",
                "away_team": "Georgia",
                "kickoff_utc": "2026-12-05T21:00:00Z",
            },
            {
                "week": 14,
                "home_team": "Iowa",
                "away_team": "Nebraska",
                "kickoff_utc": "2026-12-19T17:00:00Z",
            },
        ]
    )
    enriched = enrich_rest_days(games, reg)
    assert enriched[0]["homeSeed"] == 5
    assert enriched[0]["awaySeed"] == 11
    assert enriched[0]["homeBye"] is True
    assert enriched[0]["awayBye"] is False
    assert enriched[0]["homeRestDays"] == 25
    assert enriched[0]["awayRestDays"] == 11
    assert enriched[0]["venue"] == "AT&T Stadium"
    topo = build_bracket_topology(rich_bracket, enriched)
    assert topo is not None
    assert topo["slots"][0]["gameId"] == 100
    old = project_games(
        bracket_schedule(bracket(), [provider_game()]),
        forecast(),
        match_quotes(games, [quote()]),
        as_of=BEFORE,
    )
    refreshed = project_games(
        enriched, {}, {}, as_of=BEFORE, previous=old, bracket_topology=topo
    )
    assert (
        refreshed["games"][0]["predictedSpread"] == old["games"][0]["predictedSpread"]
    )
    assert refreshed["games"][0]["homeTeamSpreadLine"] == -3.5
    assert refreshed["bracket"]["slots"][0]["gameId"] == 100
    validate_projection(refreshed)
