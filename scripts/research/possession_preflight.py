"""V6 F3 preflight: possession-measurement coverage and overtime discrepancy receipt.

Contract: docs/plans/2026-12-13/possession-team-score-preflight.md.

    uv run python -m scripts.research.possession_preflight mirror   # read-only Preview
    uv run python -m scripts.research.possession_preflight run      # local lab only

No forecast, no scoring look, no ledger entry and no 2026 row. Final scores are used
only for score reconciliation (coverage) and as line-score evidence (overtime).
`run` reads only hash-pinned local inputs and writes create-once lab outputs.
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import os
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from cks_picks_cfb.epa.state import PERIOD_MARKERS
from cks_picks_cfb.ratings.observations import _NON_COUNT_PLAY_TYPES
from cks_picks_cfb.ratings_lab import game_facts, ledger
from cks_picks_cfb.ratings_lab.artifacts import (
    LocalLabStore,
    ResearchStorage,
    canonical_json,
    sha256,
)
from scripts.research import repeatable_signals as signals
from scripts.research import simple_benchmarks as benchmarks
from scripts.research import success_rate_ridge as ridge
from scripts.research.replay_frozen_p3 import _verified_file

SEASONS = ridge.SEASONS  # 2015-2019 and 2021-2025
UNITS = signals.UNITS
MEASURES = ("opportunity_creation", "finishing", "starting_field_position")
# Reported coverage rules: finishing appears under both missing-value rules.
RULES = (
    "opportunity_creation",
    "finishing_game_drop",
    "finishing_cumulative",
    "starting_field_position",
)
BANDS = {
    "0-1": (0, 1),
    "2-3": (2, 3),
    "4-5": (4, 5),
    "6-7": (6, 7),
    "8+": (8, np.inf),
}
POOLED_FLOOR = signals.COVERAGE_POOLED
BAND_FLOOR = signals.COVERAGE_CHECKPOINT
NO_GAME = "no_eligible_game"
# Rows that are not evidence of a play: period markers and the possession
# non-count types. Penalties stay: they show the period was captured.
NON_PLAY_TYPES = frozenset({*PERIOD_MARKERS, *_NON_COUNT_PLAY_TYPES})
LEGACY_PROVIDER = "legacy_cfbd_export"
YES, NO, UNKNOWN = "yes", "no", "undetermined"

OVERTIME_STAGE = {
    "key": "ratings-lab/v1/runs/9fc64991575e8024/overtime-facts.json",
    "sha256": "60d0947e00f4a98da4c247429150b87059327926ab21a6b5bbf26225c0ff23cd",
}
OVERTIME_GAMES = 24
INCREMENT3_PREFLIGHT = {
    "key": f"{benchmarks.RUNS}/repeatable-signals-preflight-e33afbc09588/preflight.json",
    "sha256": "640f068eb74e0398d29291ef17779f1ac00c5d3787c96f51f5b69496778578a0",
}
# Raw Bronze captures and Silver plays mirrored by `mirror` on 2026-12-14.
MIRROR_STAGE: dict[str, str] | None = {
    "key": f"{benchmarks.RUNS}/possession-preflight-mirror-ac5a84993c005755/"
    "overtime-mirror.json",
    "sha256": "ac10baaa136c339c9bd547cc68e0493c4dc3323565f3d1977dd872f19dfcfe2b",
}
BRONZE_MIRROR = "source/bronze-mirror"
MODULES = (
    "scripts/research/possession_preflight.py",
    "scripts/research/repeatable_signals.py",
    "scripts/research/success_rate_ridge.py",
    "scripts/research/simple_benchmarks.py",
    "src/cks_picks_cfb/epa/state.py",
    "src/cks_picks_cfb/ratings/observations.py",
)

CONSUMER_MAP = {
    "final_score_labels": "Certified final points only. A missing overtime play "
    "sequence never discards a valid final-score observation.",
    "regulation_targets": "Fact 2 (regulation scores recoverable).",
    "overtime_conditioned_fits": "Fact 1, plus fact 2 where they use the tie.",
    "play_level_overtime_features": "Fact 3 (overtime plays available).",
}


# ------------------------------------------------------------------ coverage
def weekly_values(values: pd.DataFrame, games: pd.DataFrame) -> pd.DataFrame:
    """Season-to-date adjusted values of every FBS team-unit at every week cutoff.

    Inputs are earlier-week FBS-vs-FBS games with kickoff + 6 h at or before the
    week's earliest kickoff (Increment 3's rules).
    """
    ridge.require_seasons(games)
    fbs_values = values.loc[values.population.eq("fbs_fbs")]
    fbs_games = games.loc[games.population.eq("fbs_fbs")]
    parts = []
    for (season, week), cutoff in (
        games.groupby(["season", "week"]).kickoff_utc.min().items()
    ):
        ids = ridge._window(fbs_games.loc[fbs_games.season.eq(season)], week, cutoff)
        window = fbs_values.loc[
            fbs_values.season.eq(season) & fbs_values.game_id.isin(ids)
        ]
        if window.empty:
            continue
        frames = []
        for measure in MEASURES:
            if window[f"{measure}_why"].notna().all():  # nothing to adjust
                part = window.groupby(["team", "unit"])[f"{measure}_why"].agg(
                    signals._cause
                )
                part = part.to_frame().assign(**{measure: np.nan})
            else:
                part = signals.window_inputs(window, measure)
                part = part[[measure, f"{measure}_why"]]
            frames.append(part)
        frame = pd.concat(frames, axis=1)
        totals = window.groupby(["team", "unit"]).agg(
            poison=("finishing_poison", "any"),
            opportunities=("finishing_den", "sum"),
            prior_games=("game_id", "size"),
        )
        frame["finishing_cumulative_ok"] = ~totals.poison.astype(
            bool
        ) & totals.opportunities.gt(0)
        frame["prior_games"] = totals.prior_games
        parts.append(frame.reset_index().assign(season=int(season), week=int(week)))
    if not parts:
        columns = ["season", "week", "team", "unit", "prior_games"]
        columns += [*MEASURES, *(f"{m}_why" for m in MEASURES)]
        return pd.DataFrame(columns=[*columns, "finishing_cumulative_ok"])
    return pd.concat(parts, ignore_index=True)


def forecast_rows(games: pd.DataFrame) -> pd.DataFrame:
    """One row per scheduled FBS team-game and unit (the rows a forecast would need)."""
    ridge.require_seasons(games)
    sides = pd.concat(
        games[["season", "week", "game_id", "population"]].assign(
            team=games[f"{side}_team"], fbs=games[f"{side}_fbs"].astype(bool)
        )
        for side in ("home", "away")
    )
    sides = sides.loc[sides.fbs].drop(columns="fbs")
    rows = sides.merge(pd.DataFrame({"unit": UNITS}), how="cross")
    return rows.sort_values(["season", "week", "game_id", "team", "unit"]).reset_index(
        drop=True
    )


def usability(rows: pd.DataFrame, weekly: pd.DataFrame) -> pd.DataFrame:
    """Attach cutoff values; one `use_<rule>` flag and `cause_<rule>` per rule."""
    out = rows.merge(
        weekly,
        on=["season", "week", "team", "unit"],
        how="left",
        validate="many_to_one",
    )
    absent = out.prior_games.isna()
    out["prior_games"] = out.prior_games.fillna(0).astype(int)
    cumulative = out.finishing_cumulative_ok.eq(True)
    for rule in RULES:
        measure = "finishing" if rule.startswith("finishing") else rule
        have = out[measure].notna()
        cause = out[f"{measure}_why"].astype(object)
        if rule == "finishing_cumulative":
            have &= cumulative
            cause = cause.fillna(signals.CUMULATIVE)
        cause = cause.fillna("unadjusted").where(~absent, NO_GAME)
        out[f"use_{rule}"] = have
        out[f"cause_{rule}"] = cause.where(~have, None)
    return out


def _share(frame: pd.DataFrame, rule: str) -> dict:
    usable = int(frame[f"use_{rule}"].sum())
    return {
        "rows": len(frame),
        "usable": usable,
        "share": usable / len(frame) if len(frame) else None,
    }


def coverage(rows: pd.DataFrame) -> dict:
    """Coverage by rule, unit and population: pooled, by band, by season x band."""
    out: dict = {}
    for (population, unit), group in rows.groupby(["population", "unit"]):
        for rule in RULES:
            bands = {
                band: group.loc[group.prior_games.between(low, high)]
                for band, (low, high) in BANDS.items()
            }
            out.setdefault(population, {}).setdefault(rule, {})[unit] = {
                "pooled": _share(group, rule),
                "bands": {b: _share(f, rule) for b, f in bands.items()},
                "seasons": {
                    str(season): {
                        "pooled": _share(part, rule),
                        "bands": {
                            b: _share(part.loc[part.prior_games.between(*r)], rule)
                            for b, r in BANDS.items()
                        },
                    }
                    for season, part in group.groupby("season")
                },
                "missing_causes": group[f"cause_{rule}"]
                .dropna()
                .value_counts()
                .sort_index()
                .to_dict(),
                "rows_with_no_prior_game": int(group.prior_games.eq(0).sum()),
            }
    return signals._json(out)


def support(table: dict) -> dict:
    """The approved rule on the FBS-vs-FBS headline, per rule, unit and band."""
    out: dict = {}
    for rule, units in table["fbs_fbs"].items():
        for unit, cell in units.items():
            pooled = cell["pooled"]["share"]
            coverage_only = rule.startswith("finishing") and unit == "defense"
            bands = {
                band: bool(
                    pooled >= POOLED_FLOOR
                    and value["share"] is not None
                    and value["share"] >= BAND_FLOOR
                )
                for band, value in cell["bands"].items()
            }
            out[f"{rule}:{unit}"] = {
                "pooled_share": pooled,
                "pooled_met": bool(pooled >= POOLED_FLOOR),
                "band_shares": {b: v["share"] for b, v in cell["bands"].items()},
                "supported_bands": None if coverage_only else bands,
                "status": "coverage_only" if coverage_only else "assessed",
            }
    return out


def denominators(values: pd.DataFrame, games: pd.DataFrame) -> dict:
    """Possession denominators per season, FBS offense team-games. Inputs only."""
    keys = ["season", "game_id", "team", "unit"]
    offense = values.merge(
        forecast_rows(games)[keys], on=keys, how="inner", validate="one_to_one"
    )
    offense = offense.loc[offense.unit.eq("offense")]
    out = {}
    for (season, population), part in offense.groupby(["season", "population"]):
        out[f"{season}:{population}"] = {
            "team_games": len(part),
            "mean_known_drives": part.opportunity_creation_den.mean(),
            "team_games_without_known_drives": int(
                part.opportunity_creation_den.eq(0).sum()
            ),
            "mean_opportunities": part.finishing_den.mean(),
            "team_games_without_opportunities": int(part.finishing_den.eq(0).sum()),
            "mean_starts": part.starting_field_position_den.mean(),
            "finishing_missing_causes": part.finishing_why.dropna()
            .value_counts()
            .sort_index()
            .to_dict(),
            "finishing_poisoned_team_games": int(
                part.finishing_poison.astype(bool).sum()
            ),
        }
    return signals._json(out)


def check_values_parity(values: pd.DataFrame, reference: pd.DataFrame) -> dict:
    """Rebuilt per-game values through 2021 equal Increment 3's saved values."""
    keys = ["season", "game_id", "team", "unit"]
    columns = [c for c in reference.columns if c.endswith(("_num", "_den", "_why"))]
    columns.append("finishing_poison")

    def table(frame: pd.DataFrame) -> pd.DataFrame:
        frame = frame.loc[frame.season.le(signals.MAX_SEASON), [*keys, *columns]]
        return frame.sort_values(keys, ignore_index=True)

    ours, theirs = table(values), table(reference)
    pd.testing.assert_frame_equal(ours, theirs, check_dtype=False, check_exact=True)
    return {"rows": len(ours), "columns_compared": len(columns)}


