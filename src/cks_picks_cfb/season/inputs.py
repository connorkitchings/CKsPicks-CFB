"""Hash-checked R2 adapters and complete normalized season inputs."""

from __future__ import annotations

import io
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import numpy as np
import pandas as pd

from cks_picks_cfb.preseason_features import canonical_team
from cks_picks_cfb.ratings.possession_measurements import build_measurements
from cks_picks_cfb.season.manifest import canonical, sha, utc, validate_ref

REPOSITORY = Path(__file__).resolve().parents[3]


class Reader(Protocol):
    def read_bytes(self, path: str) -> bytes: ...


def read_ref(reader: Reader, ref: dict) -> bytes:
    validate_ref(ref)
    raw = reader.read_bytes(ref["uri"])
    if sha(raw) != ref["sha256"]:
        raise ValueError(f"input checksum changed: {ref['uri']}")
    return raw


def frame(reader: Reader, ref: dict) -> pd.DataFrame:
    return pd.read_parquet(io.BytesIO(read_ref(reader, ref)))


@dataclass
class SeasonInputs:
    schedule: pd.DataFrame
    finals: pd.DataFrame
    observations: pd.DataFrame
    events: pd.DataFrame
    bridge: dict
    priors: pd.DataFrame
    terminal: pd.DataFrame
    historical_population: pd.DataFrame
    historical_events: pd.DataFrame
    quotes: pd.DataFrame
    historical_lines: pd.DataFrame
    #: Completed-game plays and drives with raw provider team names (team stats).
    byplay: pd.DataFrame = field(default_factory=pd.DataFrame)
    drives: pd.DataFrame = field(default_factory=pd.DataFrame)
    #: Optional pinned Silver games (venue id/name/neutral), venues and teams;
    #: ``None`` when the revision does not carry them.
    venue_games: pd.DataFrame | None = None
    venues: pd.DataFrame | None = None
    teams: pd.DataFrame | None = None
    #: Declared non-reconciling team-games: ``{(game_id, team): reason}``.
    score_exceptions: dict = field(default_factory=dict)
    #: sha256 of the bridge bytes ``bridge`` was parsed from (checked by ``read_ref``).
    bridge_sha256: str | None = None
    #: cfbfastR team-game EPA metrics (``epa.team_metrics.team_game_metrics``, provider
    #: team names); ``None`` unless the revision pins ``byplay_v2`` and ``byplay_epa``.
    epa_team_games: pd.DataFrame | None = None


OPTIONAL_REVISION_INPUTS = ("venue_games", "venues", "teams")


def epa_team_games(
    reader: Reader, refs: dict, completed: pd.DataFrame
) -> pd.DataFrame | None:
    """Team-game EPA of the completed regular-season games through week 15.

    ``None`` when the revision pins neither EPA dataset; pinning only one is an error.
    """
    if not {"byplay_v2", "byplay_epa"} & set(refs):
        return None
    # Imported here so revisions without EPA inputs never load the EPA package.
    from cks_picks_cfb.epa.candidate import NEW_INPUTS, THROUGH_WEEK, in_scope_game_ids
    from cks_picks_cfb.epa.team_input import build_epa_team_games

    if missing := [name for name in NEW_INPUTS if name not in refs]:
        raise ValueError(f"revision pins EPA inputs but lacks {missing}")
    in_scope = in_scope_game_ids(completed, THROUGH_WEEK)
    return build_epa_team_games(
        frame(reader, refs["byplay_v2"]),
        frame(reader, refs["byplay_epa"]),
        completed[completed.game_id.isin(in_scope)],
    )


def score_exceptions(revision: dict) -> dict[tuple[int, str], str]:
    """The revision's pinned ``score_reconciliation_exceptions`` file, if any.

    The file is a JSON list of ``{"game_id", "team", "reason"}`` entries.
    """
    ref = revision.get("score_reconciliation_exceptions")
    if ref is None:
        return {}
    raw = (REPOSITORY / ref["uri"]).read_bytes()
    if sha(raw) != ref["sha256"]:
        raise ValueError(f"input checksum changed: {ref['uri']}")
    entries = json.loads(raw)
    declared = {}
    for entry in entries if isinstance(entries, list) else [None]:
        if (
            not isinstance(entry, dict)
            or set(entry) != {"game_id", "team", "reason"}
            or not isinstance(entry["game_id"], int)
            or not all(
                isinstance(entry[k], str) and entry[k] for k in ("team", "reason")
            )
        ):
            raise ValueError("score exception requires game_id, team and reason")
        key = (entry["game_id"], canonical_team(entry["team"]))
        if key in declared:
            raise ValueError(f"duplicate score exception: game {key[0]}, team {key[1]}")
        declared[key] = entry["reason"]
    return declared


