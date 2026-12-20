"""Isolated 2026 CFP projection, using the final regular-season V5 state."""

from __future__ import annotations

import math
from collections import Counter

import pandas as pd

from cks_picks_cfb.data.lake import MarketQuote, select_market_snapshot
from cks_picks_cfb.data.the_odds_api import match_odds_events_to_schedule
from cks_picks_cfb.forecast.live import (
    DEVELOPMENT_SEASONS,
    apply_exported_bridge,
    build_live_application_frame,
)
from cks_picks_cfb.forecast.offsets import build_offsets
from cks_picks_cfb.models.market_grading import pick_direction
from cks_picks_cfb.preseason_features import canonical_team
from cks_picks_cfb.ratings.possession_intended_update import IntendedUpdate
from cks_picks_cfb.season.inputs import SeasonInputs
from cks_picks_cfb.season.manifest import canonical, sha, utc

ROUND_CAPACITY = {1: 4, 2: 4, 3: 2, 4: 1}


def bracket_schedule(bracket: dict, provider_rows: list[dict]) -> list[dict]:
    """Match only explicitly confirmed official pairings to CFBD game identities."""
    if not bracket["games"]:
        raise ValueError("CFP bracket is empty")
    seeds = {
        canonical_team(team): int(seed)
        for team, seed in bracket.get("seeds", {}).items()
    }
    bye_teams = {
        canonical_team(slot["byeTeam"])
        for slot in bracket.get("bracketSlots", [])
        if slot.get("byeTeam")
    }
    games = []
    for slot in bracket["games"]:
        round_number = slot["round"]
        teams = {canonical_team(team) for team in slot["teams"]}
        if round_number not in ROUND_CAPACITY or len(teams) != 2 or None in teams:
            raise ValueError("invalid CFP bracket slot")
        kickoff = utc(slot["kickoff"])
        candidates = [
            game
            for game in provider_rows
            if game["season"] == 2026
            and str(game["season_type"]).lower() == "postseason"
            and {canonical_team(game["home_team"]), canonical_team(game["away_team"])}
            == teams
            and abs(utc(game["start_date"]) - kickoff) <= pd.Timedelta(minutes=15)
        ]
        if len(candidates) != 1:
            raise ValueError(f"CFP bracket slot must match one CFBD game: {slot}")
        game = candidates[0]
        if game.get("start_time_tbd"):
            raise ValueError(f"CFP kickoff is unconfirmed: {slot}")
        completed = game.get("completed") is True
        if "scores" in slot:
            expected = {
                canonical_team(team): score for team, score in slot["scores"].items()
            }
            actual = {
                canonical_team(game["home_team"]): game.get("home_points"),
                canonical_team(game["away_team"]): game.get("away_points"),
            }
            if not completed or actual != expected:
                raise ValueError(
                    f"CFP final disagrees with the official bracket: {slot}"
                )
        home_team = canonical_team(game["home_team"])
        away_team = canonical_team(game["away_team"])
        entry: dict = {
            "gameId": int(game["id"]),
            "round": round_number,
            "startDate": utc(game["start_date"]).isoformat(),
            "homeTeam": home_team,
            "awayTeam": away_team,
            "neutralSite": game.get("neutral_site"),
            "homePoints": game.get("home_points") if completed else None,
            "awayPoints": game.get("away_points") if completed else None,
        }
        if slot.get("slotId"):
            entry["slotId"] = slot["slotId"]
        if slot.get("bowlName"):
            entry["bowlName"] = slot["bowlName"]
        if slot.get("location"):
            entry["location"] = slot["location"]
        if game.get("venue"):
            entry["venue"] = str(game["venue"])
        if home_team in seeds:
            entry["homeSeed"] = seeds[home_team]
        if away_team in seeds:
            entry["awaySeed"] = seeds[away_team]
        if bye_teams:
            entry["homeBye"] = round_number == 2 and home_team in bye_teams
            entry["awayBye"] = round_number == 2 and away_team in bye_teams
        games.append(entry)
    if len({g["gameId"] for g in games}) != len(games):
        raise ValueError("duplicate CFP game identity")
    if any(
        count > ROUND_CAPACITY[round_number]
        for round_number, count in Counter(g["round"] for g in games).items()
    ):
        raise ValueError("too many games for CFP round")
    return sorted(
        games, key=lambda game: (game["round"], game["startDate"], game["gameId"])
    )