# ------------------------------------------------------------------ overtime
def _line_evidence(fact: Mapping) -> tuple[list | None, list | None, bool, bool]:
    home = game_facts.parse_line_scores(fact["home_line_scores"])
    away = game_facts.parse_line_scores(fact["away_line_scores"])
    valid = bool(home and away and len(home) == len(away) >= 4)
    reconciles = bool(
        home
        and away
        and sum(home) == fact["home_points"]
        and sum(away) == fact["away_points"]
    )
    return home, away, valid, reconciles


def overtime_occurred(fact: Mapping) -> str:
    home, away, valid, reconciles = _line_evidence(fact)
    if not (valid and reconciles):
        return UNKNOWN
    if len(home) == 4:
        return NO
    return YES if sum(home[:4]) == sum(away[:4]) else UNKNOWN


def regulation_recoverable(fact: Mapping) -> str:
    home, away, valid, reconciles = _line_evidence(fact)
    if not (valid and reconciles):
        return NO
    if len(home) == 4 or sum(home[:4]) == sum(away[:4]):
        return YES
    return UNKNOWN  # extra periods without a tied regulation score


def normalize_plays(frame: pd.DataFrame) -> pd.DataFrame:
    """Unwrap captures that hold each play as a `provider_record` literal."""
    if "provider_record" not in frame.columns:
        return frame
    names = {
        "gameId": "game_id",
        "period": "period",
        "playType": "play_type",
        "offenseScore": "offense_score",
        "defenseScore": "defense_score",
    }
    records = map(ast.literal_eval, frame.provider_record)
    return pd.DataFrame(
        [{new: record[old] for old, new in names.items()} for record in records],
        columns=list(names.values()),
    )


