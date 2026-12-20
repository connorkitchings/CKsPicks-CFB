"""Claim-matched control (contract Task 3, amendment 21): pure, deterministic, outcome-free.

The control for a candidate K gives each game g the increment ``K - V5`` of another
game ``pi(g)`` drawn from the same cell, so the control is ``V5_g + Delta_pi(g)``.

* The unit is the game. A donor index moves a game's home and away increments
  together, so roles, paired structure and the margin and total identities survive:
  for any target (home points, away points, margin, total) the control is
  ``v5 + (k - v5)[donor]`` with one shared ``donor``.
* The donor map depends on the pregame structure and V5 only. Candidate forecasts
  never enter it, and no outcome is read: the builder touches an allowlist of
  columns and refuses a frame that carries any outcome-like column.
* Strata are season x week-group. Weeks are merged (rule of ``e2_placebo``: next
  week above, else below, extended once more from the span edge, never absorbing a
  week that already belongs to a merged group) until a group holds at least
  ``MIN_STRATUM_GAMES`` games; the span is at most ``MAX_WEEK_SPAN`` weeks and never
  crosses seasons. A group that cannot be completed is an error, not a silent skip.
* Inside a stratum, three tiers by V5 expected total, and inside each tier three
  bands by V5 expected margin (home minus away). A cell under ``MIN_CELL_GAMES``
  merges into the adjacent band, then (when its tier has one cell left) into the
  adjacent tier's cell at the same band position.
* Each cell is deranged by ``e2_placebo._derange_stratum`` (random permutation,
  deterministic repair, no fixed point), seeded by ``stratum_seed(m, season, first
  week of the group, cell id)``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab.e2_placebo import (
    RETRY_CAP,
    _derange_stratum,
    stratum_seed,
)

CONTROL_VARIANTS = 100  # amendment 21 revised (was 20 in the v1 validation)
MIN_STRATUM_GAMES = 60
MAX_WEEK_SPAN = 3
MIN_CELL_GAMES = 4
N_TIERS = 3
N_BANDS = 3
STRUCTURE_COLUMNS = ("season", "week", "game_id", "v5_margin", "v5_total")
_OUTCOME_LIKE = re.compile(
    r"actual|outcome|points|score|residual|error|loss|target|result|winner",
    re.IGNORECASE,
)


class ClaimControlError(ValueError):
    """The control cannot be built under the registered rules."""


@dataclass(frozen=True)
class ControlDonors:
    """Donor maps for all variants plus the construction report (input row order)."""

    donor: np.ndarray  # (variants, games): game i receives the increment of donor[m, i]
    stratum_id: np.ndarray
    cell_id: np.ndarray
    cell_merged: np.ndarray
    week_merged: np.ndarray

    @property
    def merged_cell_share(self) -> float:
        return float(self.cell_merged.mean())

    @property
    def week_merged_share(self) -> float:
        return float(self.week_merged.mean())

    def report(self) -> dict:
        return {
            "games": int(len(self.cell_id)),
            "variants": int(self.donor.shape[0]),
            "strata": int(len(set(self.stratum_id))),
            "cells": int(len(set(zip(self.stratum_id, self.cell_id, strict=True)))),
            "merged_cell_share": self.merged_cell_share,
            "week_merged_share": self.week_merged_share,
        }


def _check(structure: pd.DataFrame) -> None:
    columns = list(structure.columns)
    missing = [c for c in STRUCTURE_COLUMNS if c not in columns]
    if missing:
        raise ClaimControlError(f"structure lacks columns {missing}")
    # The pregame structure carries V5 and keys only; refuse anything outcome-like.
    # Column names are inspected; no column outside the allowlist is ever read.
    extra = [
        c for c in columns if c not in STRUCTURE_COLUMNS and _OUTCOME_LIKE.search(c)
    ]
    if extra:
        raise ClaimControlError(f"outcome-like columns refused: {extra}")


def week_groups(
    weeks: np.ndarray, min_games: int = MIN_STRATUM_GAMES
) -> list[tuple[int, ...]]:
    """Week groups of one season (adjacent weeks, >= min_games each, span <= 3)."""
    counts = pd.Series(weeks).value_counts().to_dict()
    present = set(counts)
    owner: dict[int, tuple[int, ...]] = {}
    for wk in sorted(present):
        if wk in owner:
            continue
        span = {wk}
        for _ in range(MAX_WEEK_SPAN - 1):
            if sum(counts[w] for w in span) >= min_games:
                break
            free = {w for w in present if len(owner.get(w, (w,))) == 1}
            nxt = next((c for c in (max(span) + 1, min(span) - 1) if c in free), None)
            if nxt is None:
                break
            span.add(nxt)
        if sum(counts[w] for w in span) < min_games:
            raise ClaimControlError(
                f"week group {sorted(span)} holds {sum(counts[w] for w in span)} "
                f"games, under {min_games}"
            )
        key = tuple(sorted(span))
        for w in key:
            owner[w] = key
    return sorted(set(owner.values()))


def _split(order: np.ndarray, parts: int) -> list[np.ndarray]:
    n = len(order)
    rank = np.arange(n)
    which = (rank * parts) // n
    return [order[which == p] for p in range(parts)]


def _cells(
    rows: np.ndarray,
    total: np.ndarray,
    margin: np.ndarray,
    game: np.ndarray,
    min_cell: int,
) -> list[tuple[str, np.ndarray, bool]]:
    """(cell id, rows, merged) for one stratum; ties break on game id."""
    by_total = rows[np.lexsort((game[rows], total[rows]))]
    tiers: list[list[tuple[set[str], np.ndarray]]] = []
    for t, tier_rows in enumerate(_split(by_total, N_TIERS)):
        by_margin = tier_rows[np.lexsort((game[tier_rows], margin[tier_rows]))]
        tiers.append(
            [({f"t{t}b{b}"}, band) for b, band in enumerate(_split(by_margin, N_BANDS))]
        )
    merged: set[str] = set()

    def fuse(a: tuple[set[str], np.ndarray], b: tuple[set[str], np.ndarray]):
        merged.update(a[0] | b[0])
        return (a[0] | b[0], np.concatenate([a[1], b[1]]))

    while True:
        small = next(
            (
                (t, b)
                for t, tier in enumerate(tiers)
                for b, cell in enumerate(tier)
                if len(cell[1]) < min_cell
            ),
            None,
        )
        if small is None:
            break
        t, b = small
        tier = tiers[t]
        if len(tier) > 1:
            lo = b if b + 1 < len(tier) else b - 1  # next band, else previous
            tier[lo : lo + 2] = [fuse(tier[lo], tier[lo + 1])]
        elif len(tiers) > 1:
            nt = t + 1 if t + 1 < len(tiers) else t - 1  # next tier, else previous
            other = tiers[nt]
            tgt = min(b, len(other) - 1)
            other[tgt] = fuse(tier[0], other[tgt])
            del tiers[t]
        else:
            raise ClaimControlError("stratum too small for a cell of the minimum size")
    return [
        ("+".join(sorted(ids)), cell_rows, bool(ids & merged))
        for tier in tiers
        for ids, cell_rows in tier
    ]


def build_donors(
    structure: pd.DataFrame,
    *,
    variants: int = CONTROL_VARIANTS,
    min_stratum_games: int = MIN_STRATUM_GAMES,
    min_cell_games: int = MIN_CELL_GAMES,
) -> ControlDonors:
    """Donor maps for ``variants`` derangements; V5 and structure only (no outcomes)."""
    _check(structure)
    frame = pd.DataFrame({c: structure[c].to_numpy() for c in STRUCTURE_COLUMNS})
    if frame["game_id"].duplicated().any():
        raise ClaimControlError("duplicated game_id: the unit is the game")
    n = len(frame)
    season, week = frame["season"].to_numpy(), frame["week"].to_numpy()
    total, margin = (
        frame["v5_total"].to_numpy(float),
        frame["v5_margin"].to_numpy(float),
    )
    game = frame["game_id"].to_numpy()
    if not (np.isfinite(total).all() and np.isfinite(margin).all()):
        raise ClaimControlError("non-finite V5 expectations")

    strata: list[tuple[str, int, int, list[tuple[str, np.ndarray, bool]]]] = []
    stratum_id = np.empty(n, dtype=object)
    cell_id = np.empty(n, dtype=object)
    cell_merged = np.zeros(n, dtype=bool)
    week_merged = np.zeros(n, dtype=bool)
    for s in sorted(set(season)):
        in_season = np.flatnonzero(season == s)
        for group in week_groups(week[in_season], min_stratum_games):
            rows = in_season[np.isin(week[in_season], group)]
            sid = f"{int(s)}:w{group[0]}-{group[-1]}"
            cells = _cells(rows, total, margin, game, min_cell_games)
            strata.append((sid, int(s), int(group[0]), cells))
            stratum_id[rows] = sid
            week_merged[rows] = len(group) > 1
            for cid, cell_rows, was_merged in cells:
                cell_id[cell_rows] = cid
                cell_merged[cell_rows] = was_merged

    donor = np.empty((variants, n), dtype=np.int64)
    for m in range(variants):
        for _, s, first_week, cells in strata:
            for cid, cell_rows, _ in cells:
                size = len(cell_rows)
                own = np.arange(size)
                perm = _derange_stratum(
                    own, [own], stratum_seed(m, s, first_week, cid), RETRY_CAP
                )
                if perm is None:
                    raise ClaimControlError(f"cell {s}:{cid} cannot be deranged")
                donor[m, cell_rows] = cell_rows[perm]
    return ControlDonors(donor, stratum_id, cell_id, cell_merged, week_merged)


def control_forecast(v5, k, donor: np.ndarray) -> np.ndarray:
    """``V5_g + (K - V5)[donor_g]`` for any target; one donor moves home and away together."""
    v5, k = np.asarray(v5, dtype=float), np.asarray(k, dtype=float)
    return v5 + (k - v5)[donor]


def mean_loss_se(variant_losses) -> float:
    """Monte Carlo standard error of the mean control loss over variants.

    ``SD(per-variant mean loss, ddof=1) / sqrt(variants)``: the quantity the decision
    uses is the variant mean, and this is the error that finitely many variants add
    to it. Unlike a max-min range it shrinks with the variant count.
    """
    means = np.asarray(variant_losses, dtype=float)
    return float(means.std(ddof=1) / np.sqrt(means.size))