def enrich_rest_days(
    games: list[dict], regular_schedule: pd.DataFrame | None
) -> list[dict]:
    """Compute verified integer days of rest since each team's prior game."""
    team_dates: dict[str, list[pd.Timestamp]] = {}
    if regular_schedule is not None and not regular_schedule.empty:
        sched = regular_schedule[regular_schedule["week"].le(15)]
        for row in sched.itertuples(index=False):
            kickoff = utc(row.kickoff_utc)
            for team in (canonical_team(row.home_team), canonical_team(row.away_team)):
                if team:
                    team_dates.setdefault(team, []).append(kickoff)
    for g in games:
        kickoff = utc(g["startDate"])
        for team in (g["homeTeam"], g["awayTeam"]):
            team_dates.setdefault(team, []).append(kickoff)
    enriched = []
    for g in games:
        item = dict(g)
        kickoff = utc(g["startDate"])
        for key, team in (
            ("homeRestDays", g["homeTeam"]),
            ("awayRestDays", g["awayTeam"]),
        ):
            prior = [dt for dt in team_dates.get(team, []) if dt < kickoff]
            if prior:
                latest = max(prior)
                item[key] = int(round((kickoff - latest).total_seconds() / 86400))
            else:
                item[key] = None
        enriched.append(item)
    return enriched


def build_bracket_topology(bracket: dict, games: list[dict]) -> dict | None:
    """Build canonical 11-slot bracket graph linked to confirmed game IDs."""
    raw_slots = bracket.get("bracketSlots")
    if not raw_slots:
        return None
    game_by_slot = {g["slotId"]: g["gameId"] for g in games if g.get("slotId")}
    seeds = {
        canonical_team(team): int(seed)
        for team, seed in bracket.get("seeds", {}).items()
    }
    slots = []
    for raw in raw_slots:
        slot = {
            "id": raw["id"],
            "round": int(raw["round"]),
            "bowlName": raw["bowlName"],
            "location": raw.get("location"),
            "venue": raw.get("venue"),
            "startDate": utc(raw["startDate"]).isoformat(),
            "feedsInto": raw.get("feedsInto"),
            "feedsSide": raw.get("feedsSide"),
            "byeTeam": canonical_team(raw["byeTeam"]) if raw.get("byeTeam") else None,
            "gameId": game_by_slot.get(raw["id"]),
        }
        slots.append(slot)
    return {"seeds": seeds, "slots": slots}


def forecast_games(
    inputs: SeasonInputs,
    revision: dict,
    games: list[dict],
    *,
    as_of: str,
    model_sha: str,
    revision_sha: str,
    retrospective: bool = False,
) -> dict[int, dict]:
    """Extend only the forecast target population; ratings and offsets freeze at Week 15."""
    cutoff = utc(as_of)
    pending = (
        list(games)
        if retrospective
        else [g for g in games if utc(g["startDate"]) > cutoff]
    )
    if not pending:
        return {}
    schedule = inputs.schedule[inputs.schedule.week.le(15)].copy()
    engine = IntendedUpdate(
        schedule=schedule,
        observations=inputs.observations,
        priors=inputs.priors[
            inputs.priors.team.isin(set(schedule.home_team) | set(schedule.away_team))
        ],
        historical_terminal=inputs.terminal,
    )
    rating_cutoff = revision.get("post_week_cutoffs", {}).get(
        "15", revision["pre_week_cutoffs"]["16"]
    )
    state = engine.current(post_week=15, cutoff_utc=rating_cutoff).team_states.assign(
        game_id=0
    )
    completed = schedule.assign(
        schedule_completed=True,
        outcome_valid=True,
        forecast_eligible=True,
        measurement_usable=True,
    )
    target = pd.DataFrame(
        [
            {
                "season": 2026,
                "week": 15 + g["round"],
                "game_id": g["gameId"],
                "home_team": g["homeTeam"],
                "away_team": g["awayTeam"],
                "kickoff_utc": utc(g["startDate"]),
            }
            for g in pending
        ]
    )
    population = pd.concat(
        [
            inputs.historical_population,
            completed,
            target.assign(
                schedule_completed=False,
                outcome_valid=False,
                forecast_eligible=True,
                measurement_usable=False,
            ),
        ],
        ignore_index=True,
    )
    events = inputs.events[inputs.events.game_id.isin(completed.game_id)].copy()
    if "admission" in inputs.historical_events.columns:
        if "admission" not in events:
            events["admission"] = "baseline_unchanged"
        else:
            events["admission"] = events["admission"].fillna("baseline_unchanged")
    else:
        events = events.drop(columns=["admission"], errors="ignore")
    offsets = build_offsets(
        population,
        pd.concat([inputs.historical_events, events], ignore_index=True),
        development_seasons=DEVELOPMENT_SEASONS + (2026,),
        equivalent_games=4,
    ).offsets
    frame_as_of = str(rating_cutoff) if retrospective else as_of
    frame, refs = build_live_application_frame(
        target, completed, state, offsets, as_of=frame_as_of
    )
    predictions = apply_exported_bridge(
        inputs.bridge,
        frame,
        run_id=f"cfp-{sha(canonical([as_of, model_sha, revision_sha]))[:24]}",
        model_ref=f"model:{model_sha}",
        source_ref=f"revision:{revision_sha}",
        state_refs=refs,
    ).predictions
    kickoffs = {g["gameId"]: utc(g["startDate"]) for g in pending}
    result = {}
    for game_id, group in predictions.groupby("game_id"):
        gid = int(game_id)
        entry = {
            "predictedSpread": float(
                group.loc[group.target.eq("margin"), "mean"].iloc[0]
            ),
            "predictedTotal": float(
                group.loc[group.target.eq("total"), "mean"].iloc[0]
            ),
            "forecastAt": as_of,
        }
        if retrospective and kickoffs[gid] <= cutoff:
            entry["retrospective"] = True
        result[gid] = entry
    return result