def capture_game_ids(observation: Mapping) -> set[int]:
    """Games a raw plays observation covers; refuses one that names none."""
    request = observation.get("request") or {}
    ids = set((request.get("parameters") or {}).get("expected_game_ids") or [])
    partition = (request.get("source_partitions") or {}).get("game_id")
    if partition is not None:
        ids.add(partition)
    if not ids:
        raise ValueError(
            "Raw plays capture without a game ID: "
            f"{observation.get('uri')} ({observation.get('capture_id')})"
        )
    return {int(i) for i in ids}


def select_game_rows(
    frame: pd.DataFrame, wanted: Sequence[int], identity: int | None = None
) -> pd.DataFrame:
    """Rows of the wanted games. `identity` is the game of a per-game export."""
    if "game_id" not in frame.columns:
        if identity is None:
            raise ValueError("Play rows carry no game ID and no per-game identity")
        return frame.assign(game_id=identity)
    ids = pd.to_numeric(frame.game_id, errors="coerce")
    if ids.isna().any():
        raise ValueError("Play rows with a missing or unreadable game ID")
    if identity is not None and len(frame) and not ids.eq(identity).any():
        raise ValueError(f"Per-game export for {identity} holds other games")
    return frame.assign(game_id=ids.astype("int64")).loc[ids.isin(wanted)]


