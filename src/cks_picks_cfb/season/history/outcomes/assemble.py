"""Turn the authorized outcome reads into result and grade events plus a coverage report.

Pure and deterministic: input row order does not matter and nothing is read or written.
Values stay source text and grades are never recomputed. Eligible sources are not all
read, so anything not found is ``not_verified``, never missing. The coverage report holds
counts only: no score, grade value or accuracy figure.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from cks_picks_cfb.season.history.adapters.releases import publication_provenance
from cks_picks_cfb.season.history.events import (
    CORRECTION,
    FORECAST_RECORDED,
    GRADE_RECORDED,
    RESULT_RECORDED,
    SOURCE_ATTESTATION,
    HistoryEvent,
    build_correction,
    build_grade_recorded,
    build_result_recorded,
)
from cks_picks_cfb.season.history.outcomes.population import Game, Population

_TARGETS = ("spread", "total")
_FAMILIES = ("release", "legacy", "lake")
_PUBLISHED = "ORIGINAL_PUBLISHED"
#: Forecast provenance, best first; a game takes its best forecast's bucket.
_BUCKETS = ("original_published", "reconstructed", "publication_not_verified")


@dataclass(frozen=True)
class Assembly:
    events: list[HistoryEvent]  # ledger order
    coverage: dict[str, Any]


@dataclass(frozen=True)
class _Obs:
    """One source row's claim about a result or grade."""

    event: HistoryEvent  # this row's content and evidence only
    family: str
    environment: str | None
    verified: bool
    order: tuple | None


def _canon(doc: Any) -> str:
    return json.dumps(doc, sort_keys=True)


def _time(text: str | None) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(text or "")
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _release_context(
    release: Mapping[str, str | None] | None,
) -> tuple[dict[str, str | None], str | None, bool, tuple | None]:
    """``(evidence, environment, verified, order key)`` of a release row."""
    status, gap = publication_provenance(release)
    release = release or {}
    week, created = release.get("active_week"), _time(release.get("created_at"))
    order = (int(week), created) if week and created else None
    # A rolled-back release never orders a correction: its differences stay conflicts.
    verified = status == _PUBLISHED and release.get("status") != "rolled_back"
    evidence = {
        "environment": release.get("environment"),
        "active_week": week,
        "publication_status": status,
        "publication_gap": gap,
    }
    return evidence, release.get("environment"), verified, order


