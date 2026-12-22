"""Synthetic worlds for coverage-inventory tests (no I/O, no outcome values).

Public API: ``digest``, ``schedule_row``, ``make_entry``, ``build_world`` and the ``World``
dataclass with named game keys. Source adapters can reuse ``make_entry`` and ``World``.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from cks_picks_cfb.season.archive.coverage import (
    ApplicableSources,
    Category,
    EvidenceEntry,
    EvidenceKind,
    EvidenceStatus,
    ScheduleVersion,
    SourceInspection,
    StorageDurability,
)

S = EvidenceStatus
K = EvidenceKind
D = StorageDurability

# Game keys, (season, game_id).
G_MOVED = (2026, 1)  # week 3 -> 4 across versions
G_FLIPPED = (2026, 2)  # home/away flipped in the middle version
G_ALIAS = (2026, 3)  # alias rename only ("Massachusetts" -> "UMass")
G_NEUTRAL_FCS = (2026, 4)  # fbs_fcs, neutral site
G_PLAIN = (2026, 5)
G_FCS = (2026, 6)  # fbs_fcs
G_HIST_FBS = (2025, 101)
G_HIST_FCS = (2025, 102)
G_ORPHAN = (2026, 999)  # never in any schedule version

FORECAST_SOURCES = frozenset({"release_archive", "neon_release", "neon_legacy"})


def digest(label: str) -> str:
    return hashlib.sha256(label.encode()).hexdigest()


def schedule_row(
    game: tuple[int, int],
    week: int,
    home: str,
    away: str,
    population: str = "fbs_fbs",
    **extra: Any,
) -> dict[str, Any]:
    row = {
        "season": game[0],
        "game_id": game[1],
        "week": week,
        "home_team": home,
        "away_team": away,
        "population": population,
        "kickoff_utc": f"{game[0]}-09-{10 + week:02d}T23:00:00+00:00",
        "neutral_site": False,
    }
    return row | extra


def make_entry(
    game: tuple[int, int],
    kind: EvidenceKind | str = K.FORECAST,
    status: EvidenceStatus | str = S.ORIGINAL_PUBLISHED,
    *,
    source_id: str = "release_archive",
    storage: StorageDurability | str = D.LOCKED_ARCHIVE,
    label: str | None = None,
    **overrides: Any,
) -> EvidenceEntry:
    label = label or f"{game}-{kind}-{source_id}-{overrides.get('release_id')}"
    fields: dict[str, Any] = {
        "season": game[0],
        "game_id": game[1],
        "kind": kind,
        "status": status,
        "source_id": source_id,
        "storage": storage,
        "locator": f"logical://{source_id}/{label}",
        "sha256": digest(label),
    }
    if EvidenceStatus(status) is S.MISSING:
        fields["absence_evidence"] = f"logical://{source_id}/listing"
    if EvidenceStatus(status) in (S.NOT_VERIFIED, S.NOT_APPLICABLE):
        fields["reason"] = "fixture"
    if EvidenceStatus(status) is S.VERIFIED_EQUIVALENT_COPY:
        fields["digest_verified"] = True
    return EvidenceEntry(**(fields | overrides))


def forecast(game, release, *, pd_label="p", status=S.ORIGINAL_PUBLISHED, **kw):
    """Forecast entry for one release with a prediction digest named by ``pd_label``."""
    return make_entry(
        game,
        K.FORECAST,
        status,
        release_id=release,
        model_id=kw.pop("model_id", "v6"),
        cutoff_at=kw.pop("cutoff_at", "2026-09-01T00:00:00+00:00"),
        market_snapshot_id=kw.pop("market_snapshot_id", "snap-1"),
        prediction_digest=digest(pd_label),
        **kw,
    )


def market(game, target, **kw):
    defaults = {
        "source_id": "lake",
        "storage": D.LAKE,
        "market_target": target,
        "provider": "provider-a",
        "line_tag": "retained_prekickoff",
        "label": f"{game}-market-{target}",
    }
    return make_entry(
        game, K.MARKET, kw.pop("status", S.RAW_INPUTS_ONLY), **(defaults | kw)
    )


@dataclass(frozen=True)
class World:
    schedule_versions: list[ScheduleVersion]
    entries: list[EvidenceEntry]
    inspections: list[SourceInspection]
    applicable: ApplicableSources


def build_world() -> World:
    versions = [
        ScheduleVersion(
            "sched-v1",
            [
                schedule_row(G_MOVED, 3, "Alpha", "Bravo"),
                schedule_row(G_FLIPPED, 3, "Charlie", "Delta"),
                schedule_row(G_ALIAS, 3, "Massachusetts", "Echo"),
                schedule_row(
                    G_NEUTRAL_FCS,
                    3,
                    "Foxtrot",
                    "Golf FCS",
                    "fbs_fcs",
                    neutral_site=True,
                ),
                schedule_row(G_PLAIN, 3, "Hotel", "India"),
                schedule_row(G_FCS, 3, "Juliet", "Kilo FCS", "fbs_fcs"),
                schedule_row(G_HIST_FBS, 4, "Alpha", "Delta"),
                schedule_row(G_HIST_FCS, 4, "Echo", "Lima FCS", "fbs_fcs"),
            ],
        ),
        ScheduleVersion(
            "sched-v2",
            [
                schedule_row(G_MOVED, 4, "Alpha", "Bravo"),
                schedule_row(G_FLIPPED, 3, "Delta", "Charlie"),
                schedule_row(G_ALIAS, 3, "UMass", "Echo"),
                schedule_row(
                    G_NEUTRAL_FCS,
                    3,
                    "Foxtrot",
                    "Golf FCS",
                    "fbs_fcs",
                    neutral_site=True,
                ),
                schedule_row(G_PLAIN, 3, "Hotel", "India"),
                schedule_row(G_FCS, 3, "Juliet", "Kilo FCS", "fbs_fcs"),
            ],
        ),
        ScheduleVersion(
            "sched-v3",
            [
                schedule_row(G_MOVED, 4, "Alpha", "Bravo"),
                schedule_row(G_FLIPPED, 3, "Charlie", "Delta"),
                schedule_row(G_ALIAS, 3, "UMass", "Echo"),
                schedule_row(
                    G_NEUTRAL_FCS,
                    3,
                    "Foxtrot",
                    "Golf FCS",
                    "fbs_fcs",
                    neutral_site=True,
                ),
                schedule_row(G_PLAIN, 3, "Hotel", "India"),
                schedule_row(G_FCS, 3, "Juliet", "Kilo FCS", "fbs_fcs"),
            ],
        ),
    ]
    entries = [
        # G_MOVED: two releases agree on the prediction; a legacy run uses another model.
        forecast(G_MOVED, "rel-a", pd_label="moved-v6"),
        forecast(
            G_MOVED,
            "rel-b",
            pd_label="moved-v6",
            status=S.VERIFIED_EQUIVALENT_COPY,
            source_id="neon_release",
            storage=D.NEON_ONLY,
        ),
        forecast(
            G_MOVED,
            None,
            run_id="legacy-run",
            pd_label="moved-v5",
            model_id="v5",
            status=S.RECONSTRUCTED,
            source_id="neon_legacy",
            storage=D.NEON_ONLY,
        ),
        market(G_MOVED, "spread"),
        market(G_MOVED, "total"),
        make_entry(
            G_MOVED,
            K.RESULT,
            S.ORIGINAL_PUBLISHED,
            result_present=True,
            label="moved-res",
        ),
        make_entry(
            G_MOVED,
            K.GRADE,
            S.ORIGINAL_PUBLISHED,
            grade_present=True,
            label="moved-grade",
        ),
        make_entry(
            G_MOVED,
            K.SOURCE,
            S.ORIGINAL_PUBLISHED,
            artifact_role="revision_pin",
            digest_verified=True,
            cutoff_at="2026-09-01T00:00:00+00:00",
            label="moved-pin",
        ),
        make_entry(
            G_MOVED,
            K.SOURCE,
            S.ORIGINAL_PUBLISHED,
            artifact_role="model_digest",
            digest_verified=True,
            label="moved-model",
        ),
        make_entry(
            G_MOVED,
            K.SOURCE,
            S.ORIGINAL_PUBLISHED,
            artifact_role="freeze_receipt",
            digest_verified=True,
            label="moved-freeze",
        ),
        # G_FLIPPED: entry recorded in the flipped orientation, spread-only market.
        forecast(G_FLIPPED, "rel-b", pd_label="flip", orientation="flipped"),
        market(G_FLIPPED, "spread"),
        # G_ALIAS: same key, different prediction digests (genuine conflict).
        forecast(G_ALIAS, "rel-a", pd_label="alias-1"),
        forecast(
            G_ALIAS,
            "rel-b",
            pd_label="alias-2",
            source_id="neon_release",
            storage=D.NEON_ONLY,
        ),
        # G_NEUTRAL_FCS: no forecast anywhere; market present.
        market(G_NEUTRAL_FCS, "spread"),
        market(G_NEUTRAL_FCS, "total"),
        # G_PLAIN: forecast only in a fragile legacy location.
        forecast(
            G_PLAIN,
            None,
            run_id="legacy-run",
            pd_label="plain",
            model_id="v5",
            status=S.RECONSTRUCTED,
            source_id="neon_legacy",
            storage=D.LOCAL_ONLY,
        ),
        # Historical: research reconstruction (local), partial market, result.
        forecast(
            G_HIST_FBS,
            "backtest-1",
            pd_label="hist",
            status=S.RECONSTRUCTED,
            source_id="research_csv",
            storage=D.LOCAL_ONLY,
        ),
        market(
            G_HIST_FBS,
            "spread",
            status=S.RAW_INPUTS_ONLY,
            line_tag="cfbd_retrospective",
        ),
        market(G_HIST_FBS, "total"),
        market(G_HIST_FCS, "spread"),
        make_entry(
            G_HIST_FBS,
            K.RESULT,
            S.RAW_INPUTS_ONLY,
            source_id="lake",
            storage=D.LAKE,
            result_present=True,
            label="hist-res",
        ),
        # Evidence for a game outside the universe.
        forecast(G_ORPHAN, "rel-a", pd_label="orphan"),
    ]
    inspections = [
        SourceInspection(
            "release_archive",
            Category.FORECAST,
            frozenset({2026}),
            True,
            D.LOCKED_ARCHIVE,
        ),
        SourceInspection(
            "neon_release", Category.FORECAST, frozenset({2026}), True, D.NEON_ONLY
        ),
        SourceInspection(
            "neon_legacy",
            Category.FORECAST,
            frozenset({2026}),
            False,
            D.NEON_ONLY,
            reason="not_reachable",
        ),
        SourceInspection(
            "lake", Category.MARKET, frozenset({2025, 2026}), True, D.LAKE
        ),
        SourceInspection(
            "lake", Category.RESULT_AND_GRADING, frozenset({2025, 2026}), True, D.LAKE
        ),
    ]
    applicable: ApplicableSources = {
        (Category.FORECAST, 2026): FORECAST_SOURCES,
        (Category.MARKET, 2026): frozenset({"lake"}),
        (Category.MARKET, 2025): frozenset({"lake"}),
        (Category.RESULT_AND_GRADING, 2026): frozenset({"lake"}),
        (Category.RESULT_AND_GRADING, 2025): frozenset({"lake"}),
    }
    return World(versions, entries, inspections, applicable)