def play_summary(captures: Sequence[pd.DataFrame]) -> dict:
    """Best view across one source's captures of a single game."""
    plays = max_period = ot_rows = ot_plays = 0
    score = None
    for frame in captures:
        if not len(frame):
            continue
        period = pd.to_numeric(frame.period, errors="coerce")
        later = period.gt(4)
        real = later & ~frame.play_type.isin(NON_PLAY_TYPES)
        plays = max(plays, len(frame))
        max_period = max(max_period, int(period.max()))
        ot_rows = max(ot_rows, int(later.sum()))
        ot_plays = max(ot_plays, int(real.sum()))
        if {"offense_score", "defense_score"} <= set(frame.columns):
            total = pd.to_numeric(frame.offense_score, errors="coerce") + (
                pd.to_numeric(frame.defense_score, errors="coerce")
            )
            if total.notna().any():
                score = max(score or 0, int(total.max()))
    return {
        "captures": len(captures),
        "plays": plays,
        "max_period": max_period,
        "rows_after_period_4": ot_rows,
        "overtime_plays": ot_plays,
        "max_combined_score": score,
    }


def overtime_plays_available(sources: Mapping[str, dict]) -> str:
    """Yes if any source holds a play (not a non-play row) after period 4."""
    if any(s["overtime_plays"] for s in sources.values()):
        return YES
    return NO if all(s["plays"] for s in sources.values()) else UNKNOWN