def match_quotes(
    games: list[dict],
    records: list[dict],
    *,
    allow_retrospective: bool = False,
) -> dict[int, list[MarketQuote]]:
    """Skip unrelated board events, and never use observations at or after kickoff."""
    if not records:
        return {}
    schedule = pd.DataFrame(
        [
            {
                "game_id": g["gameId"],
                "home_team": g["homeTeam"],
                "away_team": g["awayTeam"],
                "start_date": g["startDate"],
            }
            for g in games
        ]
    )
    event_rows = {
        r["source_event_id"]: {
            "id": r["source_event_id"],
            "home_team": r["home_team"],
            "away_team": r["away_team"],
            "commence_time": r["kickoff_utc"],
        }
        for r in records
    }
    matched = match_odds_events_to_schedule(
        list(event_rows.values()), schedule, allow_prefix=True
    )
    # Neutral-site boards may list the opposite designated home team. Match
    # both orientations and translate the spread to the CFBD home convention.
    reverse = match_odds_events_to_schedule(
        [
            {**event, "home_team": event["away_team"], "away_team": event["home_team"]}
            for event_id, event in event_rows.items()
            if event_id not in matched
        ],
        schedule,
        allow_prefix=True,
    )
    matched.update(reverse)
    kickoffs = {game["gameId"]: utc(game["startDate"]) for game in games}
    quotes: dict[int, list[MarketQuote]] = {}
    for record in records:
        game_id = matched.get(record["source_event_id"])
        captured = utc(record["captured_at"])
        is_retro = bool(record.get("retrospective")) and allow_retrospective
        if game_id is None or (captured >= kickoffs[game_id] and not is_retro):
            continue
        points = {
            target: None if record.get(target) is None else float(record[target])
            for target in ("spread", "total")
        }
        if any(
            value is not None and not math.isfinite(value) for value in points.values()
        ):
            raise ValueError("invalid CFP quote point")
        if record["source_event_id"] in reverse and points["spread"] is not None:
            points["spread"] = -points["spread"]
        quote = MarketQuote(
            sha(canonical(record)),
            game_id,
            record["provider"],
            captured.to_pydatetime(),
            **points,
        )
        quotes.setdefault(game_id, []).append(quote)
    return quotes


def _grade(game: dict, target: str) -> str | None:
    pred = game["predictedSpread" if target == "spread" else "predictedTotal"]
    line = game["homeTeamSpreadLine" if target == "spread" else "totalLine"]
    home, away = game["homePoints"], game["awayPoints"]
    if any(value is None for value in (pred, line, home, away)):
        return None
    side = pick_direction(pred, line, target=target)
    difference = home - away + line if target == "spread" else home + away - line
    if side in {"away", "under"}:
        difference = -difference
    return "win" if difference > 0 else "loss" if difference < 0 else "push"