def score_reconciliation_problems(
    completed: pd.DataFrame,
    finals: pd.DataFrame,
    events: pd.DataFrame,
    exceptions: dict[tuple[int, str], str],
) -> list[str]:
    """Exact per team-game reconciliation of scoring-event totals to final scores.

    A team-game whose total differs passes only when declared in ``exceptions``; a
    declared team-game that reconciles fails, so no exception outlives its repair.
    """
    totals = {
        (int(game_id), team): float(total)
        for (game_id, team), total in events.assign(
            score_increment=pd.to_numeric(events.score_increment)
        )
        .groupby(["game_id", "team"])
        .score_increment.sum()
        .items()
    }
    scores = finals.set_index("game_id")
    differs = {
        (int(game.game_id), team)
        for game in completed.itertuples()
        for team, column in (
            (game.home_team, "home_points"),
            (game.away_team, "away_points"),
        )
        if totals.get((int(game.game_id), team), 0.0)
        != float(scores.loc[game.game_id, column])
    }
    return [
        f"score reconciliation differs: game {g}, team {t}"
        for g, t in sorted(differs - set(exceptions))
    ] + [
        f"unused score reconciliation exception: game {g}, team {t}"
        for g, t in sorted(set(exceptions) - differs)
    ]


def load_inputs(
    reader: Reader,
    model: dict,
    revision: dict,
    through_week: int,
    *,
    cache_dir: Path | None = None,
    code_sha: str = "",
) -> SeasonInputs:
    m = model["inputs"]
    r = revision["inputs"]
    schedule = frame(reader, r["schedule"])
    required = {"season", "week", "game_id", "kickoff_utc", "home_team", "away_team"}
    if (
        required - set(schedule)
        or schedule.empty
        or schedule.duplicated(["season", "game_id"]).any()
    ):
        raise ValueError("schedule incomplete or duplicated")
    if (
        not schedule.season.eq(2026).all()
        or schedule[["week", "game_id", "home_team", "away_team"]].isna().any().any()
    ):
        raise ValueError("invalid season schedule")
    if "cancelled" in schedule:
        if schedule.cancelled.isna().any():
            raise ValueError("cancellation status missing")
        schedule = schedule[~schedule.cancelled.astype(bool)].copy()
    if (schedule.week.astype(int) < 0).any() or not np.equal(
        schedule.week.astype(float), schedule.week.astype(int)
    ).all():
        raise ValueError("invalid week identity")
    if schedule.home_team.eq(schedule.away_team).any():
        raise ValueError("game participants are identical")
    schedule["kickoff_utc"] = schedule.kickoff_utc.map(utc)
    for name in ("home_team", "away_team"):
        schedule[name + "_provider"] = schedule[name]
        schedule[name] = schedule[name].map(canonical_team)
    completed = schedule[schedule.week.le(through_week)].copy()
    if set(completed.week.astype(int)) != set(range(through_week + 1)):
        raise ValueError("completed weeks must be continuous from Week 0")
    ids = set(completed.game_id.astype(int))
    finals = frame(reader, r["finals"])
    if {"season", "game_id", "home_points", "away_points"} - set(
        finals
    ) or finals.duplicated(["season", "game_id"]).any():
        raise ValueError("finals incomplete or duplicated")
    finals = finals[finals.season.eq(2026) & finals.game_id.isin(ids)].copy()
    scores = finals[["home_points", "away_points"]].to_numpy(float)
    if (
        set(finals.game_id.astype(int)) != ids
        or not np.isfinite(scores).all()
        or (scores < 0).any()
        or (scores != np.floor(scores)).any()
    ):
        raise ValueError("every completed game requires valid final scores")
    byplay = frame(reader, r["byplay"])
    drives = frame(reader, r["drives"])
    for name, table in (("plays", byplay), ("drives", drives)):
        if {"season", "game_id"} - set(table):
            raise ValueError(f"{name} lacks game identity")
        table_ids = set(table.loc[table.season.eq(2026), "game_id"].astype(int))
        if not ids <= table_ids:
            raise ValueError(f"missing required {name}: {sorted(ids - table_ids)}")
    byplay = byplay[byplay.season.eq(2026) & byplay.game_id.isin(ids)].copy()
    drives = drives[drives.season.eq(2026) & drives.game_id.isin(ids)].copy()
    provider_byplay, provider_drives = byplay.copy(), drives.copy()
    play_key = (
        ["season", "game_id", "source_play_id"]
        if "source_play_id" in byplay
        else ["season", "game_id", "drive_number", "play_number"]
    )
    drive_key = (
        ["season", "game_id", "drive_id"]
        if "drive_id" in drives
        else ["season", "game_id", "drive_number", "offense"]
        if "offense" in drives
        else ["season", "game_id", "drive_number"]
    )
    for name, table, key in (
        ("plays", byplay, play_key),
        ("drives", drives, drive_key),
    ):
        if (
            set(key) - set(table)
            or table[key].isna().any().any()
            or table.duplicated(key).any()
        ):
            raise ValueError(f"duplicate/missing {name} identity")
    drive_column = (
        "drive_id" if "drive_id" in byplay and "drive_id" in drives else "drive_number"
    )
    if drive_column not in byplay or drive_column not in drives:
        raise ValueError("play/drive identity schemas differ")
    known_drives = set(zip(drives.game_id, drives[drive_column]))
    if not set(zip(byplay.game_id, byplay[drive_column])) <= known_drives:
        raise ValueError("play references absent drive")
    for name in ("offense", "defense"):
        if name in byplay:
            byplay[name] = byplay[name].map(canonical_team)
    joined = byplay.merge(
        completed[["game_id", "home_team", "away_team"]],
        on="game_id",
        validate="many_to_one",
    )
    for column in ("offense", "defense"):
        if (
            column not in joined
            or (
                ~(
                    joined[column].eq(joined.home_team)
                    | joined[column].eq(joined.away_team)
                )
            ).any()
        ):
            raise ValueError("play participant is absent from schedule")
    reconciliation = frame(reader, r["reconciliation"])
    if {"game_id", "blocking"} - set(reconciliation) or reconciliation.duplicated(
        "game_id"
    ).any():
        raise ValueError("stream reconciliation incomplete")
    checked = reconciliation[reconciliation.game_id.isin(ids)]
    if (
        set(checked.game_id.astype(int)) != ids
        or checked.blocking.fillna(True).astype(bool).any()
        or (
            "classification" in checked
            and checked.classification.ne("exact_match").any()
        )
    ):
        raise ValueError("missing/incomplete/conflicting play or drive stream")
    population = completed.assign(
        forecast_eligible=True,
        schedule_completed=True,
        outcome_valid=True,
        measurement_usable=True,
    )
    if "observations" in r:
        if "scoring_events" not in r:
            raise ValueError("imported measurements require scoring events")
        observations = frame(reader, r["observations"])
        events = frame(reader, r["scoring_events"])
    else:
        cache_identity = {
            "refs": {
                name: r[name]
                for name in ("schedule", "finals", "byplay", "drives", "reconciliation")
            },
            "through_week": through_week,
            "play_identity": revision.get("play_identity", "byplay_v1"),
            "code_sha": code_sha,
        }
        cache = cache_dir / sha(canonical(cache_identity)) if cache_dir else None
        receipt = cache / "measurement-cache.json" if cache else None
        if receipt and receipt.exists():
            record = json.loads(receipt.read_bytes())
            if record["identity"] != cache_identity:
                raise ValueError("measurement cache identity differs")
            frames = {}
            for name, ref in record["refs"].items():
                raw = (cache / ref["file"]).read_bytes()
                if sha(raw) != ref["sha256"]:
                    raise ValueError("measurement cache checksum changed")
                frames[name] = pd.read_parquet(io.BytesIO(raw))
            observations, events = frames["observations"], frames["events"]
        else:
            result = build_measurements(
                byplay=byplay,
                population=population,
                outcomes=finals,
                scope="season_2026",
                play_identity=revision.get("play_identity", "byplay_v1"),
            )
            observations, events = result.observations, result.scoring_events
            if cache:
                cache.mkdir(parents=True, exist_ok=True)
                refs = {}
                for name, table in (("observations", observations), ("events", events)):
                    path = cache / f"{name}.parquet"
                    table.to_parquet(path, index=False)
                    refs[name] = {"file": path.name, "sha256": sha(path.read_bytes())}
                receipt.write_bytes(
                    canonical({"identity": cache_identity, "refs": refs})
                )
    observations = observations[
        observations.season.eq(2026) & observations.game_id.isin(ids)
    ].copy()
    for name in ("team", "opponent"):
        observations[name] = observations[name].map(canonical_team)
    ppp = observations[observations.measurement_id.eq("ppp")]
    expected = {
        (int(g.game_id), t, role)
        for g in completed.itertuples()
        for t in (g.home_team, g.away_team)
        for role in ("offense", "defense")
    }
    actual = set(zip(ppp.game_id.astype(int), ppp.team, ppp.unit_role))
    if actual != expected or ppp.duplicated(["game_id", "team", "unit_role"]).any():
        raise ValueError("PPP observations do not cover completed team-game roles")
    events = events[events.season.eq(2026) & events.game_id.isin(ids)].copy()
    events["team"] = events.team.map(canonical_team)
    # Every team-game's scoring events must sum exactly to its final score, unless
    # the revision declares that team-game in its pinned score exceptions.
    if {"team", "score_increment"} - set(events):
        raise ValueError("scoring events lack score reconciliation")
    participants = {
        (int(g.game_id), team)
        for g in completed.itertuples()
        for team in (g.home_team, g.away_team)
    }
    if not set(zip(events.game_id.astype(int), events.team)) <= participants:
        raise ValueError("scoring event belongs to a foreign participant")
    if (
        "source_event_id" in events
        and events.duplicated(["game_id", "source_event_id", "team"]).any()
    ):
        raise ValueError("duplicate scoring event identity")
    increments = pd.to_numeric(events.score_increment, errors="raise")
    if increments.isna().any() or (increments < 0).any():
        raise ValueError("scoring events contain unresolved score amounts")
    exceptions = score_exceptions(revision)
    if problems := score_reconciliation_problems(completed, finals, events, exceptions):
        raise ValueError("; ".join(problems))
    terminal = frame(reader, m["terminal"])
    historical_population = frame(reader, m["historical_population"])
    historical_events = frame(reader, m["historical_events"])
    from cks_picks_cfb.forecast.live import DEVELOPMENT_SEASONS

    for name, table in (
        ("terminal", terminal),
        ("historical population", historical_population),
        ("historical events", historical_events),
    ):
        if "season" not in table or not set(table.season.astype(int)) <= set(
            DEVELOPMENT_SEASONS
        ):
            raise ValueError(f"{name} includes a forbidden model season")
    if not {
        "forecast_eligible",
        "schedule_completed",
        "outcome_valid",
        "measurement_usable",
    } <= set(historical_population):
        from cks_picks_cfb.data.data_first_possession_v1 import build_population

        historical_population = build_population(
            historical_population, scope="historical"
        )
    bridge_raw = read_ref(reader, m["bridge"])
    return SeasonInputs(
        schedule,
        finals,
        observations,
        events,
        json.loads(bridge_raw),
        frame(reader, m["priors"]),
        terminal,
        historical_population,
        historical_events,
        frame(reader, r["market_quotes"]) if "market_quotes" in r else pd.DataFrame(),
        frame(reader, r["historical_lines"])
        if "historical_lines" in r
        else pd.DataFrame(),
        provider_byplay,
        provider_drives,
        *(
            frame(reader, r[name]) if name in r else None
            for name in OPTIONAL_REVISION_INPUTS
        ),
        score_exceptions=exceptions,
        bridge_sha256=sha(bridge_raw),
        epa_team_games=epa_team_games(reader, r, completed),
    )
