"""Pure logic for the Step 1.4 game-level coverage inventory (no I/O, no network).

Contract: ``docs/plans/2026-12-21/game-coverage-inventory.md``. Source adapters (a later
module) read sources and hand this module identity-keyed ``EvidenceEntry`` records and
``SourceInspection`` records; this module never sees outcome values.

Public API
----------
Enums: ``EvidenceStatus``, ``Category``, ``EvidenceKind``, ``StorageDurability``,
``LineTag``, ``LineSnapshotPolicy`` / ``REGISTERED_CAPTURE_POLICY``; ``status_for_phase_f_tier(tier)`` maps Phase F tier names to statuses.

Universe::

    ScheduleVersion(version, rows)                 # rows: mappings of normalized games
    schedule_version_from_frame(version, frame)    # frame from normalize_fbs_involved_games
    schedule_version_from_records(version, raw)    # runs normalize_fbs_involved_games
    build_game_universe(schedule_versions, *, canon=canonical_team) -> GameUniverse

Evidence::

    EvidenceEntry(season=, game_id=, status=, kind=, locator=, source_id=, storage=, ...)
    SourceInspection(source_id, category, seasons, complete, storage, reason=None)
    attach_evidence(universe, entries, inspections) -> AttachedEvidence
    derive_game(...) / derive_all(attached, applicable_sources, forecast_seasons)

Outputs::

    find_conflicts(attached) -> (conflicts, legitimate_differences)
    build_matrices(attached, derivations) -> {scope: {matrix_name: matrix}}
    reconcile_matrices(matrices, universe_totals)  # raises CoverageReconciliationError
    build_inventory(schedule_versions, entries, inspections, applicable_sources, ...)
    build_inventory_document(attached, applicable_sources, ...)
    canonical_json(document), render_report_markdown(document)

Outcome-blind guards::

    OUTCOME_BEARING_COLUMNS / _DATASETS / _TABLES, ForbiddenReadError,
    assert_projectable(columns), assert_value_readable(source),
    assert_outcome_blind_json(text, forbidden_secrets=()), assert_outcome_blind_text(text)

Conventions: ``ApplicableSources`` maps ``(category, season)`` to the source ids that must be
completely inspected before a game can be globally ``MISSING``; any applicable source not
completely inspected makes the derived status ``NOT_VERIFIED`` and names the source ids.
Orientation is relative to the identity (the latest schedule version's home/away). Every
diagnostic carries reason codes only, never paths, values or matched text.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, fields
from enum import StrEnum
from itertools import combinations
from typing import Any

import pandas as pd

from cks_picks_cfb.preseason_features import canonical_team
from cks_picks_cfb.season.archive.errors import ArchiveValidationError
from cks_picks_cfb.season.archive.inventory import assert_sanitized_inventory_json

SCHEMA = "game_coverage_inventory_v1"
DEFAULT_FORECAST_SEASONS = frozenset({2026})
CFP_POPULATION = "cfp_2026"
POPULATIONS = ("fbs_fbs", "fbs_fcs", "unresolved", CFP_POPULATION)


class EvidenceStatus(StrEnum):
    ORIGINAL_PUBLISHED = "ORIGINAL_PUBLISHED"
    VERIFIED_EQUIVALENT_COPY = "VERIFIED_EQUIVALENT_COPY"
    RECONSTRUCTED = "RECONSTRUCTED"
    RAW_INPUTS_ONLY = "RAW_INPUTS_ONLY"
    MISSING = "MISSING"
    NOT_VERIFIED = "NOT_VERIFIED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


# Summary precedence, best first. The first four are positive evidence.
STATUS_PRIORITY = tuple(EvidenceStatus)
POSITIVE_STATUSES = frozenset(STATUS_PRIORITY[:4])


class Category(StrEnum):
    IDENTITY = "identity"
    FORECAST = "forecast"
    MARKET = "market"
    RESULT_AND_GRADING = "result_and_grading"
    REPRODUCIBILITY = "reproducibility"


class EvidenceKind(StrEnum):
    FORECAST = "forecast"
    MARKET = "market"
    RESULT = "result"
    GRADE = "grade"
    CORRECTION = "correction"
    SOURCE = "source"


class StorageDurability(StrEnum):
    LOCKED_ARCHIVE = "locked_archive"
    GIT = "git"
    LAKE = "lake"
    NEON_ONLY = "neon_only"
    LOCAL_ONLY = "local_only"
    EXPIRING_ACTIONS_ARTIFACT = "expiring_actions_artifact"


class LineTag(StrEnum):
    RETAINED_PREKICKOFF = "retained_prekickoff"
    CFBD_RETROSPECTIVE = "cfbd_retrospective"
    PROVENANCE_UNVERIFIED = "provenance_unverified"


DIVERGENT_FORECAST = "divergent_forecast"
PRECISION_EXPLAINED = "precision_explained"
PRECISION_UNRESOLVED = "precision_unresolved"
KNOWN_NON_CFBD_PROVIDERS = frozenset({"the_odds_api"})
CFBD_PROVIDER = "cfbd"
RETROSPECTIVE_SOURCES = frozenset({"betting_lines"})


@dataclass(frozen=True)
class LineSnapshotPolicy:
    """Whether the line source retains pre-kickoff snapshots (A1 item 7).

    ``ref`` names the registered policy document the claim rests on.
    """

    retained_snapshots: bool
    ref: str | None = None


REGISTERED_CAPTURE_POLICY = LineSnapshotPolicy(
    True, ref="docs/modeling/record_methodology.md#market-precedence-and-settlement"
)


def _aware_utc(value: Any) -> pd.Timestamp | None:
    """Parse a datetime or ISO string; naive or unparseable values yield ``None``."""
    if value is None or value == "":
        return None
    try:
        ts = pd.Timestamp(value)
    except (ValueError, TypeError):
        return None
    if pd.isna(ts) or ts.tzinfo is None:
        return None
    return ts.tz_convert("UTC")


def classify_line_tag(
    provider_source: str | None,
    captured_at: Any,
    kickoff: Any,
    policy: LineSnapshotPolicy,
    *,
    fetched_at: Any = None,
) -> LineTag:
    """Tag one market line's provenance (A1 item 7).

    ``betting_lines`` is always retrospective. ``the_odds_api`` or ``cfbd`` rows are
    ``retained_prekickoff`` only under a retaining policy when both the row time
    (``captured_at``) and the registered capture ``fetched_at`` are strictly before kickoff.
    ``cfbd`` captured at or after kickoff is retrospective. Everything else (missing or
    naive times, unknown or ``legacy_cfbd_export`` provider, missing ``fetched_at``,
    post-kickoff fetch) is ``provenance_unverified``. Timestamps may be tz-aware datetimes
    or ISO strings; a naive timestamp is unparseable.
    """
    source = (provider_source or "").strip().lower()
    if source in RETROSPECTIVE_SOURCES:
        return LineTag.CFBD_RETROSPECTIVE
    captured, start = _aware_utc(captured_at), _aware_utc(kickoff)
    if captured is None or start is None:
        return LineTag.PROVENANCE_UNVERIFIED
    if source == CFBD_PROVIDER and captured >= start:
        return LineTag.CFBD_RETROSPECTIVE
    if (
        source in KNOWN_NON_CFBD_PROVIDERS | {CFBD_PROVIDER}
        and policy.retained_snapshots
    ):
        fetched = _aware_utc(fetched_at)
        if fetched is not None and captured < start and fetched < start:
            return LineTag.RETAINED_PREKICKOFF
    return LineTag.PROVENANCE_UNVERIFIED


FRAGILE_STORAGE = frozenset(
    {
        StorageDurability.NEON_ONLY,
        StorageDurability.LOCAL_ONLY,
        StorageDurability.EXPIRING_ACTIONS_ARTIFACT,
    }
)
KIND_CATEGORY = {
    EvidenceKind.FORECAST: Category.FORECAST,
    EvidenceKind.MARKET: Category.MARKET,
    EvidenceKind.RESULT: Category.RESULT_AND_GRADING,
    EvidenceKind.GRADE: Category.RESULT_AND_GRADING,
    EvidenceKind.CORRECTION: Category.RESULT_AND_GRADING,
    EvidenceKind.SOURCE: Category.REPRODUCIBILITY,
}
MARKET_TARGETS = ("spread", "total")
ORIENTATIONS = ("as_identity", "flipped")
PHASE_F_TIER_STATUS = {
    "tier1_direct_production_rows": EvidenceStatus.ORIGINAL_PUBLISHED,
    "tier2_digest_verified_equivalent": EvidenceStatus.VERIFIED_EQUIVALENT_COPY,
    "tier3_reconstructed_verified": EvidenceStatus.RECONSTRUCTED,
}
ROLE_REVISION_PIN = "revision_pin"
ROLE_MODEL_DIGEST = "model_digest"
ROLE_FREEZE_RECEIPT = "freeze_receipt"
_SHA256 = re.compile(r"[0-9a-f]{64}")


class CoverageReconciliationError(ArchiveValidationError):
    """A matrix failed reconciliation; the message is a reason code only."""


def status_for_phase_f_tier(tier: str) -> EvidenceStatus:
    try:
        return PHASE_F_TIER_STATUS[tier]
    except KeyError:
        raise ArchiveValidationError("unknown_phase_f_tier") from None


def best_status(statuses: Iterable[EvidenceStatus]) -> EvidenceStatus:
    return min(statuses, key=STATUS_PRIORITY.index)


# --------------------------------------------------------------------------- universe


@dataclass(frozen=True)
class ScheduleVersion:
    version: str
    rows: Sequence[Mapping[str, Any]]


def schedule_version_from_frame(version: str, frame: pd.DataFrame) -> ScheduleVersion:
    """Wrap an already-normalized ``normalize_fbs_involved_games`` frame."""
    return ScheduleVersion(version, frame.to_dict("records"))


def schedule_version_from_records(
    version: str, records: Sequence[Mapping[str, Any]], **kwargs: Any
) -> ScheduleVersion:
    """Normalize raw CFBD game records with the existing FBS-involved scope rule."""
    from cks_picks_cfb.data.silver.builders import normalize_fbs_involved_games

    return schedule_version_from_frame(
        version, normalize_fbs_involved_games(records, **kwargs)
    )


def _clean(value: Any) -> Any:
    if value is None or (not isinstance(value, (list, dict)) and pd.isna(value)):
        return None
    return value.isoformat() if hasattr(value, "isoformat") else value


@dataclass(frozen=True)
class ScheduleRevision:
    version: str
    week: int
    orientation: str  # as_identity | flipped | team_mismatch
    home_team: str
    away_team: str
    alias_renamed: bool  # raw names differ from canonical names (not a flip)


@dataclass(frozen=True)
class GameIdentity:
    season: int
    week: int
    game_id: int
    universe_source: str
    population: str
    home_team_id: str
    away_team_id: str
    home_team: str
    away_team: str
    neutral_site: bool
    kickoff: str | None
    schedule_revisions: tuple[ScheduleRevision, ...]
    season_type: str | None = None  # regular | postseason | None (not carried)

    @property
    def key(self) -> tuple[int, int]:
        return (self.season, self.game_id)


@dataclass(frozen=True)
class GameUniverse:
    games: Mapping[tuple[int, int], GameIdentity]
    conflicts: tuple[dict[str, Any], ...]


def _team_id(row: Mapping[str, Any], side: str, name: str) -> str:
    value = _clean(row.get(f"{side}_id"))
    return str(int(value)) if value is not None else name


def build_game_universe(
    schedule_versions: Sequence[ScheduleVersion],
    *,
    canon: Callable[[object], str | None] = canonical_team,
) -> GameUniverse:
    """One identity per (season, game_id); the latest version carrying the game wins."""
    per_game: dict[tuple[int, int], list[tuple[str, Mapping[str, Any]]]] = defaultdict(
        list
    )
    conflicts: list[dict[str, Any]] = []
    for sv in schedule_versions:
        seen: set[tuple[int, int]] = set()
        for row in sv.rows:
            key = (int(row["season"]), int(row["game_id"]))
            if key in seen:
                conflicts.append(
                    {
                        "kind": "duplicate_identity",
                        "season": key[0],
                        "game_id": key[1],
                        "reasons": ["duplicate_within_schedule_version"],
                    }
                )
                continue
            seen.add(key)
            per_game[key].append((sv.version, row))
    games: dict[tuple[int, int], GameIdentity] = {}
    for key, versions in sorted(per_game.items()):
        final_version, final = versions[-1]
        home, away = canon(final["home_team"]), canon(final["away_team"])
        revisions = []
        for version, row in versions:
            rh, ra = canon(row["home_team"]), canon(row["away_team"])
            orientation = (
                "as_identity"
                if (rh, ra) == (home, away)
                else "flipped"
                if (rh, ra) == (away, home)
                else "team_mismatch"
            )
            raw = (str(row["home_team"]).strip(), str(row["away_team"]).strip())
            revisions.append(
                ScheduleRevision(
                    version, int(row["week"]), orientation, rh, ra, raw != (rh, ra)
                )
            )
        games[key] = GameIdentity(
            season=key[0],
            week=int(final["week"]),
            game_id=key[1],
            universe_source=final_version,
            population=str(final["population"]),
            home_team_id=_team_id(final, "home", home),
            away_team_id=_team_id(final, "away", away),
            home_team=home,
            away_team=away,
            neutral_site=bool(_clean(final.get("neutral_site")) or False),
            kickoff=_clean(final.get("kickoff_utc")),
            schedule_revisions=tuple(revisions),
            season_type=_season_type(final),
        )
    return GameUniverse(games, tuple(conflicts))


def _season_type(row: Mapping[str, Any]) -> str | None:
    value = _clean(row.get("season_type"))
    return str(value).strip().casefold() if value is not None else None


def merge_overlay_universe(
    base: GameUniverse, overlay: GameUniverse
) -> tuple[GameUniverse, tuple[tuple[int, int], ...]]:
    """Add ``overlay`` identities to ``base``; an overlapping game keeps its base identity.

    The base identity (and so any publication evidence attached to its key) is never
    overwritten. Returns the merged universe and the sorted overlapping ``(season,
    game_id)`` keys, for diagnostics.
    """
    overlap = tuple(sorted(set(base.games) & set(overlay.games)))
    extra = {k: g for k, g in overlay.games.items() if k not in base.games}
    games = dict(sorted({**base.games, **extra}.items()))
    return GameUniverse(games, base.conflicts + overlay.conflicts), overlap


def season_type_counts(
    universe: GameUniverse,
) -> dict[str, dict[str, dict[str, int]]]:
    """``scope -> season -> season_type -> games``; ``none`` when the type is not carried.

    Scopes are ``all`` and each population, so regular-season and postseason coverage can
    be reported separately.
    """
    out: dict[str, dict[str, dict[str, int]]] = {}
    for scope, games in _scopes(universe).items():
        by_season: dict[str, dict[str, int]] = {}
        for g in games:
            cell = by_season.setdefault(str(g.season), {})
            label = g.season_type or "none"
            cell[label] = cell.get(label, 0) + 1
        out[scope] = {y: dict(sorted(c.items())) for y, c in sorted(by_season.items())}
    return out


# -------------------------------------------------------------------------- evidence


@dataclass(frozen=True)
class SourceInspection:
    source_id: str
    category: Category
    seasons: frozenset[int]
    complete: bool
    storage: StorageDurability
    reason: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "category", Category(self.category))
        object.__setattr__(self, "storage", StorageDurability(self.storage))
        object.__setattr__(self, "seasons", frozenset(self.seasons))
        if not self.complete and not self.reason:
            raise ArchiveValidationError("incomplete_inspection_requires_reason")


@dataclass(frozen=True)
class EvidenceEntry:
    season: int
    game_id: int
    status: EvidenceStatus
    kind: EvidenceKind
    locator: str
    source_id: str
    storage: StorageDurability
    category: Category | None = None
    sha256: str | None = None
    digest_verified: bool = False
    model_id: str | None = None
    run_id: str | None = None
    release_id: str | None = None
    created_at: str | None = None
    cutoff_at: str | None = None
    provider: str | None = None
    captured_at: str | None = None
    line_tag: LineTag | None = None
    market_snapshot_id: str | None = None
    market_target: str | None = None  # spread | total
    # Digest over the football-prediction fields only, normalized to identity orientation.
    prediction_digest: str | None = None
    result_present: bool | None = None
    grade_present: bool | None = None
    orientation: str = "as_identity"
    reason: str | None = None
    absence_evidence: str | None = None
    artifact_role: str | None = None  # revision_pin | model_digest | freeze_receipt
    # In-memory only (never serialized, printed or compared): the four football
    # prediction values the digest covers, for the A1 item 9 precision comparison.
    prediction_values: tuple[float, float, float, float] | None = field(
        default=None, repr=False, compare=False
    )
    # Evidence from the actual transformation or serialization path (a round() call,
    # a CSV format string, sqrt(variance)); a column type declaration alone is not
    # evidence. Both must be set for ``precision_explained``.
    precision_ref: str | None = None
    precision_tolerance: float | None = None  # max absolute error that path can add
    # Reason codes set by adapters when class B / class C cannot be claimed.
    class_b_blockers: tuple[str, ...] = ()
    class_c_blockers: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        def put(name: str, value: Any) -> None:
            object.__setattr__(self, name, value)

        put("status", EvidenceStatus(self.status))
        put("kind", EvidenceKind(self.kind))
        put("storage", StorageDurability(self.storage))
        put("category", KIND_CATEGORY[self.kind])
        if self.line_tag is not None:
            put("line_tag", LineTag(self.line_tag))
        if self.orientation not in ORIENTATIONS:
            raise ArchiveValidationError("invalid_orientation")
        if self.market_target not in (None, *MARKET_TARGETS):
            raise ArchiveValidationError("invalid_market_target")
        for name in ("sha256", "prediction_digest"):
            value = getattr(self, name)
            if value is not None and not _SHA256.fullmatch(value):
                raise ArchiveValidationError(f"invalid_{name}")
        if self.status is EvidenceStatus.MISSING and not self.absence_evidence:
            raise ArchiveValidationError("missing_requires_absence_evidence")
        if (
            self.status in (EvidenceStatus.NOT_VERIFIED, EvidenceStatus.NOT_APPLICABLE)
            and not self.reason
        ):
            raise ArchiveValidationError("status_requires_reason")
        if self.status is EvidenceStatus.VERIFIED_EQUIVALENT_COPY and not (
            self.sha256 and self.digest_verified
        ):
            raise ArchiveValidationError("equivalent_copy_requires_verified_digest")

    @property
    def key(self) -> tuple[int, int]:
        return (self.season, self.game_id)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for f in fields(self):
            value = getattr(self, f.name)
            if f.name == "prediction_values" or value in (None, ()):
                continue
            if f.name not in ("season", "game_id"):
                out[f.name] = (
                    value.value
                    if isinstance(value, StrEnum)
                    else list(value)
                    if isinstance(value, tuple)
                    else value
                )
        return out


@dataclass(frozen=True)
class AttachedEvidence:
    universe: GameUniverse
    entries: Mapping[tuple[int, int], tuple[EvidenceEntry, ...]]
    orphans: tuple[EvidenceEntry, ...]
    inspections: tuple[SourceInspection, ...]


def attach_evidence(
    universe: GameUniverse,
    entries: Iterable[EvidenceEntry],
    inspections: Iterable[SourceInspection] = (),
) -> AttachedEvidence:
    """Key entries by (season, game_id); keep all; route unknown games to orphans."""
    attached: dict[tuple[int, int], list[EvidenceEntry]] = defaultdict(list)
    orphans = []
    for entry in entries:
        (attached[entry.key] if entry.key in universe.games else orphans).append(entry)
    return AttachedEvidence(
        universe,
        {k: tuple(v) for k, v in attached.items()},
        tuple(orphans),
        tuple(inspections),
    )


# ------------------------------------------------------------------------ derivation

ApplicableSources = Mapping[tuple[Category, int], frozenset[str]]


@dataclass(frozen=True)
class GameDerivation:
    summary: Mapping[Category, EvidenceStatus]
    explanations: Mapping[Category, str]
    absent_sources: Mapping[Category, tuple[str, ...]]
    publication_evidence: bool  # class A
    pit_reconstruction_capability: bool  # class B
    prospective_freeze: bool  # class C
    class_b_reasons: tuple[str, ...] = ()  # why class B is false (empty when true)
    class_c_reasons: tuple[str, ...] = ()  # why class C is false (empty when true)


def _category_entries(
    entries: Sequence[EvidenceEntry], category: Category
) -> list[EvidenceEntry]:
    return [e for e in entries if e.category == category]


def _derive_category(
    identity: GameIdentity,
    category: Category,
    entries: Sequence[EvidenceEntry],
    complete: Mapping[tuple[Category, int], set[str]],
    applicable: ApplicableSources,
    forecast_seasons: frozenset[int],
) -> tuple[EvidenceStatus, str | None, tuple[str, ...]]:
    here = _category_entries(entries, category)
    covered = set(complete.get((category, identity.season), ())) | {
        e.source_id for e in here if e.status is EvidenceStatus.MISSING
    }
    absent = tuple(
        sorted(
            s
            for s in covered
            if not any(
                e.source_id == s and e.status is not EvidenceStatus.MISSING
                for e in here
            )
        )
    )
    positive = [e.status for e in here if e.status in POSITIVE_STATUSES]
    if category is Category.IDENTITY:
        return EvidenceStatus.RAW_INPUTS_ONLY, None, absent
    if positive:
        return best_status(positive), None, absent
    if category is Category.FORECAST and identity.season not in forecast_seasons:
        return EvidenceStatus.NOT_APPLICABLE, "e1_forecast_scope_is_2026_only", absent
    if any(e.status is EvidenceStatus.NOT_VERIFIED for e in here):
        return EvidenceStatus.NOT_VERIFIED, "entries_not_verified", absent
    if here and all(e.status is EvidenceStatus.NOT_APPLICABLE for e in here):
        return EvidenceStatus.NOT_APPLICABLE, "entries_not_applicable", absent
    needed = set(applicable.get((category, identity.season), ()))
    if needed and needed <= covered:
        return EvidenceStatus.MISSING, None, absent
    if not needed:
        return EvidenceStatus.NOT_VERIFIED, "no_applicable_sources_registered", absent
    names = ",".join(sorted(needed - covered))
    return (
        EvidenceStatus.NOT_VERIFIED,
        f"applicable_sources_not_completely_inspected:{names}",
        absent,
    )


def derive_game(
    identity: GameIdentity,
    entries: Sequence[EvidenceEntry],
    complete: Mapping[tuple[Category, int], set[str]],
    applicable: ApplicableSources,
    forecast_seasons: frozenset[int] = DEFAULT_FORECAST_SEASONS,
    universe_incomplete: Mapping[int, str] | None = None,
) -> GameDerivation:
    summary, explanations, absent = {}, {}, {}
    for category in Category:
        status, why, gone = _derive_category(
            identity, category, entries, complete, applicable, forecast_seasons
        )
        summary[category] = status
        if why and status in (
            EvidenceStatus.NOT_VERIFIED,
            EvidenceStatus.NOT_APPLICABLE,
        ):
            explanations[category] = why
        if gone:
            absent[category] = gone
    if universe_incomplete and identity.season in universe_incomplete:
        summary[Category.IDENTITY] = EvidenceStatus.NOT_VERIFIED
        explanations[Category.IDENTITY] = (
            f"universe_incomplete:{universe_incomplete[identity.season]}"
        )
    in_scope = identity.season in forecast_seasons
    sources = [e for e in entries if e.kind is EvidenceKind.SOURCE]
    class_b = _derive_class_b(entries, sources)
    class_c = _derive_class_c(sources, in_scope)
    return GameDerivation(
        summary,
        explanations,
        absent,
        publication_evidence=in_scope
        and any(
            e.kind is EvidenceKind.FORECAST
            and e.status
            in (
                EvidenceStatus.ORIGINAL_PUBLISHED,
                EvidenceStatus.VERIFIED_EQUIVALENT_COPY,
            )
            for e in entries
        ),
        pit_reconstruction_capability=not class_b,
        prospective_freeze=not class_c,
        class_b_reasons=class_b,
        class_c_reasons=class_c,
    )


def _sound(e: EvidenceEntry) -> bool:
    return e.status in POSITIVE_STATUSES and e.digest_verified


def _utc(value: str | None) -> pd.Timestamp | None:
    if not value:
        return None
    try:
        ts = pd.Timestamp(value)
    except (ValueError, TypeError):
        return None
    if pd.isna(ts):
        return None
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


def _cutoff_reason(forecast: EvidenceEntry | None) -> str | None:
    cutoff = _utc(forecast.cutoff_at) if forecast else None
    if cutoff is None:
        return "class_b_cutoff_missing"
    created = _utc(forecast.created_at)
    if created is None:
        return "class_b_creation_time_missing"
    return "class_b_cutoff_after_creation" if cutoff > created else None


def _artifact_reasons(
    pins: Sequence[EvidenceEntry], models: Sequence[EvidenceEntry]
) -> set[str]:
    reasons: set[str] = set()
    if not pins:
        reasons.add("class_b_no_pins")
    if not models:
        reasons.add("class_b_no_models")
    for label, group in (("pin", pins), ("model", models)):
        for e in group:
            if not _sound(e):
                reasons.add(f"class_b_{label}_not_digest_verified")
            reasons.update(f"class_b_{label}_blocked:{b}" for b in e.class_b_blockers)
    return reasons


def _derive_class_b(
    entries: Sequence[EvidenceEntry], sources: Sequence[EvidenceEntry]
) -> tuple[str, ...]:
    """Reason codes keeping class B false; empty means class B holds.

    Class B holds for a game when some positive forecast has a registered cutoff not after
    its creation and every revision pin and model artifact tied to that forecast's
    run/release (artifacts without a run/release apply to all) is streamed-hash verified
    and unblocked. Reasons are the union over all candidate forecasts when none passes.
    """
    forecasts: list[EvidenceEntry | None] = [
        e
        for e in entries
        if e.kind is EvidenceKind.FORECAST and e.status in POSITIVE_STATUSES
    ] or [None]
    all_reasons: set[str] = set()
    for f in forecasts:

        def tied(e: EvidenceEntry, f: EvidenceEntry | None = f) -> bool:
            return f is None or all(
                getattr(e, a) in (None, getattr(f, a)) for a in ("run_id", "release_id")
            )

        pins = [e for e in sources if e.artifact_role == ROLE_REVISION_PIN and tied(e)]
        models = [
            e for e in sources if e.artifact_role == ROLE_MODEL_DIGEST and tied(e)
        ]
        reasons = _artifact_reasons(pins, models)
        if (why := _cutoff_reason(f)) is not None:
            reasons.add(why)
        if not reasons:
            return ()
        all_reasons |= reasons
    return tuple(sorted(all_reasons))


def _derive_class_c(
    sources: Sequence[EvidenceEntry], in_scope: bool
) -> tuple[str, ...]:
    """Reason codes keeping class C false; empty means a verified, unblocked receipt."""
    if not in_scope:
        return ("class_c_out_of_scope",)
    receipts = [e for e in sources if e.artifact_role == ROLE_FREEZE_RECEIPT]
    if not receipts:
        return ("class_c_no_receipt",)
    reasons: set[str] = set()
    for e in receipts:
        found = set()
        if not _sound(e):
            found.add("class_c_receipt_not_digest_verified")
        found.update(f"class_c_receipt_blocked:{b}" for b in e.class_c_blockers)
        if not found:
            return ()
        reasons |= found
    return tuple(sorted(reasons))


def derive_all(
    attached: AttachedEvidence,
    applicable_sources: ApplicableSources,
    forecast_seasons: frozenset[int] = DEFAULT_FORECAST_SEASONS,
    universe_incomplete: Mapping[int, str] | None = None,
) -> dict[tuple[int, int], GameDerivation]:
    complete: dict[tuple[Category, int], set[str]] = defaultdict(set)
    for ins in attached.inspections:
        if ins.complete:
            for season in ins.seasons:
                complete[(ins.category, season)].add(ins.source_id)
    return {
        key: derive_game(
            identity,
            attached.entries.get(key, ()),
            complete,
            applicable_sources,
            forecast_seasons,
            universe_incomplete,
        )
        for key, identity in attached.universe.games.items()
    }


# -------------------------------------------------------------------------- conflicts


def _duplicate_key(e: EvidenceEntry) -> tuple:
    return (
        e.source_id,
        e.kind,
        e.run_id,
        e.release_id,
        e.model_id,
        e.provider,
        e.market_snapshot_id,
        e.market_target,
        e.artifact_role,
    )


def _forecast_key(e: EvidenceEntry) -> tuple:
    return (e.model_id, e.cutoff_at, e.market_snapshot_id, e.orientation)


def _identity_differs(a: EvidenceEntry, b: EvidenceEntry) -> bool:
    return any(
        x is not None and y is not None and x != y
        for x, y in ((a.model_id, b.model_id), (a.run_id, b.run_id))
    )


def _max_abs_difference(a: EvidenceEntry, b: EvidenceEntry) -> float | None:
    if a.prediction_values is None or b.prediction_values is None:
        return None
    return max(
        (abs(x - y) for x, y in zip(a.prediction_values, b.prediction_values)),
        default=0.0,
    )


def _tolerance(a: EvidenceEntry, b: EvidenceEntry) -> float | None:
    found = [t for t in (a.precision_tolerance, b.precision_tolerance) if t is not None]
    return max(found) if found else None


def precision_refs(a: EvidenceEntry, b: EvidenceEntry) -> list[str]:
    return sorted({r for r in (a.precision_ref, b.precision_ref) if r})


def classify_digest_mismatch(a: EvidenceEntry, b: EvidenceEntry) -> str:
    """Classify two entries whose prediction digests differ (A1 item 9).

    ``divergent_forecast``: recorded model or run identity differs, or values differ by
    more than a documented tolerance. ``precision_explained``: a documented evidence ref
    and tolerance exist and all values are within it. Otherwise ``precision_unresolved``.
    There is no default rounding rule: without documented tolerance nothing is explained.
    """
    tolerance, spread = _tolerance(a, b), _max_abs_difference(a, b)
    if _identity_differs(a, b):
        return DIVERGENT_FORECAST
    if tolerance is None or spread is None:
        return PRECISION_UNRESOLVED
    if spread > tolerance:
        return DIVERGENT_FORECAST
    return PRECISION_EXPLAINED if precision_refs(a, b) else PRECISION_UNRESOLVED


_KEY_REASONS = (
    "model_version",
    "forecast_cutoff",
    "market_snapshot",
    "administrative_orientation",
)


def find_conflicts(
    attached: AttachedEvidence,
    forecast_seasons: frozenset[int] = DEFAULT_FORECAST_SEASONS,
    derivations: Mapping[tuple[int, int], GameDerivation] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (conflicts, legitimate_differences); reason codes only, compared by digest."""
    merged: dict[tuple[str, int, int], set[str]] = defaultdict(set)
    legit: list[dict[str, Any]] = []

    def add(kind: str, key: tuple[int, int], *reasons: str) -> None:
        merged[(kind, *key)].update(reasons)

    for key, identity in attached.universe.games.items():
        entries = attached.entries.get(key, ())
        dupes = defaultdict(int)
        for e in entries:
            dupes[_duplicate_key(e)] += 1
        if any(n > 1 for n in dupes.values()):
            add("duplicate_record", key, "same_source_run_or_release")
        flipped = any(r.orientation == "flipped" for r in identity.schedule_revisions)
        if flipped:
            add("orientation_flip", key, "schedule_revision_flip")
        if any(e.orientation == "flipped" for e in entries):
            add("orientation_flip", key, "entry_orientation_flip")

        forecasts = [
            e
            for e in entries
            if e.kind is EvidenceKind.FORECAST
            and e.status in POSITIVE_STATUSES
            and e.prediction_digest
        ]
        members: dict[tuple, list[EvidenceEntry]] = defaultdict(list)
        for e in forecasts:
            members[_forecast_key(e)].append(e)
        for group in members.values():
            for a, b in combinations(group, 2):
                if a.prediction_digest == b.prediction_digest:
                    continue
                verdict = classify_digest_mismatch(a, b)
                add(verdict, key, f"prediction_digest_differs_{verdict}")
                if verdict == PRECISION_EXPLAINED:
                    add(
                        verdict,
                        key,
                        *(f"precision_ref:{r}" for r in precision_refs(a, b)),
                    )
        groups = {k: {e.prediction_digest for e in v} for k, v in members.items()}
        reasons: set[str] = set()
        for (ka, da), (kb, db) in combinations(sorted(groups.items(), key=repr), 2):
            if da != db:
                reasons |= {r for r, x, y in zip(_KEY_REASONS, ka, kb) if x != y}
        if reasons:
            legit.append(
                {
                    "season": key[0],
                    "game_id": key[1],
                    "reasons": sorted(reasons),
                }
            )

        if identity.season in forecast_seasons and not any(
            e.kind is EvidenceKind.FORECAST and e.status in POSITIVE_STATUSES
            for e in entries
        ):
            status = (
                derivations[key].summary[Category.FORECAST] if derivations else None
            )
            add(
                "no_forecast_any_source",
                key,
                f"forecast_{(status or 'absent').lower()}",
            )
        have = {
            e.market_target
            for e in entries
            if e.kind is EvidenceKind.MARKET and e.status in POSITIVE_STATUSES
        }
        for target in MARKET_TARGETS:
            if target not in have:
                add("incomplete_market", key, f"target_{target}")
        for category in (
            Category.FORECAST,
            Category.MARKET,
            Category.RESULT_AND_GRADING,
        ):
            places = {
                e.storage
                for e in entries
                if e.category == category and e.status in POSITIVE_STATUSES
            }
            if places and places <= FRAGILE_STORAGE:
                add(
                    "single_location",
                    key,
                    f"{category.value}_{'_'.join(sorted(places))}",
                )
    conflicts = list(attached.universe.conflicts) + [
        {"kind": k, "season": y, "game_id": g, "reasons": sorted(r)}
        for (k, y, g), r in merged.items()
    ]
    return conflicts, legit


