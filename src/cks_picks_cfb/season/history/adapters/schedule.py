"""``schedule_game`` identity events from bundle schedules and the CFP file.

Credential scope: ``archive-read`` (bundle schedules come from R2). Outcome-blind: only
the ``schedule`` artifact of each bundle (``IDENTITY_ALLOWLIST['schedule']``) and the
allowlisted keys of ``web/src/data/cfp-2026.json`` are used.

Classification follows the Step 1.4 inventory: ``population`` is ``fbs_fbs``, ``fbs_fcs``
or ``unresolved`` (``cfp_2026`` for CFP-only games) and ``season_type`` is ``regular`` or
``postseason`` (kept separate, never merged). The latest bundle schedule wins per game; a
CFP game that also appears in a bundle keeps the bundle identity (overlaps are counted).
Seasons returned by ``forecast_universe_incomplete`` (2026) are flagged
``universe_incomplete`` on every game. Receipts count GAMES; forecast-event counts belong
to the other adapters and must not be compared with these.
"""

from __future__ import annotations

import hashlib
import math
from collections import Counter
from collections.abc import Mapping
from typing import Any

from cks_picks_cfb.season.archive.coverage_sources import (
    bundle_schedule_versions_with_diagnostics,
    cfp_schedule_version,
    forecast_universe_incomplete,
)
from cks_picks_cfb.season.history.adapters import AdapterResult
from cks_picks_cfb.season.history.adapters.bundles import IdentityBundleSet
from cks_picks_cfb.season.history.events import HistoryEvent, build_schedule_game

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


def _text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if hasattr(value, "isoformat"):
        return str(value.isoformat())
    if hasattr(value, "item"):
        return _text(value.item())
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if str(value) in ("NaT", "<NA>", "nan"):
        return None
    return str(value)


def schedule_events(
    bundles: IdentityBundleSet,
    *,
    populations: Mapping[tuple[int, int], str] | None = None,
    cfp: tuple[bytes, str] | None = None,
    universe_incomplete: Mapping[int, str] | None = None,
) -> AdapterResult:
    """One ``schedule_game`` per ``(season, game_id)``.

    ``populations`` is the registered ``fbs_involved_games`` map, ``cfp`` the
    ``(payload, expected_sha256)`` of ``cfp-2026.json``.
    """
    versions, diagnostics = bundle_schedule_versions_with_diagnostics(
        bundles,
        populations,  # type: ignore[arg-type]  # duck-typed bundle set
    )
    rows: dict[tuple[int, int], dict[str, Any]] = {}
    divergent = 0
    for version in versions:  # oldest first: the latest bundle schedule wins
        for r in version.rows:
            key = (int(r["season"]), int(r["game_id"]))
            fields = {name: _text(r.get(name)) for name in _FIELDS}
            # Step 1.4 rule: only the registered population map confirms a
            # population; a bundle's classification-derived value does not.
            fields["population"] = (populations or {}).get(key, "unresolved")
            if key in rows and rows[key] != fields:
                divergent += 1
            rows[key] = fields
    cfp_overlap = 0
    cfp_added = 0
    if cfp is not None:
        for r in cfp_schedule_version(*cfp).rows:
            key = (int(r["season"]), int(r["game_id"]))
            if key in rows:
                cfp_overlap += 1
                continue
            rows[key] = {name: _text(r.get(name)) for name in _FIELDS}
            cfp_added += 1
    incomplete = forecast_universe_incomplete(universe_incomplete)
    events: list[HistoryEvent] = [
        build_schedule_game(
            season=str(season),
            game_id=str(game_id),
            fields={
                **fields,
                "universe_incomplete": "true" if season in incomplete else "false",
            },
        )
        for (season, game_id), fields in sorted(rows.items())
    ]
    games = Counter(
        f"{season}/{f['population']}/{f['season_type'] or 'none'}"
        for (season, _), f in rows.items()
    )
    receipts = {
        "adapter": "schedule",
        "scope": "archive-read",
        "unit": "games (not forecast events)",
        "games": len(rows),
        "games_by_season_population_season_type": dict(sorted(games.items())),
        "bundles_failed": bundles.failed,
        "games_with_divergent_bundle_schedules": divergent,
        "cfp_games_added": cfp_added,
        "cfp_games_overlapping_bundles": cfp_overlap,
        "excluded_non_fbs_total": diagnostics["excluded_non_fbs_total"],
        "universe_incomplete_seasons": sorted(incomplete),
        "cfp_sha256": hashlib.sha256(cfp[0]).hexdigest() if cfp else None,
    }
    return AdapterResult(tuple(events), receipts)
