"""``schedule_game`` identity events from bundle schedules, the lake population and CFP.

Credential scope: ``archive-read`` (bundle schedules come from R2; the registered lake
population is a local JSONL written by the ``lake-read`` stage). Outcome-blind: only the
``schedule`` artifact of each bundle (``IDENTITY_ALLOWLIST['schedule']``), identity
columns of ``fbs_involved_games`` and the allowlisted keys of ``web/src/data/cfp-2026.json``
are used.

Scope of the emitted games (Step 1.4 "Remaining issues resolved, third run"): every
bundle schedule game (2026), every CFP game, and every game that has a recorded forecast
(``forecast_games``, e.g. the 2025 legacy forecasts) and is registered in the lake
population. Registered games outside those sets (2015-2024 history) are counted, never
emitted. ``population`` is ``fbs_fbs``, ``fbs_fcs`` or ``cfp_2026`` and ``season_type``
is ``regular`` or ``postseason`` (kept separate, never merged). There is no
``unresolved`` override. ``population_status`` says how far the population is verified:

* ``registered``: the game is in the registered ``fbs_involved_games`` dataset
* ``classification_derived_unverified``: derived from bundle classification; this is not
  an independent population (``catalog_ref_unresolvable`` for 2026), never verified
* ``cfp_2026_pins_not_verified``: CFP file game; its provenance pins are recorded, not
  checked

The latest bundle schedule wins per game; a CFP game that also appears in a bundle or the
population keeps the existing identity (overlaps are counted). Seasons returned by
``forecast_universe_incomplete`` (2026) are flagged ``universe_incomplete`` on every game.
Receipts count GAMES; forecast-event counts belong to the other adapters and must not be
compared with these.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Collection, Mapping
from typing import Any, Final

from cks_picks_cfb.season.archive.coverage_sources import (
    bundle_schedule_versions_with_diagnostics,
    cfp_schedule_version,
    forecast_universe_incomplete,
)
from cks_picks_cfb.season.history.adapters import AdapterResult
from cks_picks_cfb.season.history.adapters.bundles import IdentityBundleSet
from cks_picks_cfb.season.history.adapters.population import (
    PopulationMap,
    text_value,
)
from cks_picks_cfb.season.history.events import HistoryEvent, build_schedule_game

REGISTERED: Final = "registered"
CLASSIFICATION_DERIVED: Final = "classification_derived_unverified"
CFP_PINS_NOT_VERIFIED: Final = "cfp_2026_pins_not_verified"
POPULATION_STATUSES: Final = frozenset(
    {REGISTERED, CLASSIFICATION_DERIVED, CFP_PINS_NOT_VERIFIED}
)

_FIELDS = (
    "week",
    "home_team",
    "away_team",
    "kickoff_utc",
    "neutral_site",
    "season_type",
    "population",
    "home_id",
    "away_id",
    "home_classification",
    "away_classification",
    "provider_week",
)


def _fields(record: Mapping[str, Any]) -> dict[str, str | None]:
    return {name: text_value(record.get(name)) for name in _FIELDS}


def schedule_events(
    bundles: IdentityBundleSet,
    cfp: tuple[bytes, str] | None = None,
    *,
    population: PopulationMap | None = None,
    forecast_games: Collection[tuple[int, int]] | None = None,
    universe_incomplete: Mapping[int, str] | None = None,
) -> AdapterResult:
    """One ``schedule_game`` per ``(season, game_id)``.

    ``cfp`` is the ``(payload, expected_sha256)`` of ``cfp-2026.json``; ``population``
    the registered lake population (:func:`population.load_population`);
    ``forecast_games`` the ``(season, game_id)`` pairs that have a recorded forecast.
    """
    registered = population or {}
    versions, diagnostics = bundle_schedule_versions_with_diagnostics(
        bundles,
        {k: str(v["population"]) for k, v in registered.items()},  # type: ignore[arg-type]
    )
    rows: dict[tuple[int, int], dict[str, str | None]] = {}
    statuses: dict[tuple[int, int], str | None] = {}
    divergent = 0
    for version in versions:  # oldest first: the latest bundle schedule wins
        for r in version.rows:
            key = (int(r["season"]), int(r["game_id"]))
            fields = _fields(r)
            if key in registered:
                fields["population"] = registered[key]["population"]
                fields["season_type"] = fields["season_type"] or registered[key].get(
                    "season_type"
                )
                status: str | None = REGISTERED
            elif fields["population"] in (None, "unresolved"):
                fields["population"], status = None, None
            else:
                status = CLASSIFICATION_DERIVED
            if key in rows and rows[key] != fields:
                divergent += 1
            rows[key], statuses[key] = fields, status
    from_bundles = len(rows)

    forecast_registered = 0
    forecast_unscheduled: Counter[str] = Counter()
    for key in sorted(set(forecast_games or ())):
        if key in rows:
            continue
        if key in registered:
            rows[key], statuses[key] = _fields(registered[key]), REGISTERED
            forecast_registered += 1
        else:
            forecast_unscheduled[str(key[0])] += 1

    cfp_overlap = 0
    cfp_added = 0
    if cfp is not None:
        for r in cfp_schedule_version(*cfp).rows:
            key = (int(r["season"]), int(r["game_id"]))
            if key in rows:
                cfp_overlap += 1
                continue
            rows[key], statuses[key] = _fields(r), CFP_PINS_NOT_VERIFIED
            cfp_added += 1

    incomplete = forecast_universe_incomplete(universe_incomplete)
    events: list[HistoryEvent] = [
        build_schedule_game(
            season=str(season),
            game_id=str(game_id),
            fields={
                **fields,
                "population_status": statuses[(season, game_id)],
                "universe_incomplete": "true" if season in incomplete else "false",
            },
        )
        for (season, game_id), fields in sorted(rows.items())
    ]
    games = Counter(
        f"{season}/{f['population'] or 'none'}/{f['season_type'] or 'none'}"
        for (season, _), f in rows.items()
    )
    receipts = {
        "adapter": "schedule",
        "scope": "archive-read",
        "unit": "games (not forecast events)",
        "games": len(rows),
        "games_by_season_population_season_type": dict(sorted(games.items())),
        "games_by_population_status": dict(
            sorted(Counter(str(s) for s in statuses.values()).items())
        ),
        "games_from_bundles": from_bundles,
        "games_from_forecasts_registered": forecast_registered,
        "forecast_games_without_schedule_by_season": dict(
            sorted(forecast_unscheduled.items())
        ),
        "registered_games_not_emitted": len(set(registered) - set(rows)),
        "bundles_failed": bundles.failed,
        "games_with_divergent_bundle_schedules": divergent,
        "cfp_games_added": cfp_added,
        "cfp_games_overlapping_existing": cfp_overlap,
        "excluded_non_fbs_total": diagnostics["excluded_non_fbs_total"],
        "universe_incomplete_seasons": sorted(incomplete),
        "cfp_sha256": hashlib.sha256(cfp[0]).hexdigest() if cfp else None,
    }
    return AdapterResult(tuple(events), receipts)