class _Collector:
    def __init__(self, population: Population, ledger_events: Sequence[Mapping]):
        self.population = population
        self.obs: dict[tuple[str, str], list[_Obs]] = defaultdict(list)
        self.stats: Counter[str] = Counter()
        self.unverified_results: Counter[str] = Counter()
        #: games some source explicitly reports as not completed
        self.not_completed: set[tuple[str, str]] = set()
        self.forecasts: dict[tuple[str, str, str, str], set[str]] = defaultdict(set)
        for event in ledger_events:
            if event["event_type"] == FORECAST_RECORDED:
                p = event["payload"]
                key = (p["season"], p["run_ref"], p["game_id"], p["target"])
                self.forecasts[key].add(p["forecast_id"])

    def _require(self, row: Mapping[str, str | None]) -> tuple[str, str]:
        season, game_id = row["season"], row["game_id"]
        self.population.require(int(season), int(game_id))  # type: ignore[arg-type]
        return season, game_id  # type: ignore[return-value]

    def _add(self, event: HistoryEvent, *context: Any) -> None:
        self.obs[(event.event_type, event.logical_key)].append(_Obs(event, *context))

    def result(
        self,
        row: Mapping[str, str | None],
        family: str,
        completed: bool | None,
        evidence: Mapping[str, str | None],
        environment: str | None,
        verified: bool,
        order: tuple | None,
    ) -> None:
        season, game_id = self._require(row)
        home, away = row["home_points"], row["away_points"]
        # ``completed`` is None when the source says nothing: that is not a negative.
        if completed is False:
            self.not_completed.add((season, game_id))
            return
        if completed is None:
            self.unverified_results["completion_unknown"] += 1
            return
        if not (home and away):
            self.unverified_results["points_missing"] += 1
            return
        event = build_result_recorded(
            season=season,
            game_id=game_id,
            source_family=family,
            values={
                "home_points": home,
                "away_points": away,
                "completion_state": "completed",
            },
            evidence=[
                {
                    "source_family": family,
                    # The legacy table has no completion column.
                    "completion_basis": "inferred_from_points"
                    if family == "legacy"
                    else "source_stated",
                    **evidence,
                }
            ],
        )
        self._add(event, family, environment, verified, order)

    def grade(
        self,
        row: Mapping[str, str | None],
        family: str,
        evidence: Mapping[str, str | None],
        environment: str | None,
        verified: bool,
        order: tuple | None,
    ) -> None:
        season, game_id = self._require(row)
        values = {k: row[k] for k in ("side", "result", "profit_units")}
        if not all(values.values()) or not row["grading_version"]:
            self.stats["grade_rows_incomplete"] += 1
            return
        candidates = self.forecasts.get(
            (season, row["run_id"], game_id, row["target"]), set()
        )  # type: ignore[arg-type]
        link = (
            "linked"
            if len(candidates) == 1
            else "forecast_ambiguous"
            if candidates
            else "forecast_absent"
        )
        linked = link == "linked"
        event = build_grade_recorded(
            season=season,
            game_id=game_id,
            target=row["target"],  # type: ignore[arg-type]
            forecast_id=next(iter(candidates)) if linked else None,
            forecast_link=link,
            unlinked_run_ref=None if linked else row["run_id"],
            grading_version=row["grading_version"],
            market_snapshot_id=row["market_snapshot_id"],
            market_quote_id=row["market_quote_id"],
            values=values,
            evidence=[
                {
                    "source_family": family,
                    "run_id": row["run_id"],
                    "graded_at": row["graded_at"],
                    **evidence,
                }
            ],
        )
        self._add(event, family, environment, verified, order)


def _collect(
    population: Population,
    neon: Mapping[str, Any],
    lake: Mapping[str, Any],
    ledger_events: Sequence[Mapping],
) -> _Collector:
    c = _Collector(population, ledger_events)
    releases = {r["release_id"]: r for r in neon["season_releases"]}
    for row in neon["season_release_game_results"]:
        evidence, *context = _release_context(releases.get(row["release_id"]))
        evidence |= {
            "source": "season_release_game_results",
            "release_id": row["release_id"],
            "scored_at": row["scored_at"],
            "source_dataset_version_id": row["source_dataset_version_id"],
        }
        state = row["completion_state"]
        completed = state == "completed" if state else None
        c.result(row, "release", completed, evidence, *context)
    for row in neon["game_results"]:
        evidence = {"source": "game_results", "scored_at": row["scored_at"]}
        c.result(row, "legacy", True, evidence, None, False, None)
    for row in lake["rows"]:
        evidence = {"source": "lake"} | {
            k: row[k] for k in ("version_id", "content_sha", "as_of")
        }
        as_of = _time(row["as_of"])
        order = (as_of,) if as_of else None
        completed = {"true": True, "false": False}.get(row["completed"])
        # Without a catalog as_of the row is not verified and cannot order a correction.
        c.result(row, "lake", completed, evidence, None, order is not None, order)
    for row in neon["season_release_prediction_grades"]:
        evidence, *context = _release_context(releases.get(row["release_id"]))
        evidence |= {
            "source": "season_release_prediction_grades",
            "release_id": row["release_id"],
        }
        c.grade(row, "release", evidence, *context)
    for row in neon["prediction_grades"]:
        evidence = {"source": "prediction_grades", "publication_status": "NOT_VERIFIED"}
        c.grade(row, "legacy", evidence, None, False, None)
    return c


