"""The missing 2025 ``schedule_game`` identities, built from one pinned lake object.

The games are the ``inventory_forecast: false`` entries of the pinned population list.
Their source is the registered 2025 ``fbs_involved_games`` version pinned below from
committed evidence: ``conf/rebuild/phase2c_silver_parents_v1.json`` at commit
``31cbc545`` (retired from the tree at ``605159cc``). References are filtered to that
pin BEFORE anything is read, because :func:`population.lake_population` opens every
validated reference it is given; so no other object, and no 2026 object, is opened.
Identity columns only; no outcome, line or forecast value exists in them.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any, Final

from cks_picks_cfb.season.archive.coverage_sources import lake_uri_for
from cks_picks_cfb.season.history.adapters.bundles import IdentityBundleSet
from cks_picks_cfb.season.history.adapters.population import (
    DATASET,
    VALIDATED_STATE,
    lake_population,
)
from cks_picks_cfb.season.history.adapters.schedule import schedule_events
from cks_picks_cfb.season.history.errors import HistoryValidationError
from cks_picks_cfb.season.history.events import HistoryEvent
from cks_picks_cfb.season.history.outcomes.population import Game, Population

SEASON: Final = 2025
_VERSION: Final = "af88b8bcc17f193c5dbbe872"
PINNED_REF: Final = {
    "version_id": _VERSION,
    "uri": f"lake/silver/dataset=fbs_involved_games/version={_VERSION}/data.parquet",
    "content_sha": "aade0e4aa2a68f2792cd26f73f3d418d88da10c2599a803385d8b93299129bb5",
}
MISSING_BY_GROUP: Final = {("fbs_fbs", "postseason"): 46, ("fbs_fcs", "regular"): 94}


class IdentityError(HistoryValidationError):
    """A gate failed; the message holds names, counts and ids only."""


def _require(ok: object, message: str) -> None:
    if not ok:
        raise IdentityError(f"identity: {message}")


def missing_games(population: Population) -> dict[tuple[int, int], Game]:
    """Exactly the pinned 140; refuses any other shape and any held or excluded key."""
    games = {
        (g.season, g.game_id): g
        for g in population.games
        if g.season == SEASON and not g.inventory_forecast
    }
    groups = Counter((g.population, g.season_type) for g in games.values())
    _require(groups == MISSING_BY_GROUP, "pinned list is not 46 + 94")
    _require(not set(games) & (population.held | population.cfp_excluded), "held key")
    return games


def pinned_refs(
    refs: Sequence[Mapping[str, str]], bucket: str
) -> list[Mapping[str, str]]:
    """The one reference equal to the pin; every other reference is dropped unread."""
    found = [r for r in refs if r["version_id"] == _VERSION]
    _require(len(found) == 1, f"{len(found)} references carry the pinned version")
    ref = found[0]
    _require(
        ref["dataset"] == DATASET
        and ref["state"] == VALIDATED_STATE
        and ref["content_sha"] == PINNED_REF["content_sha"]
        and lake_uri_for(bucket, ref["uri"]) == lake_uri_for(bucket, PINNED_REF["uri"]),
        "the reference for the pinned version contradicts the pin",
    )
    return found


def build_identity_events(
    storage: Any,
    refs: Sequence[Mapping[str, str]],
    *,
    bucket: str,
    population: Population,
) -> tuple[tuple[HistoryEvent, ...], dict[str, Any]]:
    """140 ``schedule_game`` events in canonical order, or raise."""
    wanted = missing_games(population)
    rows, read = lake_population(storage, pinned_refs(refs, bucket), bucket=bucket)
    _require(
        not read["refs_unread"],
        f"pinned object not read: {read['refs_unread_by_cause']}",
    )
    _require(read["population_conflicts"] == 0, "population conflicts")
    registered = {(int(r["season"]), int(r["game_id"])): r for r in rows}
    _require(len(registered) == len(rows), "repeated game in the pinned object")
    _require(all(season == SEASON for season, _ in registered), "foreign season")
    absent = sorted(game for _, game in wanted.keys() - registered.keys())
    _require(not absent, f"{len(absent)} pinned games are absent: {absent[:5]}")
    untyped = [k for k in wanted if not registered[k].get("season_type")]
    _require(not untyped, f"{len(untyped)} games have no season type")
    differing = sorted(
        game.game_id
        for key, game in wanted.items()
        if (registered[key]["population"], registered[key]["season_type"])
        != (game.population, game.season_type)
    )
    _require(
        not differing,
        f"{len(differing)} games differ in season type or population: {differing[:5]}",
    )
    events = schedule_events(
        IdentityBundleSet((), 0),
        population={k: registered[k] for k in wanted},
        forecast_games=set(wanted),
    ).events
    _require(
        {(int(e.payload["season"]), int(e.payload["game_id"])) for e in events}
        == set(wanted),
        "built keys differ from the pinned keys",
    )
    groups = Counter(
        f"{g.season}/{g.population}/{g.season_type}" for g in wanted.values()
    )
    receipts = {
        "source_version_id": _VERSION,
        "source_content_sha": PINNED_REF["content_sha"],
        "refs_offered": len(refs),
        "refs_read": read["refs_read"],
        "games_in_source": len(rows),
        "events": len(events),
        "games_by_season_population_season_type": dict(sorted(groups.items())),
    }
    return events, receipts