# ------------------------------------------------------------------------- matrices


def _zero_counts() -> dict[str, int]:
    return {s.value: 0 for s in EvidenceStatus}


def _scopes(universe: GameUniverse) -> dict[str, list[GameIdentity]]:
    games = list(universe.games.values())
    scopes = {"all": games}
    for population in sorted({g.population for g in games}):
        scopes[population] = [g for g in games if g.population == population]
    return scopes


def _season_week(
    games: Sequence[GameIdentity],
    derivations: Mapping[tuple[int, int], GameDerivation],
    incomplete: Mapping[int, str],
) -> dict[str, Any]:
    cells: dict[tuple[int, int, str], dict[str, Any]] = {}
    for g in games:
        for category in Category:
            cell = cells.setdefault(
                (g.season, g.week, category.value),
                {
                    "season": g.season,
                    "week": g.week,
                    "category": category.value,
                    "counts": _zero_counts(),
                    "universe_total": 0,
                    "universe_incomplete": g.season in incomplete,
                },
            )
            cell["counts"][derivations[g.key].summary[category].value] += 1
            cell["universe_total"] += 1
    return {
        "matrix": "season_week_category",
        "counting": "unique_games",
        "axes": ["season", "week", "category"],
        "unique_games": len(games),
        "cells": [cells[k] for k in sorted(cells)],
    }