def _rebuild(event: HistoryEvent, evidence: Iterable[Mapping]) -> HistoryEvent:
    """``event`` with the given evidence (identity and values unchanged)."""
    payload = {k: v for k, v in event.payload.items() if k != "content_digest"}
    build = (
        build_result_recorded
        if event.event_type == RESULT_RECORDED
        else build_grade_recorded
    )
    return build(**{**payload, "evidence": list(evidence)})


def _resolve(observations: list[_Obs]) -> tuple[list[HistoryEvent], bool]:
    """``(events of one logical key, conflicted)``: one record, a chain, or a conflict."""
    by_content: dict[str, list[_Obs]] = defaultdict(list)
    for obs in observations:
        by_content[obs.event.payload["content_digest"]].append(obs)

    def merged(group: list[_Obs]) -> HistoryEvent:
        return _rebuild(
            group[0].event, (e for o in group for e in o.event.payload["evidence"])
        )

    if len(by_content) == 1:
        return [merged(observations)], False
    orderable = len({(o.family, o.environment) for o in observations}) == 1 and all(
        o.verified and o.order is not None for o in observations
    )
    if orderable:
        at_order: dict[tuple, set[str]] = defaultdict(set)
        for o in observations:
            at_order[o.order].add(o.event.payload["content_digest"])  # type: ignore[index]
        # Week order and creation order (the last key part) must not invert.
        created = [order[-1] for order in sorted(o.order for o in observations)]  # type: ignore[index, type-var]
        orderable = created == sorted(created) and all(
            len(contents) == 1 for contents in at_order.values()
        )
    if not orderable:
        return [merged(group) for group in by_content.values()], True

    ordered = sorted(observations, key=lambda o: (o.order, o.event.event_id))
    links: list[list[_Obs]] = []
    for obs in ordered:
        digest = obs.event.payload["content_digest"]
        if links and links[-1][0].event.payload["content_digest"] == digest:
            links[-1].append(obs)
        else:
            links.append([obs])
    chain = [merged(links[0])]
    for group in links[1:]:
        chain.append(
            build_correction(
                head=chain[-1],
                reason_code="source_corrected",
                replacement=merged(group).payload,
            )
        )
    return chain, False


def _payload(event: HistoryEvent) -> Mapping[str, Any]:
    return (
        event.payload["replacement"]
        if event.event_type == CORRECTION
        else event.payload
    )


def _is_reconstructed(label: str | None) -> bool:
    text = (label or "").upper()
    return "RECONSTRUCT" in text or "REPLAY" in text


def _forecast_buckets(
    ledger_events: Sequence[Mapping],
) -> tuple[dict[str, str], dict[tuple[str, str], str]]:
    """Provenance bucket per ``forecast_id`` and per game with a ledger forecast.

    This is not the display rule: only an ``ORIGINAL_PUBLISHED`` attestation of a
    non-conflicted forecast counts as original, and any reconstruction label (forecast
    value, publication status or the source's own evidence class) outranks it.
    """
    forecasts = []
    attestations: dict[str, Mapping] = {}
    for event in ledger_events:  # ledger order: the last correction wins
        kind, payload = event["event_type"], event["payload"]
        if kind == FORECAST_RECORDED:
            forecasts.append(payload)
        elif kind == SOURCE_ATTESTATION:
            attestations[event["logical_key"]] = payload
        elif kind == CORRECTION and payload["target_event_type"] == SOURCE_ATTESTATION:
            attestations[event["logical_key"]] = payload["replacement"]
    labels: dict[str, set[str | None]] = defaultdict(set)
    for a in attestations.values():
        if a["axis"] == "publication":
            labels[a["forecast_id"]] |= {
                a["status"],
                a["details"].get("source_evidence_class"),
            }
    ids_per_key: dict[str, set[str]] = defaultdict(set)
    for f in forecasts:
        ids_per_key[f["forecast_key"]].add(f["forecast_id"])
    by_id: dict[str, str] = {}
    by_game: dict[tuple[str, str], str] = {}
    for f in forecasts:
        seen = labels.get(f["forecast_id"], set())
        if any(map(_is_reconstructed, (*seen, f["values"].get("evidence_class")))):
            bucket = "reconstructed"
        elif _PUBLISHED in seen and len(ids_per_key[f["forecast_key"]]) == 1:
            bucket = "original_published"
        else:
            bucket = "publication_not_verified"
        by_id[f["forecast_id"]] = bucket
        game = (f["season"], f["game_id"])
        by_game[game] = min(bucket, by_game.get(game, bucket), key=_BUCKETS.index)
    return by_id, by_game


