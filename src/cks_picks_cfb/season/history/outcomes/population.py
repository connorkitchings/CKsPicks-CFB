"""The explicit (season, game_id) lists an authorized outcome read is limited to.

Week numbers are never a filter (CFP games carry week 1): the pinned config names every
authorized game, every held 2026 Weeks 7-15 game and every excluded CFP game. It holds
identity data only and is built by ``scripts/ops/build_g4a_population.py``.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from cks_picks_cfb.season.history.errors import HistoryForbiddenReadError
from cks_picks_cfb.season.history.increment import Increment

CONFIG_PATH: Final = (
    Path(__file__).resolve().parents[5] / "conf/history/g4a_population_v1.json"
)
CONFIG_SHA256: Final = (
    "cab0ee3593951e835bf6e5498e4e21d7ff8d2d17b04b103e19bf424b2a90b45a"
)
OUTCOME_CUTOFF_UTC: Final = "2026-10-13T23:00:00+00:00"

_GAMES_2025 = {
    ("fbs_fbs", "regular"): 762,
    ("fbs_fbs", "postseason"): 46,
    ("fbs_fcs", "regular"): 126,
}
_NO_FORECAST_2025 = {("fbs_fbs", "postseason"): 46, ("fbs_fcs", "regular"): 94}
_GAMES_2026 = 329
_HELD_BY_WEEK = dict(zip(range(7, 16), (59, 56, 56, 62, 67, 66, 69, 10, 1)))
_CFP_GAMES = 8


@dataclass(frozen=True)
class Game:
    season: int
    game_id: int
    week: int
    season_type: str
    population: str
    inventory_forecast: bool


def _refuse(reason: str) -> HistoryForbiddenReadError:
    return HistoryForbiddenReadError(f"forbidden_read:{reason}")


@dataclass(frozen=True)
class Population:
    games: tuple[Game, ...]
    held: frozenset[tuple[int, int]]
    cfp_excluded: frozenset[tuple[int, int]]
    #: pinned week of each held game
    held_weeks: Mapping[tuple[int, int], int] = field(default_factory=dict, hash=False)

    def ids(self, season: int) -> tuple[int, ...]:
        return tuple(sorted(g.game_id for g in self.games if g.season == season))

    def get(self, season: int, game_id: int) -> Game | None:
        return self._index.get((season, game_id))

    def require(self, season: int, game_id: int) -> Game:
        game = self.get(season, game_id)
        if game is None:
            raise _refuse("game_not_authorized")
        return game

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "_index", {(g.season, g.game_id): g for g in self.games}
        )


def parse_document(doc: Mapping[str, Any]) -> Population:
    """Build the population, refusing any count or disjointness mismatch."""
    games = tuple(Game(**g) for g in doc["games"])
    held_weeks = Counter(g["week"] for g in doc["held"])
    held = [(g["season"], g["game_id"]) for g in doc["held"]]
    cfp = [(g["season"], g["game_id"]) for g in doc["cfp_excluded"]]
    games_2025 = [g for g in games if g.season == 2025]
    games_2026 = [g for g in games if g.season == 2026]

    if len(games) != len(games_2025) + len(games_2026):
        raise _refuse("population_season")
    if Counter((g.population, g.season_type) for g in games_2025) != _GAMES_2025:
        raise _refuse("population_counts_2025")
    if (
        Counter(
            (g.population, g.season_type)
            for g in games_2025
            if not g.inventory_forecast
        )
        != _NO_FORECAST_2025
    ):
        raise _refuse("population_forecast_counts_2025")
    if len(games_2026) != _GAMES_2026 or any(
        (g.population, g.season_type) != ("fbs_fbs", "regular") or not 0 <= g.week <= 6
        for g in games_2026
    ):
        raise _refuse("population_counts_2026")
    if held_weeks != _HELD_BY_WEEK or any(season != 2026 for season, _ in held):
        raise _refuse("population_held_counts")
    if len(cfp) != _CFP_GAMES or any(season != 2026 for season, _ in cfp):
        raise _refuse("population_cfp_counts")
    ids = [g.game_id for g in games] + [game_id for _, game_id in held + cfp]
    if len(ids) != len(set(ids)):
        raise _refuse("population_not_disjoint")
    weeks = {(g["season"], g["game_id"]): g["week"] for g in doc["held"]}
    return Population(games, frozenset(held), frozenset(cfp), weeks)


def load_population(
    path: Path | str = CONFIG_PATH, pinned_sha256: str = CONFIG_SHA256
) -> Population:
    try:
        data = Path(path).read_bytes()
    except OSError:
        raise _refuse("population_unavailable") from None
    if hashlib.sha256(data).hexdigest() != pinned_sha256:
        raise _refuse("population_digest_mismatch")
    try:
        return parse_document(json.loads(data))
    except (ValueError, KeyError, TypeError):
        raise _refuse("population_malformed") from None


def _set_digest(keys: set[tuple[int, int]]) -> str:
    return hashlib.sha256(json.dumps(sorted(keys)).encode()).hexdigest()


def _expected_schedule_2025(
    population: Population, increment: Increment | None, head: tuple[int, str] | None
) -> set[tuple[int, int]]:
    """Without an increment, the G4a-time ledger (forecast games only).

    With one, ``head`` says which side of it the ledger is: at its new head every
    pinned 2025 game has a schedule identity, at its base head every one except those
    the increment adds. Any other head refuses.
    """
    games = [g for g in population.games if g.season == 2025]
    if increment is None:
        return {(g.season, g.game_id) for g in games if g.inventory_forecast}
    pinned = {(g.season, g.game_id) for g in games}
    added = {k for k in increment.added_schedule_keys if k[0] == 2025}
    if added - pinned:
        raise _refuse("increment_population_mismatch")
    if head == (increment.base_seq, increment.base_head):
        return pinned - added
    if increment.head_sha256 and head == (increment.head_seq, increment.head_sha256):
        return pinned
    raise _refuse("ledger_head_not_of_increment")


def verify_against_ledger(
    population: Population,
    events: Iterable[Mapping[str, Any]],
    *,
    increment: Increment | None = None,
    head: tuple[int, str] | None = None,
) -> dict[str, Any]:
    """Require the ledger's schedule identities to agree with the pinned lists.

    ``events`` come from a ledger at ``head``; see :func:`_expected_schedule_2025`.
    """
    expected_2025 = _expected_schedule_2025(population, increment, head)
    schedule_2025: set[tuple[int, int]] = set()
    regular_2026: set[tuple[int, int]] = set()
    cfp_2026: set[tuple[int, int]] = set()
    weeks_2026: dict[tuple[int, int], str | None] = {}
    for event in events:
        if event["event_type"] != "schedule_game":
            continue
        payload = event["payload"]
        key = (int(payload["season"]), int(payload["game_id"]))
        fields = payload["fields"]
        if key[0] == 2025:
            schedule_2025.add(key)
        elif key[0] == 2026:
            if fields["population"] == "cfp_2026":
                cfp_2026.add(key)
            elif (fields["population"], fields["season_type"]) == (
                "fbs_fbs",
                "regular",
            ):
                regular_2026.add(key)
                weeks_2026[key] = fields.get("week")

    expected = {
        "schedule_2025_forecast" if increment is None else "schedule_2025": (
            schedule_2025,
            expected_2025,
        ),
        "schedule_2026_regular": (
            regular_2026,
            {(2026, i) for i in population.ids(2026)} | population.held,
        ),
        "schedule_2026_cfp": (cfp_2026, set(population.cfp_excluded)),
    }
    for name, (ledger, pinned) in expected.items():
        if ledger != pinned:
            raise _refuse(f"ledger_population_mismatch:{name}")
    # Authorized games are pinned to weeks 0-6 and held games to weeks 7-15.
    for key, week in weeks_2026.items():
        held = key in population.held
        pinned = (
            population.held_weeks.get(key) if held else population.require(*key).week
        )
        low, high = (7, 15) if held else (0, 6)
        if pinned is None or week != str(pinned) or not low <= pinned <= high:
            raise _refuse("ledger_population_mismatch:schedule_2026_weeks")
    return {
        name: {"games": len(ledger), "set_sha256": _set_digest(ledger)}
        for name, (ledger, _) in expected.items()
    }