def project_games(
    games: list[dict],
    forecasts: dict[int, dict],
    quotes: dict[int, list[MarketQuote]],
    *,
    as_of: str,
    previous: dict | None = None,
    allow_retrospective: bool = False,
    bracket_topology: dict | None = None,
) -> dict:
    cutoff = utc(as_of)
    prior = {g["gameId"]: g for g in (previous or {}).get("games", [])}
    if set(prior) - {g["gameId"] for g in games}:
        raise ValueError("previously published CFP game is missing")
    if previous and utc(previous["updatedAt"]) > cutoff:
        raise ValueError("CFP projection cannot move backwards in time")
    result = []
    for game in games:
        game = dict(game)
        game_id = game["gameId"]
        old = prior.get(game_id, {})
        kickoff = utc(game["startDate"])
        if old and any(
            old[key] != game[key]
            for key in ("round", "homeTeam", "awayTeam", "startDate")
        ):
            raise ValueError("previously published CFP identity changed")
        if old.get("homePoints") is not None and (
            old["homePoints"],
            old["awayPoints"],
        ) != (game["homePoints"], game["awayPoints"]):
            raise ValueError("previously published CFP final changed")
        prediction = old if old.get("forecastAt") else forecasts.get(game_id, {})
        if kickoff > cutoff and not prediction.get("forecastAt"):
            raise ValueError(f"missing prospective CFP forecast for {game_id}")
        for key in ("predictedSpread", "predictedTotal", "forecastAt"):
            game[key] = prediction.get(key)
        is_retro = bool(prediction.get("retrospective")) or bool(
            old.get("retrospective")
        )
        if is_retro:
            game["retrospective"] = True
        if game["forecastAt"] and (
            (utc(game["forecastAt"]) >= kickoff and not is_retro)
            or utc(game["forecastAt"]) > cutoff
        ):
            raise ValueError("CFP forecast was not available before kickoff")
        for target, line_key in (
            ("spread", "homeTeamSpreadLine"),
            ("total", "totalLine"),
        ):
            captured_key = f"{target}CapturedAt"
            game[line_key] = old.get(line_key)
            game[captured_key] = old.get(captured_key)
            eligible = [
                q
                for q in quotes.get(game_id, [])
                if (utc(q.captured_at) < kickoff or (allow_retrospective and is_retro))
                and utc(q.captured_at) <= cutoff
                and getattr(q, target) is not None
            ]
            if eligible:
                latest = max(q.captured_at for q in eligible)
                if game[captured_key] is None or utc(latest) > utc(game[captured_key]):
                    snapshot = select_market_snapshot(
                        eligible, game_id=game_id, as_of=latest
                    )
                    game[line_key] = getattr(snapshot, target)
                    game[captured_key] = latest.isoformat()
            game[f"{target}Result"] = _grade(game, target)
        result.append(game)
    projection = {"season": 2026, "updatedAt": as_of, "games": result}
    if bracket_topology is not None:
        projection["bracket"] = bracket_topology
    validate_projection(projection)
    return projection


def validate_projection(projection: dict) -> None:
    if projection["season"] != 2026:
        raise ValueError("incorrect CFP season")
    cutoff = utc(projection["updatedAt"])
    ids = set()
    counts: Counter = Counter()
    for game in projection["games"]:
        kickoff = utc(game["startDate"])
        game_id = game["gameId"]
        is_retro = game.get("retrospective") is True
        if (
            game_id in ids
            or game["round"] not in ROUND_CAPACITY
            or game["homeTeam"] == game["awayTeam"]
        ):
            raise ValueError("invalid CFP game identity")
        ids.add(game_id)
        counts[game["round"]] += 1
        for value, stamp in (
            ("predictedSpread", "forecastAt"),
            ("predictedTotal", "forecastAt"),
            ("homeTeamSpreadLine", "spreadCapturedAt"),
            ("totalLine", "totalCapturedAt"),
        ):
            number, time = game[value], game[stamp]
            if (number is None) != (time is None) or (
                number is not None
                and (
                    not math.isfinite(number)
                    or (utc(time) >= kickoff and not is_retro)
                    or utc(time) > cutoff
                )
            ):
                raise ValueError(f"invalid CFP {value} provenance")
        home, away = game["homePoints"], game["awayPoints"]
        if (home is None) != (away is None) or (
            home is not None
            and (
                kickoff >= cutoff
                or any(type(score) is not int or score < 0 for score in (home, away))
            )
        ):
            raise ValueError("invalid CFP final score")
        for target in ("spread", "total"):
            if game[f"{target}Result"] != _grade(game, target):
                raise ValueError("CFP result differs from forecast and market line")
    if any(
        count > ROUND_CAPACITY[round_number] for round_number, count in counts.items()
    ):
        raise ValueError("too many games for CFP round")
    if "bracket" in projection and projection["bracket"] is not None:
        slots = projection["bracket"].get("slots", [])
        slot_ids = {s["id"] for s in slots}
        if len(slot_ids) != len(slots):
            raise ValueError("duplicate CFP bracket slot id")
        for s in slots:
            if s["round"] not in ROUND_CAPACITY:
                raise ValueError("invalid CFP bracket slot round")
            if s.get("feedsInto") is not None and s["feedsInto"] not in slot_ids:
                raise ValueError("CFP bracket slot feedsInto unknown slot")
            if s.get("gameId") is not None and s["gameId"] not in ids:
                raise ValueError("CFP bracket slot references unknown gameId")