def overtime_record(
    fact: Mapping, sources: Mapping[str, Sequence[pd.DataFrame]]
) -> dict:
    """Three independent facts with their evidence; certifies and changes nothing."""
    summaries = {name: play_summary(frames) for name, frames in sources.items()}
    home, away, _, reconciles = _line_evidence(fact)
    occurred, regulation = overtime_occurred(fact), regulation_recoverable(fact)
    available = overtime_plays_available(summaries)
    final = None
    if fact["home_points"] is not None and fact["away_points"] is not None:
        final = int(fact["home_points"]) + int(fact["away_points"])
    return {
        "season": int(fact["season"]),
        "week": int(fact["week"]),
        "game_id": int(fact["game_id"]),
        "teams": [fact["home_team"], fact["away_team"]],
        "quarantine_reason": fact["quarantine_reason"],
        "certified_final": [fact["home_points"], fact["away_points"]],
        "line_scores": {"home": home, "away": away, "reconcile": reconciles},
        "regulation_total": sum(home[:4]) + sum(away[:4])
        if home and away and len(home) >= 4 and len(away) >= 4
        else None,
        "final_total": final,
        "overtime_occurred": occurred,
        "regulation_recoverable": regulation,
        "overtime_plays_available": available,
        "play_sources": summaries,
        "usable_for": {
            "final_score_labels": final is not None,
            "regulation_targets": regulation == YES,
            "overtime_conditioned_fits": occurred != UNKNOWN and regulation == YES,
            "play_level_overtime_features": available == YES,
        },
    }


# ------------------------------------------------------------------ plumbing
def _module_sha256() -> dict[str, str]:
    return {path: benchmarks._file_sha256(ledger.REPO_ROOT / path) for path in MODULES}


def _lab_root() -> Path:
    return Path(os.environ["CFB_LAB_LOCAL_ROOT"]).expanduser()


def overtime_stage(storage: ResearchStorage) -> tuple[pd.DataFrame, dict]:
    """The pinned stage's quarantined fact rows (exactly 24) and its metadata."""
    _, payload = benchmarks.load_stage(
        storage, OVERTIME_STAGE["key"], OVERTIME_STAGE["sha256"]
    )
    facts = pd.read_parquet(
        io.BytesIO(benchmarks.stage_child(storage, payload, "facts.parquet"))
    )
    listed = json.loads(benchmarks.stage_child(storage, payload, "quarantine.json"))
    held = facts.loc[facts.status.eq("quarantined")].sort_values(["season", "game_id"])
    keys = {(g["season"], g["game_id"]) for g in listed["games"]}
    if len(held) != OVERTIME_GAMES or set(zip(held.season, held.game_id)) != keys:
        raise ValueError("Quarantined games differ from the stage's 24")
    held = held.astype(object).where(held.notna(), None)
    return ridge.require_seasons(held), payload["metadata"]