def _overlapping(
    name: str,
    games: Sequence[GameIdentity],
    attached: AttachedEvidence,
    derivations: Mapping[tuple[int, int], GameDerivation],
    group_of: Callable[[EvidenceEntry], str],
    incomplete: Mapping[int, str],
) -> dict[str, Any]:
    cells, overlap = [], {}
    for category in Category:
        groups: dict[str, dict[str, Any]] = {}
        memberships = defaultdict(int)
        for g in games:
            by_group: dict[str, list[EvidenceStatus]] = defaultdict(list)
            for e in _category_entries(attached.entries.get(g.key, ()), category):
                by_group[group_of(e)].append(e.status)
            if not by_group:
                by_group["none"].append(derivations[g.key].summary[category])
            memberships[g.key] = len(by_group)
            for group, statuses in by_group.items():
                cell = groups.setdefault(
                    group,
                    {
                        "group": group,
                        "category": category.value,
                        "counts": _zero_counts(),
                        "group_total": 0,
                    },
                )
                cell["counts"][best_status(statuses).value] += 1
                cell["group_total"] += 1
        cells += [groups[k] for k in sorted(groups)]
        total = sum(c["group_total"] for c in groups.values())
        overlap[category.value] = {
            "sum_of_group_totals": total,
            "unique_games": len(games),
            "union_games": len(memberships),
            "extra_memberships": total - len(memberships),
            "multi_group_games": sum(1 for n in memberships.values() if n > 1),
        }
    return {
        "matrix": name,
        "counting": "overlapping_groups",
        "axes": ["group", "category"],
        "unique_games": len(games),
        "universe_incomplete_seasons": sorted(
            {g.season for g in games} & set(incomplete)
        ),
        "overlap": overlap,
        "cells": cells,
    }


