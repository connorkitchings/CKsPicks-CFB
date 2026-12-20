"""Phase F Task 5b: outcome-blind 2026 pregame inputs for `phase_f_machinery.forecast`.

    uv run python -m scripts.research.phase_f_inputs build --lab-root LAB \\
        --export-manifest .../holdout-2026-r1/run2/export_manifest.json --output-dir DIR

For each verified week W (amendment 22: Weeks 7-15, 446 FBS-vs-FBS games) this reads ONLY
week W's pre-cutoff revision manifest (the export manifest picks it) and builds, with no
forecast and no outcome of a game in Week W or later:

    V5 team points and stored sigma   the season pipeline replayed to Week W's own cutoff
    R0 team points                    the scores-only ridge: 2015-2025 chain state, then
                                      Week W's fit on earlier-week finals only
    F3-A term rows                    `f3_possession.weekly_terms` / `term_rows`
    placebo term rows (p_a)           `f3_possession.placebo_weekly(.., "a")`
    five E2 profile inputs            `e2_measurements.build_profiles` at each game's kickoff
    g                                 games completed before kickoff, minimum of the two teams

The registered builders refuse season 2026 on purpose. `holdout_season_admitted` is the one
explicit path that lifts the refusal of `success_rate_ridge.require_seasons`; it is a
context manager, restores on exit, and touches nothing else, so `phase_d_selection`'s
`REFUSED_SEASONS`, the benchmark `validate_games` and `_no_2026` stay in force.

Point-in-time interpretation (disclosed): Week W's forecast needs the results of Weeks
before W (as the operational V5 and R0 do). Those results arrive through the revision's
`finals` pin, which `season.inputs.load_inputs` filters to Weeks < W before anything uses
it; `assert_pregame_finals` fails closed if a result of Week W or later is present.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab import e2_layer
from cks_picks_cfb.ratings_lab.artifacts import sha256
from scripts.research import e2_feasibility as e2
from scripts.research import f3_possession as f3
from scripts.research import phase_f_fits as fits
from scripts.research import simple_benchmark_models as models
from scripts.research import success_rate_ridge as ridge

HOLDOUT_SEASON = 2026
#: Amendment 22 population: FBS-vs-FBS games per verified week (446 in total).
POPULATION = {7: 59, 8: 56, 9: 56, 10: 62, 11: 67, 12: 66, 13: 69, 14: 10, 15: 1}
#: Games in the amendment 22 population that were NOT in their week's pre-cutoff
#: schedule: the Mountain West Championship (New Mexico v North Dakota State) first
#: appears in the Week 15 revision's schedule. Strict point-in-time eligibility excludes
#: it from Week 14's inputs (V5 could not have forecast it); the shortfall is reported.
LATE_SCHEDULED = {14: (401874049,)}
PLACEBO_ARM = "a"
SCHEMA = "phase_f_task5b_inputs_v1"
MODULES = ("scripts/research/phase_f_inputs.py",)
OUTCOME_COLUMN_NAMES = frozenset(
    {"home_points", "away_points", "points", "actual", "final_margin", "outcome"}
)
PPP_COLUMNS = (
    "N_offense",
    "N_defense",
    "n_ppp_offense",
    "n_ppp_defense",
    "w_ppp_offense",
    "w_ppp_defense",
    "x_ppp_offense",
    "x_ppp_defense",
)
INPUT_COLUMNS = (
    "season",
    "week",
    "game_id",
    "is_home",
    "population",
    "team",
    "opponent",
    "kickoff_utc",
    "r0",
    "v5",
    "v5_sigma",
    "g",
    *PPP_COLUMNS,
    *e2_layer.INPUTS,
)


class HoldoutInputError(RuntimeError):
    """A point-in-time or population refusal while building 2026 inputs."""


# ------------------------------------------------------------------ the one explicit path
@contextmanager
def holdout_season_admitted(season: int = HOLDOUT_SEASON) -> Iterator[None]:
    """Admit 2026 to `success_rate_ridge.require_seasons`, and nothing else, for one block.

    The F3 weekly-term builders call `require_seasons`, which refuses any season outside
    2015-2025. Restored on exit, including on an exception.
    """
    if season != HOLDOUT_SEASON:
        raise HoldoutInputError(f"only season {HOLDOUT_SEASON} may be admitted")
    saved = ridge.SEASONS
    ridge.SEASONS = (*saved, season)
    try:
        yield
    finally:
        ridge.SEASONS = saved


# ------------------------------------------------------------------ pinned reading
def git_blob_by_sha256(path: str, digest: str) -> bytes:
    """The committed version of `path` whose SHA-256 is `digest` (a repository pin)."""
    import subprocess

    repo = Path(__file__).resolve().parents[2]
    commits = subprocess.run(
        ["git", "log", "--format=%H", "--", path],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    for commit in commits:
        blob = subprocess.run(
            ["git", "show", f"{commit}:{path}"],
            cwd=repo,
            capture_output=True,
        ).stdout
        if sha256(blob) == digest:
            return blob
    raise HoldoutInputError(f"no committed version of {path} has SHA-256 {digest}")


class PinReader:
    """Wraps a `season.inputs.Reader`; logs every URI read and refuses any other pin."""

    def __init__(
        self,
        reader,
        allowed_uris: set[str],
        repo_pins: Mapping[str, str] | None = None,
        git_blob: Callable[[str, str], bytes] | None = None,
    ) -> None:
        self._reader = reader
        self.allowed = allowed_uris
        self.repo_pins = dict(repo_pins or {})
        self.git_blob = git_blob or git_blob_by_sha256
        self.read: list[str] = []

    def read_bytes(self, uri: str) -> bytes:
        if uri not in self.allowed:
            raise HoldoutInputError(f"{uri} is not a pin of this week's manifest")
        self.read.append(uri)
        if uri in self.repo_pins:  # a repository file pinned at an earlier revision
            return self.git_blob(uri, self.repo_pins[uri])
        return self._reader.read_bytes(uri)

    def object_metadata(self, uri: str):
        return self._reader.object_metadata(uri)


def week_manifest_name(export: Mapping, week: int) -> str:
    """The last manifest whose newest declared cutoff is `week` (the exporter's rule)."""
    own = [
        e["manifest"]
        for e in export["manifests"]
        if max(int(w) for w in e["pre_week_cutoffs"]) == week
    ]
    if not own:
        raise HoldoutInputError(f"no manifest has Week {week} as its newest cutoff")
    return own[-1]


def pins_of(entry: Mapping, model: Mapping) -> set[str]:
    return {i["uri"] for i in entry["inputs"]} | {i["uri"] for i in model["inputs"]}


def assert_pregame_finals(finals: pd.DataFrame, schedule: pd.DataFrame, week: int):
    """Fail closed if any final belongs to a game of `week` or later."""
    weeks = finals[["season", "game_id"]].merge(
        schedule[["season", "game_id", "week"]], on=["season", "game_id"], how="left"
    )
    if weeks.week.isna().any() or (weeks.week >= week).any():
        raise HoldoutInputError(f"finals hold a result of Week {week} or later")


# ------------------------------------------------------------------ R0 (scores-only ridge)
@dataclass(frozen=True)
class RidgeState:
    """Everything the 2015-2025 chain hands to the next season's priors."""

    last_fbs: dict
    mean: np.ndarray
    fcs: np.ndarray
    b0: float
    h: float


def ridge_state(history: pd.DataFrame) -> RidgeState:
    """The chain state after the last season of `history` (2015-2025 development games)."""
    _, fit_table, states = models._ridge_chain(
        history[models.INPUT_COLUMNS], models.RIDGE, None
    )
    last_fbs: dict = {}
    for season in sorted(states):
        for entity, value in states[season]["end"].items():
            if entity != models.FCS:
                last_fbs[entity] = (season, value)
    final = max(states)
    end = states[final]["end"]
    fbs = [v for e, v in end.items() if e != models.FCS]
    closing = fit_table[(fit_table.season == final) & (fit_table.kind == "season_end")]
    return RidgeState(
        last_fbs=last_fbs,
        mean=np.mean(fbs, axis=0),
        fcs=end[models.FCS],
        b0=float(closing.b0.iloc[0]),
        h=float(closing.h.iloc[0]),
    )


def r0_week(
    state: RidgeState, season_games: pd.DataFrame, week: int, season: int
) -> pd.DataFrame:
    """R0 team points for every game of `week`, from earlier-week finals only.

    `season_games` carries points for Weeks before `week`; later points are never read
    (the fit takes `models._usable`, which keeps earlier weeks, and the design needs none).
    """
    cfg = models.RIDGE
    df = season_games.copy()
    df["kickoff_utc"] = pd.to_datetime(df.kickoff_utc, utc=True)
    for side in ("home", "away"):
        df[f"{side}_ent"] = [
            int(t) if f else models.FCS
            for t, f in zip(df[f"{side}_id"], df[f"{side}_fbs"])
        ]
    df["available_utc"] = df.kickoff_utc + pd.Timedelta(hours=models.AVAILABILITY_HOURS)
    fbs = models._fbs_ids(df)
    priors = models._season_priors(
        fbs, season, state.last_fbs, state.mean, state.fcs, cfg.retention
    )
    entities = [models.FCS, *fbs]
    index = {e: i for i, e in enumerate(entities)}
    prior = np.concatenate(
        [
            [state.b0, state.h],
            [priors[e][0] for e in entities],
            [priors[e][1] for e in entities],
        ]
    )
    target = df[df.week == week]
    if target.empty:
        raise HoldoutInputError(f"no scheduled game in Week {week}")
    cutoff = target.kickoff_utc.min()
    rows = models._usable(df, week, cutoff)
    if not rows.empty and rows.available_utc.max() > cutoff:
        raise AssertionError(f"Week {week} ridge fit uses a score after its cutoff")
    theta = models._ridge_fit(rows, index, prior, cfg.alpha)
    predicted = models._design(target, index) @ theta
    n = len(target)
    return target[["season", "week", "game_id"]].assign(
        r0_home=predicted[:n], r0_away=predicted[n:]
    )


# ------------------------------------------------------------------ g and V5
def completed_games(schedule: pd.DataFrame) -> pd.DataFrame:
    """Per game: games each team completed before its kickoff (uncapped), and their minimum.

    The registered definition (`phase_e_distributions.completed_counts`): a within-season
    minimum rank of the kickoff, so equal kickoffs do not count each other. Only kickoffs
    are used, so it is known before any game is played.
    """
    long = pd.concat(
        schedule[["season", "game_id", f"{side}_id", "kickoff_utc"]]
        .rename(columns={f"{side}_id": "team"})
        .assign(side=side)
        for side in ("home", "away")
    )
    long["completed"] = (
        long.groupby(["season", "team"]).kickoff_utc.rank(method="min").astype(int) - 1
    )
    wide = long.pivot(index=["season", "game_id"], columns="side", values="completed")
    out = wide.reset_index()
    out["g"] = out[["home", "away"]].min(axis=1).astype(float)
    return out[["season", "game_id", "g"]]


def v5_points(predictions: pd.DataFrame, week: int) -> pd.DataFrame:
    """V5 home/away team points and stored margin sigma from the margin and total means."""
    week_rows = predictions[predictions.week == week]
    wide = week_rows.pivot(index="game_id", columns="target", values="mean")
    sigma = (
        week_rows[week_rows.target == "margin"]
        .set_index("game_id")
        .variance.pow(0.5)
        .rename("v5_sigma")
    )
    out = pd.DataFrame(
        {
            "v5_home": (wide["total"] + wide["margin"]) / 2,
            "v5_away": (wide["total"] - wide["margin"]) / 2,
        }
    ).join(sigma)
    return out.reset_index()


# ------------------------------------------------------------------ F3-A terms and placebo
def week_terms(
    plays: pd.DataFrame, games: pd.DataFrame, week: int
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Weekly F3 terms at Week `week`'s cutoff and its p_a placebo.

    `games` holds every 2026 game of Weeks 0..`week` (points only for Weeks before
    `week`, `outcome_valid` False from `week` on); `plays` the completed games' plays.
    """
    completed = games[games.week < week]
    with holdout_season_admitted():
        table, _ = f3.signals.season_team_games(completed, plays)
        values = f3.signals.unit_values(table, completed)
        weekly = f3.weekly_terms(values, games)
        weekly = weekly[weekly.week == week].reset_index(drop=True)
        placebo = f3.placebo_weekly(weekly, PLACEBO_ARM)
    return weekly, placebo


def team_side_rows(schedule: pd.DataFrame, week: int) -> pd.DataFrame:
    """Two rows per FBS-vs-FBS game of `week`: team, opponent, role and population."""
    games = schedule[(schedule.week == week) & schedule.home_fbs & schedule.away_fbs]
    rows = pd.concat(
        games[["season", "week", "game_id", "kickoff_utc"]].assign(
            is_home=side == "home",
            team=games[f"{side}_team"],
            opponent=games[f"{other}_team"],
            population="fbs_fbs",
        )
        for side, other in (("home", "away"), ("away", "home"))
    )
    return rows.sort_values(["game_id", "is_home"], ignore_index=True)


def attach_terms(rows: pd.DataFrame, weekly: pd.DataFrame) -> pd.DataFrame:
    """Offense terms from the row's team, defense terms from its opponent."""
    keyed = rows.assign(fbs=True)
    out = f3.term_rows(keyed, weekly)
    return out.drop(columns="fbs")


# ------------------------------------------------------------------ one week
@dataclass(frozen=True)
class WeekSources:
    """The Week-W inputs, already loaded from Week W's manifest (injectable for tests)."""

    week: int
    schedule: (
        pd.DataFrame
    )  # 2026 regular season, canonical names, home_fbs/away_fbs, ids
    finals: pd.DataFrame  # season, game_id, home_points, away_points: Weeks < week only
    plays: pd.DataFrame  # provider byplay of completed games
    predictions: pd.DataFrame  # V5 pipeline output (all targets) for Weeks <= week
    ridge: RidgeState
    e2_inputs: Callable[
        [pd.DataFrame], pd.DataFrame
    ]  # rows -> five inputs per team row


def games_frame(src: WeekSources) -> pd.DataFrame:
    """2026 games of Weeks 0..W for the F3 builders: results only for Weeks before W."""
    w = src.week
    games = src.schedule[src.schedule.week <= w].copy()
    assert_pregame_finals(src.finals, src.schedule, w)
    games = games.drop(columns=["home_points", "away_points"], errors="ignore").merge(
        src.finals[["season", "game_id", "home_points", "away_points"]],
        on=["season", "game_id"],
        how="left",
        validate="one_to_one",
    )
    games["outcome_valid"] = games.week.lt(w) & games.home_points.notna()
    games["population"] = np.where(
        games.home_fbs & games.away_fbs, "fbs_fbs", "fbs_fcs"
    )
    games["neutral"] = games.neutral_site.astype(bool)
    games["home_conference"] = games["away_conference"] = None
    return games.sort_values(["season", "week", "game_id"], ignore_index=True)


def build_week(src: WeekSources) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """(inputs, placebo inputs, receipt) for one week; no forecast, no outcome."""
    w = src.week
    games = games_frame(src)
    rows = team_side_rows(src.schedule, w)
    late = LATE_SCHEDULED.get(w, ())
    if set(late) & set(rows.game_id):
        raise HoldoutInputError(f"Week {w}: a late-scheduled game is in the schedule")
    expected = POPULATION[w] - len(late)
    if len(rows) != 2 * expected:
        raise HoldoutInputError(
            f"Week {w}: {len(rows) // 2} FBS-vs-FBS games, expected {expected}"
        )
    weekly, placebo = week_terms(src.plays, games, w)
    r0 = r0_week(
        src.ridge,
        games[
            [
                "season",
                "week",
                "game_id",
                "kickoff_utc",
                "home_id",
                "away_id",
                "home_fbs",
                "away_fbs",
                "neutral",
                "home_points",
                "away_points",
            ]
        ],
        w,
        HOLDOUT_SEASON,
    )
    v5 = v5_points(src.predictions, w)
    per_game = (
        r0.drop(columns="week")
        .merge(v5, on="game_id", validate="one_to_one")
        .merge(completed_games(src.schedule), on=["season", "game_id"], validate="1:1")
    )
    base = rows.merge(per_game, on=["season", "game_id"], validate="many_to_one")
    side = np.where(base.is_home, "home", "away")
    base["r0"] = np.where(side == "home", base.r0_home, base.r0_away)
    base["v5"] = np.where(side == "home", base.v5_home, base.v5_away)
    base = base.drop(columns=["r0_home", "r0_away", "v5_home", "v5_away"])
    if len(base) != len(rows):
        raise HoldoutInputError(f"Week {w}: a game lacks V5, R0 or g")
    e2_inputs = src.e2_inputs(base)
    base = base.merge(
        e2_inputs, on=["season", "game_id", "team"], validate="one_to_one"
    )

    def finish(weekly_table: pd.DataFrame) -> pd.DataFrame:
        out = attach_terms(base, weekly_table)
        out = out.sort_values(["game_id", "is_home"], ignore_index=True)
        return out[list(INPUT_COLUMNS)]

    inputs, placebo_inputs = finish(weekly), finish(placebo)
    check_outcome_free(inputs)
    receipt = {
        "week": w,
        "games": int(len(inputs) // 2),
        "excluded_not_in_pregame_schedule": [int(g) for g in late],
        "team_rows": int(len(inputs)),
        "completed_games_used": int(games.outcome_valid.sum()),
        "active_ppp_offense": int((inputs.w_ppp_offense > 0).sum()),
        "active_ppp_defense": int((inputs.w_ppp_defense > 0).sum()),
        "r0_nonfinite": int((~np.isfinite(inputs.r0)).sum()),
        "v5_nonfinite": int((~np.isfinite(inputs.v5)).sum()),
    }
    return inputs, placebo_inputs, receipt


def check_outcome_free(frame: pd.DataFrame) -> None:
    bad = sorted(OUTCOME_COLUMN_NAMES & set(frame.columns))
    if bad:
        raise HoldoutInputError(f"input frame carries outcome columns {bad}")


def to_forecast_rows(inputs: pd.DataFrame, frozen_f3a: Mapping) -> pd.DataFrame:
    """Add the frozen F3-A team points: the columns `phase_f_machinery.forecast` needs."""
    out = inputs.copy()
    out["f3a"] = fits.apply_f3a(out, frozen_f3a)
    return out


# ------------------------------------------------------------------ writing
def frame_bytes(frame: pd.DataFrame) -> bytes:
    return e2.parquet_bytes(frame)


def write_outputs(
    output_dir: Path, weeks: Mapping[int, tuple], extra: Mapping | None = None
) -> dict:
    """Write each week's two parquet files and the manifest; refuses to overwrite."""
    output_dir.mkdir(parents=True, exist_ok=True)
    files, counts, receipts = {}, {}, {}
    for week in sorted(weeks):
        inputs, placebo, receipt = weeks[week]
        for kind, frame in (("inputs", inputs), ("placebo_p_a", placebo)):
            name = f"{kind}_week{week:02d}.parquet"
            data = frame_bytes(frame)
            path = output_dir / name
            if path.exists():
                raise FileExistsError(path)
            path.write_bytes(data)
            files[name] = sha256(data)
        counts[str(week)] = receipt["games"]
        receipts[str(week)] = receipt
    manifest = {
        "schema": SCHEMA,
        "files": files,
        "games_per_week": counts,
        "total_games": sum(counts.values()),
        "receipts": receipts,
        **(extra or {}),
    }
    raw = json.dumps(manifest, sort_keys=True, indent=1).encode() + b"\n"
    (output_dir / "manifest.json").write_bytes(raw)
    return {"manifest_sha256": sha256(raw), **manifest}


# ------------------------------------------------------------------ real wiring
def _module_hashes(repo: Path) -> dict[str, str]:
    return {m: hashlib.sha256((repo / m).read_bytes()).hexdigest() for m in MODULES}


def load_week_sources(
    week: int, *, export: Mapping, season_dir: Path, reader, root: Path, caches: dict
) -> tuple[WeekSources, dict]:
    """Real wiring: Week W's own manifest, its pins, the V5 replay and the E2 profiles."""
    from cks_picks_cfb.season.inputs import load_inputs
    from cks_picks_cfb.season.manifest import sha, utc
    from cks_picks_cfb.season.prepare import compute

    name = week_manifest_name(export, week)
    entry = next(e for e in export["manifests"] if e["manifest"] == name)
    raw = (season_dir / f"revision_manifest_{name}.json").read_bytes()
    if sha(raw) != entry["manifest_sha256"]:
        raise HoldoutInputError(f"{name} differs from the exported manifest hash")
    revision = json.loads(raw)
    model_raw = (season_dir / "model_manifest_v1.json").read_bytes()
    if sha(model_raw) != export["model"]["manifest_sha256"]:
        raise HoldoutInputError("model manifest differs from the exported hash")
    model = json.loads(model_raw)
    repo_pins = {
        i["uri"]: i["sha256"] for i in entry["inputs"] if i["uri"].startswith("conf/")
    }
    guarded = PinReader(reader, pins_of(entry, export["model"]), repo_pins)
    with _repository_pins(revision, guarded):
        inputs = load_inputs(guarded, model, revision, week - 1)
    assert_pregame_finals(inputs.finals, inputs.schedule, week)
    out = compute(
        inputs,
        revision,
        through_week=week - 1,
        next_week=week,
        as_of=max(
            revision["captured_at"],
            revision["pre_week_cutoffs"][str(week)],
            key=utc,
        ),
        run_id=f"phase-f-inputs-w{week}",
        model_sha=sha(model_raw),
        revision_sha=entry["manifest_sha256"],
        reconstruct_next_week=True,
    )
    schedule = _schedule_2026(inputs.schedule)
    sources = WeekSources(
        week=week,
        schedule=schedule,
        finals=inputs.finals[["season", "game_id", "home_points", "away_points"]],
        plays=inputs.byplay,
        predictions=out["predictions"],
        ridge=caches["ridge"](),
        e2_inputs=caches["e2"](root, schedule, inputs.byplay, week),
    )
    return sources, {"manifest": name, "pins_read": sorted(set(guarded.read))}


@contextmanager
def _repository_pins(revision: Mapping, guarded: PinReader) -> Iterator[None]:
    """The season loader of the score-exceptions pin reads from the working tree; point it at a
    temporary tree holding the revision's own committed version of that file."""
    import tempfile

    from cks_picks_cfb.season import inputs as season_inputs

    ref = revision.get("score_reconciliation_exceptions")
    if ref is None:
        yield
        return
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / ref["uri"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(guarded.git_blob(ref["uri"], ref["sha256"]))
        saved = season_inputs.REPOSITORY
        season_inputs.REPOSITORY = Path(tmp)
        try:
            yield
        finally:
            season_inputs.REPOSITORY = saved


def _schedule_2026(raw: pd.DataFrame) -> pd.DataFrame:
    """Regular-season 2026 schedule with FBS flags; points columns are dropped."""
    s = raw[raw.season_type.eq("regular")].copy()
    s["home_fbs"] = s.home_classification.eq("fbs")
    s["away_fbs"] = s.away_classification.eq("fbs")
    s["kickoff_utc"] = pd.to_datetime(s.kickoff_utc, utc=True)
    s["neutral_site"] = s.neutral_site.fillna(False).astype(bool)
    s["home_id"] = s.home_id.astype(int)
    s["away_id"] = s.away_id.astype(int)
    keep = [
        "season",
        "week",
        "game_id",
        "kickoff_utc",
        "home_team",
        "away_team",
        "home_id",
        "away_id",
        "neutral_site",
        "home_fbs",
        "away_fbs",
    ]
    return s[keep].reset_index(drop=True)


def real_caches(root: Path) -> dict:
    """Lazy, shared history: the 2015-2025 ridge state and E2 history plays and schedule."""
    from scripts.research import simple_benchmarks as benchmarks

    state: dict = {}

    def ridge_cached() -> RidgeState:
        if "ridge" not in state:
            storage = benchmarks._local_storage()
            neutral = ridge.load_neutral(storage)
            history = benchmarks.load_inputs(root, neutral).frame
            state["ridge"] = ridge_state(history)
        return state["ridge"]

    def e2_factory(root_, schedule, provider_plays, week):
        return lambda rows: e2_inputs_for_rows(
            state, root_, schedule, provider_plays, week, rows
        )

    return {"ridge": ridge_cached, "e2": e2_factory}


def e2_inputs_for_rows(
    state: dict,
    root: Path,
    schedule: pd.DataFrame,
    provider_plays: pd.DataFrame,
    week: int,
    rows: pd.DataFrame,
) -> pd.DataFrame:
    """Five E2 profile inputs per team row at each game's own kickoff (look 13's join)."""
    from cks_picks_cfb.ratings_lab import e2_measurements as e2m
    from scripts.research import simple_benchmarks as benchmarks

    env = e2.Environment.real(root)
    if "e2_history" not in state:
        history_games = env.schedule_loader(root, env.reader())
        history_plays = [env.play_loader(root, s)[0] for s in e2.SEASONS_ALL]
        state["e2_history"] = (history_games, history_plays)
    history_games, history_plays = state["e2_history"]
    games26 = schedule.assign(home_points=np.nan, away_points=np.nan)[
        [
            "season",
            "week",
            "game_id",
            "kickoff_utc",
            "home_team",
            "away_team",
            "neutral_site",
            "home_fbs",
            "away_fbs",
            "home_points",
            "away_points",
        ]
    ]
    games = pd.concat([history_games, games26], ignore_index=True)
    games["kickoff_utc"] = pd.to_datetime(games.kickoff_utc, utc=True)
    raw = provider_plays[[*e2.PLAY_COLUMNS, *e2.PLAY_SCORE_COLUMNS]]
    plays26, _ = e2.project_plays(raw.assign(season=HOLDOUT_SEASON))
    plays = pd.concat([*history_plays, plays26], ignore_index=True)
    team_rows = e2.team_rows(
        games[(games.season == HOLDOUT_SEASON) & (games.week == week)]
    )
    cutoffs = team_rows[["season", "week", "kickoff_utc"]].drop_duplicates()
    with _memoized_expected_pass():
        result = e2m.build_profiles(
            plays,
            games,
            cutoffs=cutoffs,
            seasons=(*e2.SEASONS_ALL, HOLDOUT_SEASON),
            **e2.BUILD_MINIMUMS,
        )
    x = e2m.game_row_inputs(result.profiles, team_rows)
    del benchmarks
    return x[["season", "game_id", "team", *e2_layer.INPUTS]]


@contextmanager
def _memoized_expected_pass() -> Iterator[None]:
    """Cache `fit_expected_pass` by season: M_u reads only seasons before u (pure, fixed)."""
    from cks_picks_cfb.ratings_lab import e2_measurements as e2m

    original, cache = e2m.fit_expected_pass, {}

    def cached(plays, u):
        if u not in cache:
            cache[u] = original(plays, u)
        return cache[u]

    e2m.fit_expected_pass = cached
    try:
        yield
    finally:
        e2m.fit_expected_pass = original


def build_all(args) -> dict:
    from dotenv import load_dotenv

    from cks_picks_cfb.data.storage import get_storage

    load_dotenv()
    os.environ["CFB_LAB_LOCAL_ROOT"] = str(args.lab_root)
    export = json.loads(Path(args.export_manifest).read_bytes())
    root = Path(args.lab_root).expanduser()
    caches = real_caches(root)
    reader = get_storage(environment="preview")
    built, pins = {}, {}
    for week in args.weeks:
        sources, info = load_week_sources(
            week,
            export=export,
            season_dir=Path(args.season_dir),
            reader=reader,
            root=root,
            caches=caches,
        )
        built[week] = build_week(sources)
        pins[str(week)] = info
        print(f"week {week}: {built[week][2]}", flush=True)
    repo = Path(__file__).resolve().parents[2]
    return write_outputs(
        Path(args.output_dir),
        built,
        {
            "export_manifest_sha256": sha256(Path(args.export_manifest).read_bytes()),
            "pins": pins,
            "module_sha256": _module_hashes(repo),
            "no_forecast_no_outcome_statement": (
                "No forecast was made. No result of a game in Week W or later was read "
                "for Week W's rows."
            ),
        },
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("build",))
    parser.add_argument("--lab-root", required=True)
    parser.add_argument("--export-manifest", required=True)
    parser.add_argument("--season-dir", default="conf/season/2026")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--weeks", type=int, nargs="+", default=sorted(POPULATION))
    print(json.dumps(build_all(parser.parse_args(argv)), indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