def _slice(game: Game) -> str:
    return f"{game.season}/{game.population}/{game.season_type}"


def _counts(names: str) -> dict[str, int]:
    return dict.fromkeys(names.split(), 0)


def _coverage(
    collector: _Collector,
    resolved: Mapping[tuple[str, str], tuple[list[HistoryEvent], bool]],
    neon: Mapping[str, Any],
    lake: Mapping[str, Any],
    ledger_events: Sequence[Mapping],
) -> dict[str, Any]:
    population = collector.population
    # (season, game) -> family -> current (home, away) values; several when conflicted
    scores: dict[tuple[str, str], dict[str, set[tuple[str, str]]]] = {}
    grades: dict[tuple[str, str, str], Counter[str]] = defaultdict(Counter)
    totals: Counter[str] = Counter()
    by_type_family: Counter[str] = Counter()
    unlinked: Counter[str] = Counter()
    versions: Counter[str] = Counter()
    bucket_of, game_bucket = _forecast_buckets(ledger_events)
    bases: dict[tuple[str, str], set[str]] = defaultdict(set)
    for (kind, _), (events, conflicted) in resolved.items():
        current = events if conflicted else events[-1:]
        first = events[0].payload
        game = (first["season"], first["game_id"])
        for event in events:
            families = {e["source_family"] for e in _payload(event)["evidence"]}
            by_type_family[f"{event.event_type}/{'+'.join(sorted(families))}"] += 1
        if len(events) > 1 and not conflicted:
            totals["correction_chains"] += 1
            totals["correction_links"] += len(events) - 1
        if kind == RESULT_RECORDED:
            totals["result_key_conflicts"] += conflicted
            bases[game] |= {
                e["completion_basis"]
                for p in map(_payload, current)
                for e in p["evidence"]
            }
            scores.setdefault(game, {})[first["source_family"]] = {
                (p["values"]["home_points"], p["values"]["away_points"])
                for p in map(_payload, current)
            }
            continue
        totals["grade_key_conflicts"] += conflicted
        slot = grades[(*game, first["target"])]
        slot[bucket_of.get(first["forecast_id"], "unlinked")] += 1
        slot["conflicted"] += conflicted
        slot["published"] += any(
            e["publication_status"] == _PUBLISHED
            for p in map(_payload, current)
            for e in p["evidence"]
        )
        for p in (event.payload for event in events if event.event_type != CORRECTION):
            versions[p["grading_version"]] += 1
            if p["forecast_link"] != "linked":
                unlinked[p["forecast_link"]] += 1

    slices: dict[str, dict[str, Any]] = {}
    backlog: dict[str, Counter[str]] = defaultdict(Counter)
    for g in population.games:
        game = (str(g.season), str(g.game_id))
        row = slices.setdefault(
            _slice(g),
            {
                "games": 0,
                "result_status": _counts(
                    "present conflicted not_completed not_verified"
                ),
                "result_presence_by_family": _counts(" ".join(_FAMILIES)),
                "grade_status": {
                    t: _counts(
                        "published publication_not_verified conflicted not_verified"
                    )
                    for t in _TARGETS
                },
                "grades_by_forecast": {
                    t: _counts(" ".join((*_BUCKETS, "unlinked"))) for t in _TARGETS
                },
                "forecast_status": _counts(" ".join((*_BUCKETS, "forecast_absent"))),
            },
        )
        row["games"] += 1
        by_family = scores.get(game, {})
        for family in by_family:
            row["result_presence_by_family"][family] += 1
        distinct = set().union(*by_family.values())
        within = any(len(v) > 1 for v in by_family.values())
        totals["cross_family_result_conflicts"] += len(distinct) > 1 and not within
        if len(distinct) > 1:
            result = "conflicted"
        elif distinct:
            result = "present"
        elif game in collector.not_completed:
            result = "not_completed"
        else:
            result = "not_verified"
        row["result_status"][result] += 1
        for target in _TARGETS:
            slot = grades.get((*game, target))
            if slot is None:
                status = "not_verified"
            elif slot["conflicted"]:
                status = "conflicted"
            else:
                status = (
                    "published" if slot["published"] else "publication_not_verified"
                )
            row["grade_status"][target][status] += 1
            for bucket in row["grades_by_forecast"][target]:
                row["grades_by_forecast"][target][bucket] += (slot or {}).get(bucket, 0)
        forecast = game_bucket.get(game, "forecast_absent")
        row["forecast_status"][forecast] += 1
        if forecast == "forecast_absent":
            backlog[_slice(g)]["games"] += 1
            backlog[_slice(g)]["result_present"] += result == "present"

    held_weeks = {
        (p["season"], p["game_id"]): p["fields"].get("week")
        for p in (
            e["payload"] for e in ledger_events if e["event_type"] == "schedule_game"
        )
    }
    held = Counter(
        f"{season}/{held_weeks.get((str(season), str(game_id))) or 'unknown'}"
        for season, game_id in population.held
    )
    read = {"status": "READ", "reason": None}
    lake_2025 = {"status": lake["status"], "reason": lake["reason"]}
    lake_2026 = {"status": "NOT_VERIFIED", "reason": "2026_lake_outcomes_not_read"}
    coverage = {
        "slices": slices,
        "sources": {
            "release": {"2025": read, "2026": read},
            "legacy": {"2025": read, "2026": read},
            "lake": {"2025": lake_2025, "2026": lake_2026},
        },
        "lake_skipped_versions": len(lake["skipped_versions"]),
        "held": {"total": len(population.held), "by_season_week": held},
        "cfp_excluded": len(population.cfp_excluded),
        "schedule_only_backlog": backlog,
        "totals": {
            **_counts(
                "result_key_conflicts cross_family_result_conflicts "
                "grade_key_conflicts correction_chains correction_links"
            ),
            **totals,
            "events_by_type_and_family": by_type_family,
            "grades_unlinked_by_cause": unlinked,
            "grades_by_grading_version": versions,
            "grade_rows_incomplete": collector.stats["grade_rows_incomplete"],
            "games_with_only_inferred_completion": sum(
                basis == {"inferred_from_points"} for basis in bases.values()
            ),
            "result_rows_unverified_by_cause": collector.unverified_results,
        },
    }
    return json.loads(_canon(coverage))  # sorted keys: independent of input order


def assemble(
    population: Population,
    neon: Mapping[str, Any],
    lake: Mapping[str, Any],
    ledger_events: Sequence[Mapping[str, Any]],
) -> Assembly:
    """Result and grade events in ledger order, plus the counts-only coverage report."""
    collector = _collect(population, neon, lake, ledger_events)
    resolved = {slot: _resolve(obs) for slot, obs in collector.obs.items()}
    records = [
        event
        for events, _ in resolved.values()
        for event in events
        if event.event_type != CORRECTION
    ]
    records.sort(
        key=lambda e: (e.event_type == GRADE_RECORDED, e.logical_key, e.event_id)
    )
    corrections = [
        event
        for slot in sorted(resolved, key=lambda s: (s[1], s[0]))
        for event in resolved[slot][0]
        if event.event_type == CORRECTION
    ]
    coverage = _coverage(collector, resolved, neon, lake, ledger_events)
    return Assembly(records + corrections, coverage)