def mirror_object(
    root: Path, relative: str, digest: str, fetch: Callable[[], bytes]
) -> None:
    """Create-once local copy. An existing file is verified and never refetched."""
    destination = root / relative
    if not destination.exists():
        payload = fetch()
        if sha256(payload) != digest:
            raise ValueError(f"Object SHA mismatch for {relative}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as stream:
            stream.write(payload)
    _verified_file(root, benchmarks._pin(relative, digest))


def byplay_refs(root: Path) -> dict:
    """Pinned byplay partition per season: Increment 3 through 2021, then 4."""
    screen = signals.silver_refs(root)
    return {
        **{season: by["byplay"] for season, by in screen.items()},
        **ridge.silver_byplay_refs(root),
    }


def mirror(root: Path) -> dict:
    """Read-only Preview reads: Silver plays refs and raw Bronze plays captures."""
    from cks_picks_cfb.ratings.possession_rating_materializer import (
        _core_eligibility_refs,
    )
    from cks_picks_cfb.ratings_lab.corpus import _load_manifest
    from scripts.research.build_overtime_facts import _lake_source

    lake = _lake_source()  # exits naming the unset variables; never prints values
    storage = benchmarks._local_storage()
    games, metadata = overtime_stage(storage)
    refs = _core_eligibility_refs(
        lake,
        _load_manifest(ResearchStorage(lake, LocalLabStore(root / "output")), "repair"),
    )
    silver: dict = {}
    for season in sorted({int(s) for s in games.season}):
        ref = refs[season]["plays"]
        if (
            ref.content_sha
            != metadata["input_refs"][str(season)]["plays"]["content_sha"]
        ):
            raise ValueError(f"{season} plays ref differs from the overtime stage")
        pin = signals._mirror_pin(ref)
        mirror_object(
            root, pin["path"], ref.content_sha, lambda: lake.read_bytes(ref.uri)
        )
        signals._check_partition(root / pin["path"], season)
        silver[str(season)] = {**asdict(ref), **pin}

    store = lake._store
    pages = store.client.get_paginator("list_objects_v2").paginate(
        Bucket=store.bucket, Prefix="lake/bronze/"
    )
    keys = sorted(
        item["Key"]
        for page in pages
        for item in page.get("Contents", [])
        if "/entity=plays/" in item["Key"] and "/observations/" in item["Key"]
    )
    with ThreadPoolExecutor(16) as pool:
        observations = list(pool.map(lambda k: json.loads(lake.read_bytes(k)), keys))
    wanted = {int(g) for g in games.game_id}
    matched: dict[tuple[int, str], dict] = {}
    for observation in observations:
        for game_id in wanted & capture_game_ids(observation):
            entry = matched.setdefault(
                (game_id, observation["uri"]),
                {
                    "game_id": game_id,
                    "provider": observation["provider"],
                    "uri": observation["uri"],
                    "object_sha": observation["object_sha"],
                    "capture_ids": [],
                },
            )
            entry["capture_ids"].append(observation["capture_id"])
    captures = []
    for key in sorted(matched):
        entry = matched[key]
        entry["capture_ids"] = sorted(entry["capture_ids"])
        entry["path"] = f"{BRONZE_MIRROR}/{entry['object_sha']}.parquet"
        mirror_object(
            root,
            entry["path"],
            entry["object_sha"],
            lambda: lake.read_bytes(entry["uri"]),
        )
        captures.append(entry)
    body = {
        "schema_version": "possession_preflight_mirror_v1",
        "silver_plays": silver,
        "bronze_plays": captures,
        "bronze_observations_scanned": len(keys),
    }
    identity = f"possession-preflight-mirror-{sha256(canonical_json(body))[:16]}"
    child = storage.write(
        key=f"{benchmarks.RUNS}/{identity}/receipt.json", data=canonical_json(body)
    )
    stage = storage.publish_stage(
        stage="overtime-mirror", identity=identity, children=[child], metadata={}
    )
    return {
        "key": stage.key,
        "sha256": stage.sha256,
        "captures": len(captures),
        "games_with_captures": len({c["game_id"] for c in captures}),
        "observations_scanned": len(keys),
    }


def overtime_receipt(
    root: Path, storage: ResearchStorage, refs: Mapping
) -> tuple[list, dict]:
    """Records for the 24 games from the pinned mirrors; returns inputs used."""
    games, _ = overtime_stage(storage)
    _, payload = benchmarks.load_stage(
        storage, MIRROR_STAGE["key"], MIRROR_STAGE["sha256"]
    )
    receipt = json.loads(benchmarks.stage_child(storage, payload, "receipt.json"))
    columns = ["game_id", "period", "play_type", "offense_score", "defense_score"]
    inputs: dict[str, str] = {}

    def read(
        path: str, digest: str, wanted: list[int], identity: int | None = None
    ) -> pd.DataFrame:
        source = _verified_file(root, benchmarks._pin(path, digest))
        inputs[path] = digest
        names = pq.read_schema(source).names
        present = [c for c in [*columns, "quarter", "provider_record"] if c in names]
        frame = normalize_plays(pq.read_table(source, columns=present).to_pandas())
        frame = frame.rename(columns={"quarter": "period"})  # byplay
        return select_game_rows(frame, wanted, identity)

    records = []
    for season, group in games.groupby("season"):
        wanted = [int(g) for g in group.game_id]
        silver = receipt["silver_plays"][str(season)]
        byplay = signals._mirror_pin(refs[int(season)])
        plays = read(silver["path"], silver["sha256"], wanted)
        derived = read(byplay["path"], byplay["sha256"], wanted)
        for fact in group.to_dict("records"):
            game = int(fact["game_id"])
            bronze = [
                read(
                    c["path"],
                    c["object_sha"],
                    [game],
                    game if c["provider"] == LEGACY_PROVIDER else None,
                )
                for c in receipt["bronze_plays"]
                if c["game_id"] == game
            ]
            records.append(
                overtime_record(
                    fact,
                    {
                        "silver_plays": [plays.loc[plays.game_id.eq(game)]],
                        "silver_byplay": [derived.loc[derived.game_id.eq(game)]],
                        "bronze_plays": bronze,
                    },
                )
            )
    return sorted(records, key=lambda r: (r["season"], r["game_id"])), inputs


def run(root: Path) -> dict:
    """Both deliverables from pinned local inputs, written create-once."""
    commit = benchmarks._require_clean()
    if MIRROR_STAGE is None:
        raise RuntimeError("Run `mirror` and pin MIRROR_STAGE first")
    storage = benchmarks._local_storage()
    neutral = ridge.load_neutral(storage)
    games = ridge.load_games(root, neutral)
    refs = byplay_refs(root)
    modules = _module_sha256()
    tables = []
    for season in SEASONS:
        plays = signals.read_mirrored(root, refs[season], season)
        table, _ = signals.season_team_games(games.loc[games.season.eq(season)], plays)
        tables.append(table)
    values = signals.unit_values(pd.concat(tables, ignore_index=True), games)

    _, payload = benchmarks.load_stage(
        storage, INCREMENT3_PREFLIGHT["key"], INCREMENT3_PREFLIGHT["sha256"]
    )
    child = benchmarks.stage_child(storage, payload, signals.VALUES_FILE)
    parity = check_values_parity(values, signals.read_screen_rows(io.BytesIO(child)))

    rows = usability(forecast_rows(games), weekly_values(values, games))
    table = coverage(rows)
    records, overtime_inputs = overtime_receipt(root, storage, refs)
    used = [
        *benchmarks.load_inputs(root, neutral).refs,
        signals.ROOT_MANIFEST,
        signals.SILVER_SUMMARY,
        *map(signals._mirror_pin, refs.values()),
    ]
    frame_inputs = {pin["path"]: pin["sha256"] for pin in used}
    for pin in used:
        _verified_file(root, pin)
    receipts = {
        "parity.json": parity,
        "coverage.json": table,
        "support.json": support(table),
        "denominators.json": denominators(values, games),
        "overtime_receipt.json": {
            "stage": OVERTIME_STAGE,
            "consumer_map": CONSUMER_MAP,
            "games": records,
        },
        "input_hashes.json": {
            "inputs": {**frame_inputs, **overtime_inputs},
            "modules": modules,
            "stages": {
                "overtime": OVERTIME_STAGE,
                "mirror": MIRROR_STAGE,
                "neutral_site": signals.NEUTRAL_STAGE,
                "increment3_preflight": INCREMENT3_PREFLIGHT,
            },
        },
    }
    identity = f"possession-preflight-{commit[:12]}"
    children = [
        storage.write(
            key=f"{benchmarks.RUNS}/{identity}/{name}",
            data=canonical_json(signals._json(body)),
        )
        for name, body in receipts.items()
    ]
    stage = storage.publish_stage(
        stage="preflight",
        identity=identity,
        children=children,
        metadata={"commit": commit, "module_sha256": modules},
    )
    return {
        "stage_key": stage.key,
        "stage_sha256": stage.sha256,
        "outputs": {c.key.rsplit("/", 1)[1]: c.sha256 for c in children},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("mirror", "run"))
    args = parser.parse_args()
    command = mirror if args.command == "mirror" else run
    print(json.dumps(command(_lab_root()), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