def build_matrices(
    attached: AttachedEvidence,
    derivations: Mapping[tuple[int, int], GameDerivation],
    universe_incomplete: Mapping[int, str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Matrices for ``all`` and each population, each built from its own games."""
    incomplete = universe_incomplete or {}
    out = {}
    for scope, games in _scopes(attached.universe).items():
        out[scope] = {
            "season_week_category": _season_week(games, derivations, incomplete),
            "model_version_category": _overlapping(
                "model_version_category",
                games,
                attached,
                derivations,
                lambda e: e.model_id or "no_model_id",
                incomplete,
            ),
            "storage_category": _overlapping(
                "storage_category",
                games,
                attached,
                derivations,
                lambda e: e.storage.value,
                incomplete,
            ),
        }
    return out


def reconcile_matrices(
    matrices: Mapping[str, Mapping[str, Mapping[str, Any]]],
    universe_totals: Mapping[str, int],
    universe_incomplete: Mapping[int, str] | None = None,
) -> dict[str, str]:
    """Raise ``CoverageReconciliationError`` (reason code only) on any mismatch.

    Returns each season's claim: ``reconciled`` or ``not_claimed`` for a season whose
    universe source was unreadable (``universe_incomplete``). The arithmetic checks run on
    the games that exist; no reconciliation claim is made for a flagged season.
    """
    incomplete = universe_incomplete or {}

    def need(ok: bool, code: str) -> None:
        if not ok:
            raise CoverageReconciliationError(code)

    need(set(matrices) == set(universe_totals), "scope_set_mismatch")
    populations = [s for s in universe_totals if s != "all"]
    need(
        sum(universe_totals[s] for s in populations) == universe_totals["all"],
        "population_totals_do_not_sum_to_all",
    )
    for scope, by_name in matrices.items():
        total = universe_totals[scope]
        for matrix in by_name.values():
            need(matrix["unique_games"] == total, "unique_games_mismatch")
            for cell in matrix["cells"]:
                size = cell.get("universe_total", cell.get("group_total"))
                need(sum(cell["counts"].values()) == size, "cell_counts_do_not_sum")
        sw = by_name["season_week_category"]
        for category in Category:
            need(
                sum(
                    c["universe_total"]
                    for c in sw["cells"]
                    if c["category"] == category
                )
                == total,
                "season_week_total_mismatch",
            )
        for name in ("model_version_category", "storage_category"):
            matrix = by_name[name]
            need(matrix["counting"] == "overlapping_groups", "counting_label_mismatch")
            for category in Category:
                o = matrix["overlap"][category.value]
                sums = sum(
                    c["group_total"]
                    for c in matrix["cells"]
                    if c["category"] == category
                )
                need(sums == o["sum_of_group_totals"], "group_total_sum_mismatch")
                need(
                    o["union_games"] == total == o["unique_games"], "union_not_universe"
                )
                need(
                    o["sum_of_group_totals"] >= total
                    and o["extra_memberships"] == o["sum_of_group_totals"] - total
                    and (o["multi_group_games"] > 0) == (o["extra_memberships"] > 0)
                    and o["multi_group_games"] <= o["extra_memberships"],
                    "overlap_accounting_mismatch",
                )
    seasons = {c["season"] for c in matrices["all"]["season_week_category"]["cells"]}
    return {
        str(y): "not_claimed" if y in incomplete else "reconciled"
        for y in sorted(seasons | set(incomplete))
    }


# ----------------------------------------------------------------- outcome-blind guards

OUTCOME_BEARING_COLUMNS = frozenset(
    {
        "home_points",
        "away_points",
        "spread_result",
        "total_result",
        "result",
        "profit_units",
    }
)
OUTCOME_BEARING_DATASETS = frozenset(
    {"finals.parquet", "grades.parquet", "game_outcomes"}
)
OUTCOME_BEARING_TABLES = frozenset({"game_results", "prediction_grades"})
_ERROR_TERMS = ("mae", "rmse", "brier", "error")
_VALUE_PATTERNS = {
    "score_pair": re.compile(r"(?<![\w\-])\d{1,3}\s?[-\u2013]\s?\d{1,3}(?![\w\-])"),
    "record": re.compile(r"(?<![\w\-])\d{1,2}-\d{1,2}-\d{1,2}(?![\w\-])"),
    "outcome_word": re.compile(r"\b(win|wins|loss|losses|push|pushes)\b", re.I),
    "error_statistic": re.compile(r"\b(" + "|".join(_ERROR_TERMS) + r")\b", re.I),
}


class ForbiddenReadError(RuntimeError):
    """A read asked for an outcome-bearing column or source as values."""


class OutcomeBlindError(ArchiveValidationError):
    """Emitted output contained an outcome-bearing key or value pattern."""


def assert_projectable(columns: Iterable[str]) -> None:
    if any(c in OUTCOME_BEARING_COLUMNS for c in columns):
        raise ForbiddenReadError("forbidden_read:outcome_column")


def assert_value_readable(source: str) -> None:
    if source in OUTCOME_BEARING_DATASETS | OUTCOME_BEARING_TABLES:
        raise ForbiddenReadError("forbidden_read:outcome_source")


def assert_outcome_blind_text(text: str) -> None:
    for code, pattern in _VALUE_PATTERNS.items():
        if pattern.search(text):
            raise OutcomeBlindError(f"outcome_blind_violation:{code}")


def _walk(node: Any) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if key in OUTCOME_BEARING_COLUMNS:
                raise OutcomeBlindError("outcome_blind_violation:outcome_key")
            if key.lower() in _ERROR_TERMS:
                raise OutcomeBlindError("outcome_blind_violation:error_statistic_key")
            _walk(value)
    elif isinstance(node, list):
        for item in node:
            _walk(item)
    elif isinstance(node, str):
        assert_outcome_blind_text(node)


def assert_outcome_blind_json(text: str, forbidden_secrets: Sequence[str] = ()) -> None:
    """Fail on outcome keys at any depth or outcome value patterns; then sanitize-scan."""
    try:
        parsed = json.loads(text)
    except ValueError:
        raise OutcomeBlindError("outcome_blind_violation:unparseable_json") from None
    _walk(parsed)
    assert_sanitized_inventory_json(text, forbidden_secrets=forbidden_secrets)


# --------------------------------------------------------------------------- document


def canonical_json(document: Mapping[str, Any]) -> str:
    return (
        json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        + "\n"
    )


def _sorted_dicts(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(rows, key=lambda r: json.dumps(r, sort_keys=True))


def _game_record(
    identity: GameIdentity,
    entries: Sequence[EvidenceEntry],
    derived: GameDerivation,
) -> dict[str, Any]:
    by_kind = {
        "forecasts": EvidenceKind.FORECAST,
        "markets": EvidenceKind.MARKET,
        "results": EvidenceKind.RESULT,
        "grades": EvidenceKind.GRADE,
        "corrections": EvidenceKind.CORRECTION,
        "sources": EvidenceKind.SOURCE,
    }
    record = {
        "identity": {
            "season": identity.season,
            "week": identity.week,
            "game_id": identity.game_id,
            "universe_source": identity.universe_source,
            "population": identity.population,
            "home_team_id": identity.home_team_id,
            "away_team_id": identity.away_team_id,
            "home_team": identity.home_team,
            "away_team": identity.away_team,
            "neutral_site": identity.neutral_site,
            "kickoff": identity.kickoff,
            "season_type": identity.season_type,
            "schedule_revisions": [
                {
                    "version": r.version,
                    "week": r.week,
                    "orientation": r.orientation,
                    "home_team": r.home_team,
                    "away_team": r.away_team,
                    "alias_renamed": r.alias_renamed,
                }
                for r in identity.schedule_revisions
            ],
        },
        "category_summary": {c.value: s.value for c, s in derived.summary.items()},
        "category_explanations": {c.value: x for c, x in derived.explanations.items()},
        "source_absence": {c.value: list(s) for c, s in derived.absent_sources.items()},
        "publication_evidence": derived.publication_evidence,
        "pit_reconstruction_capability": derived.pit_reconstruction_capability,
        "prospective_freeze": derived.prospective_freeze,
        "class_b_reasons": list(derived.class_b_reasons),
        "class_c_reasons": list(derived.class_c_reasons),
    }
    for name, kind in by_kind.items():
        record[name] = _sorted_dicts(e.to_dict() for e in entries if e.kind is kind)
    return record


def build_inventory_document(
    attached: AttachedEvidence,
    applicable_sources: ApplicableSources,
    *,
    forecast_seasons: frozenset[int] = DEFAULT_FORECAST_SEASONS,
    source_digests: Mapping[str, str] | None = None,
    forbidden_secrets: Sequence[str] = (),
    universe_incomplete_reasons: Mapping[int, str] | None = None,
    line_policy: LineSnapshotPolicy | None = None,
) -> dict[str, Any]:
    incomplete = dict(universe_incomplete_reasons or {})
    derivations = derive_all(attached, applicable_sources, forecast_seasons, incomplete)
    conflicts, legit = find_conflicts(attached, forecast_seasons, derivations)
    matrices = build_matrices(attached, derivations, incomplete)
    scopes = _scopes(attached.universe)
    reconciliation = reconcile_matrices(
        matrices, {s: len(g) for s, g in scopes.items()}, incomplete
    )
    universe_seasons = {g.season for g in attached.universe.games.values()}
    class_reasons: dict[str, dict[str, int]] = {"class_b": {}, "class_c": {}}
    line_tags = {t.value: 0 for t in LineTag} | {"untagged": 0}
    for key, d in derivations.items():
        for name, reasons in (
            ("class_b", d.class_b_reasons),
            ("class_c", d.class_c_reasons),
        ):
            for r in reasons:
                class_reasons[name][r] = class_reasons[name].get(r, 0) + 1
        for e in attached.entries.get(key, ()):
            if e.kind is EvidenceKind.MARKET:
                line_tags[e.line_tag.value if e.line_tag else "untagged"] += 1
    class_reasons = {k: dict(sorted(v.items())) for k, v in class_reasons.items()}
    digests = dict(sorted((source_digests or {}).items()))
    if any(not _SHA256.fullmatch(v) for v in digests.values()):
        raise ArchiveValidationError("invalid_source_digest")
    absence = defaultdict(int)
    for key, d in derivations.items():
        for category, sources in d.absent_sources.items():
            for source in sources:
                absence[(source, category.value, key[0])] += 1
    orphans: dict[str, int] = defaultdict(int)
    for e in attached.orphans:
        orphans[e.source_id] += 1
    document = {
        "schema": SCHEMA,
        "counting_note": "season_week_category counts unique games; group matrices overlap",
        "forecast_seasons": sorted(forecast_seasons),
        "universe_totals": {s: len(g) for s, g in scopes.items()},
        "season_type_counts": season_type_counts(attached.universe),
        "universe_status": {
            "verified_seasons": sorted(universe_seasons - set(incomplete)),
            "not_verified_seasons": [
                {"season": y, "identity_status": "NOT_VERIFIED", "reason": r}
                for y, r in sorted(incomplete.items())
            ],
        },
        "reconciliation": reconciliation,
        "class_reasons": class_reasons,
        "line_tag_counts": line_tags,
        "line_snapshot_policy": (
            None
            if line_policy is None
            else {
                "retained_snapshots": line_policy.retained_snapshots,
                "ref": line_policy.ref,
            }
        ),
        "games": [
            _game_record(g, attached.entries.get(g.key, ()), derivations[g.key])
            for g in sorted(attached.universe.games.values(), key=lambda g: g.key)
        ],
        "matrices": matrices,
        "conflicts": sorted(conflicts, key=lambda c: json.dumps(c, sort_keys=True)),
        "legitimate_differences": legit,
        "source_absence": [
            {"source_id": s, "category": c, "season": y, "games_absent": n}
            for (s, c, y), n in sorted(absence.items())
        ],
        "orphan_evidence": {
            "count": len(attached.orphans),
            "by_source": dict(sorted(orphans.items())),
        },
        "source_digests": digests,
        "inspections": _sorted_dicts(
            {
                "source_id": i.source_id,
                "category": i.category.value,
                "seasons": sorted(i.seasons),
                "complete": i.complete,
                "storage": i.storage.value,
                **({"reason": i.reason} if i.reason else {}),
            }
            for i in attached.inspections
        ),
    }
    assert_outcome_blind_json(canonical_json(document), forbidden_secrets)
    return document


def build_inventory(
    schedule_versions: Sequence[ScheduleVersion],
    entries: Iterable[EvidenceEntry],
    inspections: Iterable[SourceInspection],
    applicable_sources: ApplicableSources,
    *,
    forecast_seasons: frozenset[int] = DEFAULT_FORECAST_SEASONS,
    source_digests: Mapping[str, str] | None = None,
    forbidden_secrets: Sequence[str] = (),
    canon: Callable[[object], str | None] = canonical_team,
    universe_incomplete_reasons: Mapping[int, str] | None = None,
    line_policy: LineSnapshotPolicy | None = None,
) -> dict[str, Any]:
    """Universe, attach, derive, reconcile and outcome-blind scan in one call."""
    universe = build_game_universe(schedule_versions, canon=canon)
    attached = attach_evidence(universe, entries, inspections)
    return build_inventory_document(
        attached,
        applicable_sources,
        forecast_seasons=forecast_seasons,
        source_digests=source_digests,
        forbidden_secrets=forbidden_secrets,
        universe_incomplete_reasons=universe_incomplete_reasons,
        line_policy=line_policy,
    )


def document_digest(document: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_json(document).encode()).hexdigest()


def render_report_markdown(document: Mapping[str, Any]) -> str:
    """Count-only report: matrices, conflict counts and orphan counts."""
    lines = ["# Game coverage inventory", ""]
    status = document["universe_status"]
    lines += ["## Universe verification", ""]
    lines.append(
        "- verified seasons: "
        + (", ".join(str(y) for y in status["verified_seasons"]) or "none")
    )
    lines += [
        f"- season {n['season']}: {n['identity_status']} (universe_incomplete), "
        f"reason {n['reason']}"
        for n in status["not_verified_seasons"]
    ]
    lines += ["", "## Reconciliation by season", ""]
    lines += [f"- {y}: {v}" for y, v in document["reconciliation"].items()] or [
        "- none"
    ]
    lines += ["", "## Line provenance tags", ""]
    policy = document.get("line_snapshot_policy")
    if policy is None:
        lines.append("- line snapshot policy: none registered")
    else:
        lines.append(
            f"- line snapshot policy: retained_snapshots={policy['retained_snapshots']}"
            f", ref={policy['ref'] or 'none'}"
        )
    lines += [f"- {t}: {n}" for t, n in document["line_tag_counts"].items()]
    for cls in ("class_b", "class_c"):
        lines += ["", f"## {cls} blocking reasons (games)", ""]
        reasons = document["class_reasons"][cls]
        lines += [f"- {r}: {n}" for r, n in reasons.items()] or ["- none"]
    lines.append("")
    for scope, total in document["universe_totals"].items():
        lines += [f"## Scope {scope}: {total} games", ""]
        for name, matrix in document["matrices"][scope].items():
            lines += [f"### {name} ({matrix['counting']})", ""]
            lines += [
                "| axis | category | "
                + " | ".join(s.value for s in EvidenceStatus)
                + " |"
            ]
            lines += ["|" + "---|" * (2 + len(EvidenceStatus))]
            for cell in matrix["cells"]:
                axis = (
                    f"{cell['season']} week {cell['week']}"
                    + (" (universe_incomplete)" if cell["universe_incomplete"] else "")
                    if "season" in cell
                    else cell["group"]
                )
                counts = " | ".join(
                    str(cell["counts"][s.value]) for s in EvidenceStatus
                )
                lines.append(f"| {axis} | {cell['category']} | {counts} |")
            lines.append("")
    kinds: dict[str, int] = defaultdict(int)
    for c in document["conflicts"]:
        kinds[c["kind"]] += 1
    lines += ["## Conflicts by kind", ""]
    lines += [f"- {k}: {n}" for k, n in sorted(kinds.items())] or ["- none"]
    lines += [
        "",
        f"Legitimate differences: {len(document['legitimate_differences'])}",
        f"Orphan evidence entries: {document['orphan_evidence']['count']}",
        "",
    ]
    text = "\n".join(lines)
    assert_outcome_blind_text(text)
    return text
