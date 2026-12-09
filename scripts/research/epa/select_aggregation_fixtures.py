"""Select and write the committed fixtures for EPA aggregation (EPA Increment 6).

Reads the pinned 2021 ``byplay_v2`` and Silver ``plays`` mirrors plus the pilot receipt's
``byplay_epa.parquet`` from the lab root (``CFB_LAB_LOCAL_ROOT``), finds real plays for each
reconciliation case of the adoption contract, and picks the smallest set of COMPLETE games that
covers every case (a mid-game excerpt would fabricate scoring events, because the possession
ledger finds them from running-score changes and links conversions to earlier events).

Expected values are derived here from each case's rule and the play text, never from
``cks_picks_cfb.epa.aggregate``. The possession ledger is used only to keep games whose score
stream is clean (no quarantined event, no overtime).

    uv run python -m scripts.research.epa.select_aggregation_fixtures --propose
    uv run python -m scripts.research.epa.select_aggregation_fixtures --write

``--propose`` prints the candidate counts and the chosen games. ``--write`` also writes
``tests/fixtures/epa/aggregation/{plays,expected,direction,team_game_expected}.csv`` and
``engine_v2_flag_differences.json``.
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from cks_picks_cfb.data.play_order import order_plays
from cks_picks_cfb.metrics.contracts import possession_id_for_v2
from cks_picks_cfb.preseason_features import canonical_team
from cks_picks_cfb.ratings.possession_measurements import build_possession_ledger
from scripts.research.epa import prepare_cfbfastr_fixture_inputs as prepare

REPO_ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = REPO_ROOT / "tests/fixtures/epa/aggregation"
RECEIPT = "output/ratings-lab/v1/runs/epa-pilot-2021-regular-season-e85d3252d4b0"
KEY = ["season", "game_id", "source_play_id"]
# The companion's ``ppa`` is v2's own ``ppa`` (the pilot checks it exactly), so it is not repeated.
COMPANION_COLUMNS = [
    "ep_before",
    "ep_after",
    "epa",
    "epa_eligible",
    "epa_missing_reason",
    "epa_model_version",
]
DEAD_TYPES = {"End of Half", "End of Game", "End of Regulation", "End Period"}
NO_SCORING_EVENT = "no scoring event"
# The ledger (possession_measurements._NON_OFFENSE_MARKERS) classes any scoring play whose
# play type holds one of these markers as non-offense, whoever scores.
NON_OFFENSE_MARKERS = (
    "interception",
    "fumble",
    "punt",
    "kickoff",
    "blocked",
    "safety",
    "return",
)
CANDIDATES_PER_CASE = 25
PLACEHOLDER_KICKOFF = "2021-01-01T00:00:00Z"


@dataclass(frozen=True)
class Case:
    """One reconciliation case: its rule, and what the rule says about the play."""

    name: str
    rule: str
    scrimmage: bool  # a scrimmage play (eligible) or a kicking/special-teams play (not)
    scorer: str  # "none", "defense" (the play's defense), "offense" or "either"


CASES = [
    Case(
        "pick_six",
        "Interception returned for a touchdown: a scrimmage pass play, so eligible; "
        "the defense scores, a non-offense score by the ledger.",
        True,
        "defense",
    ),
    Case(
        "fumble_return_td",
        "Scrimmage fumble returned for a touchdown: eligible; the defense scores, a "
        "non-offense score.",
        True,
        "defense",
    ),
    Case(
        "kick_return_td",
        "Kickoff returned for a touchdown: a special-teams play, never eligible, yet it "
        "has a possession owner and a non-null EPA; retained and contributes nothing. "
        "Non-offense score.",
        False,
        "either",
    ),
    Case(
        "punt_return_td",
        "Punt returned for a touchdown: special teams, ineligible, contributes nothing; "
        "non-offense score.",
        False,
        "either",
    ),
    Case(
        "blocked_kick",
        "Blocked punt or field goal without a score: special teams, ineligible.",
        False,
        "none",
    ),
    Case(
        "safety",
        "Safety on a scrimmage play: eligible; the defense scores 2, a non-offense score "
        "('safety' marker).",
        True,
        "defense",
    ),
    Case(
        "own_fumble_recovery",
        "Fumble recovered by the fumbling team, no score: eligible; the same offense "
        "keeps the ball on the next play.",
        True,
        "none",
    ),
    Case(
        "opponent_fumble_recovery",
        "Fumble recovered by the other team, no score: eligible; the ball changes sides "
        "on the next play.",
        True,
        "none",
    ),
    Case(
        "interception_no_score",
        "Interception without a score: eligible; the ball changes sides on the next play.",
        True,
        "none",
    ),
    Case(
        "turnover_on_downs",
        "Failed fourth-down scrimmage play, no turnover flag or score: eligible; the ball "
        "changes sides on the next play.",
        True,
        "none",
    ),
    Case(
        "punt",
        "Punt: special teams, ineligible, no scoring event.",
        False,
        "none",
    ),
    Case(
        "offense_td_fumble_play_type",
        "Offense scores a touchdown on a play whose type contains 'Fumble': eligible; the "
        "ledger's non-offense marker ('fumble') still classes it non-offense.",
        True,
        "offense",
    ),
]


# ------------------------------------------------------------------ inputs
def load_sources() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, list[int], Path]:
    """Pinned v2, Silver plays, the pilot companion and its 849 game ids."""
    root = Path(os.environ["CFB_LAB_LOCAL_ROOT"]).expanduser()
    v2 = prepare.read_pinned(root, prepare.V2)
    plays = prepare.read_pinned(root, prepare.PLAYS)
    run = root / RECEIPT
    games = json.loads((run / "epa-pilot.json").read_text())["metadata"]["games"]
    companion = pd.read_parquet(run / "byplay_epa.parquet")
    if len(games) != 849:
        raise SystemExit(f"pilot receipt lists {len(games)} games, expected 849")
    return v2, plays, companion, [int(g) for g in games], root


def joined_plays(v2: pd.DataFrame, companion: pd.DataFrame, games: list[int]):
    """v2 rows of the pilot games with their companion fields, in play order."""
    rows = v2[v2["game_id"].isin(games)]
    merged = rows.merge(
        companion[[*KEY, *COMPANION_COLUMNS]], on=KEY, validate="one_to_one"
    )
    if len(merged) != len(rows):
        raise SystemExit("companion does not cover every v2 row of the pilot games")
    return order_plays(merged).reset_index(drop=True)


# ------------------------------------------------------------------ rule helpers
def team_deltas(plays: pd.DataFrame) -> pd.DataFrame:
    """Per play: how much the offense's and the defense's running score rose."""
    off, deff = np.zeros(len(plays)), np.zeros(len(plays))
    last: dict[tuple[int, str], float] = {}
    for i, row in enumerate(plays.itertuples(index=False)):
        for team, score, out in (
            (row.offense, row.offense_score, off),
            (row.defense, row.defense_score, deff),
        ):
            key = (row.game_id, team)
            out[i] = score - last.get(key, 0)
            last[key] = score
    return pd.DataFrame(
        {"offense_delta": off, "defense_delta": deff}, index=plays.index
    )


def next_live_offense(plays: pd.DataFrame) -> pd.Series:
    """Offense of the next non-dead play of the same game (NaN at the end)."""
    live = plays["play_type"].isin(DEAD_TYPES)
    offense = plays["offense"].mask(live)
    return offense.groupby(plays["game_id"]).transform(lambda s: s.bfill().shift(-1))


def touchdown_points(text: str) -> int:
    """Points a scoring play's own text accounts for: 7 with a kick, else 6."""
    return 7 if re.search(r"kick\)", text.lower()) else 6


def prepare_frame(plays: pd.DataFrame) -> pd.DataFrame:
    """Add score deltas, the next live offense and the common cleanliness precondition."""
    # Team identities as the ledger sees them (it canonicalizes provider team labels).
    plays = plays.assign(
        offense=plays["offense"].map(canonical_team),
        defense=plays["defense"].map(canonical_team),
    )
    out = plays.join(team_deltas(plays))
    out["next_offense"] = next_live_offense(out)
    out["lower"] = out["play_text"].fillna("").str.lower()
    out["clean_play"] = (
        out["quarter"].between(1, 4)
        & (out["garbage"] == 0)
        & (out["penalty"] == 0)
        & (out["twopoint"] == 0)
    )
    return out


def case_masks(f: pd.DataFrame) -> dict[str, pd.Series]:
    """Candidate plays per case (clean plays only); rules, not module output."""
    scrimmage, special = f["st"] == 0, f["st"] == 1
    none = (f["offense_delta"] == 0) & (f["defense_delta"] == 0)
    points = f["play_text"].fillna("").map(touchdown_points)
    defense_td = (
        (f["offense_delta"] == 0)
        & (f["defense_delta"] == points)
        & f["scoring"].astype(bool)
    )
    offense_td = (
        (f["defense_delta"] == 0)
        & (f["offense_delta"] == points)
        & f["scoring"].astype(bool)
    )
    changes_sides = f["next_offense"].notna() & (f["next_offense"] != f["offense"])
    keeps_ball = f["next_offense"] == f["offense"]
    ptype = f["play_type"]
    masks = {
        "pick_six": (ptype == "Interception Return Touchdown")
        & scrimmage
        & f["lower"].str.contains("intercept")
        & defense_td,
        "fumble_return_td": (ptype == "Fumble Return Touchdown")
        & scrimmage
        & f["lower"].str.contains("fumble")
        & ~f["lower"].str.contains("kickoff|punt")
        & defense_td,
        "kick_return_td": (ptype == "Kickoff Return Touchdown")
        & special
        & (f["lower"].str.contains("return"))
        & (f["offense_delta"] + f["defense_delta"] == points),
        "punt_return_td": (ptype == "Punt Return Touchdown")
        & special
        & f["lower"].str.contains("punt")
        & (f["offense_delta"] + f["defense_delta"] == points),
        "blocked_kick": ptype.isin(["Blocked Punt", "Blocked Field Goal"])
        & special
        & f["lower"].str.contains("block")
        & none,
        "safety": (ptype == "Safety")
        & scrimmage
        & f["lower"].str.contains("safety")
        & (f["offense_delta"] == 0)
        & (f["defense_delta"] == 2),
        "own_fumble_recovery": (ptype == "Fumble Recovery (Own)")
        & scrimmage
        & none
        & keeps_ball,
        "opponent_fumble_recovery": (ptype == "Fumble Recovery (Opponent)")
        & scrimmage
        & none
        & changes_sides,
        "interception_no_score": ptype.isin(
            ["Interception", "Pass Interception Return"]
        )
        & scrimmage
        & f["lower"].str.contains("intercept")
        & ~f["lower"].str.contains("touchdown|safety|\\btd\\b")
        & none
        & changes_sides,
        "turnover_on_downs": (f["down"] == 4)
        & ptype.isin(["Rush", "Pass Incompletion", "Pass Reception", "Sack"])
        & scrimmage
        & (f["yards_gained"] < f["yards_to_first"])
        & ~f["lower"].str.contains("fumbl|intercept|touchdown|\\btd\\b|1st")
        & (f["turnover"] == 0)
        & none
        & changes_sides,
        "punt": (ptype == "Punt") & special & f["lower"].str.contains("punt") & none,
        "offense_td_fumble_play_type": ptype.str.contains("Fumble")
        & scrimmage
        & offense_td,
    }
    return {name: mask & f["clean_play"] for name, mask in masks.items()}


# ------------------------------------------------------------------ game choice
def clean_games(v2_games: pd.DataFrame, games: list[int]) -> set[int]:
    """Games whose ledger has no quarantined event or possession and no overtime or ties."""
    pop = (
        v2_games[["season", "game_id", "week"]]
        .drop_duplicates()
        .assign(
            home_team="home",
            away_team="away",
            kickoff_utc="x",
            forecast_eligible=True,
        )
    )
    subset = v2_games[v2_games["game_id"].isin(games)]
    possessions, events = build_possession_ledger(
        byplay=subset,
        population=pop[pop["game_id"].isin(games)],
        play_identity="byplay_v2",
    )
    bad = set(events.loc[events["quality_reason"].notna(), "game_id"])
    bad |= set(possessions.loc[possessions["quality_reason"].notna(), "game_id"])
    flagged = (
        subset["drive_ambiguous"]
        | subset["play_order_unresolved"]
        | (subset["quarter"] >= 5)
        | (subset["quarter"] < 1)
    )
    bad |= set(subset.loc[flagged, "game_id"])
    return set(games) - bad


def candidate_table(f: pd.DataFrame, masks: dict[str, pd.Series]) -> pd.DataFrame:
    """One row per candidate play: case, game and play key."""
    parts = [
        f.loc[mask, ["game_id", "source_play_id"]].assign(case=name)
        for name, mask in masks.items()
    ]
    return pd.concat(parts, ignore_index=True)


def choose_games(cases: dict[str, dict[int, int]], sizes: pd.Series) -> list[int]:
    """Fewest games covering every case, then fewest plays (exhaustive, rarest case first)."""
    best: tuple[tuple[int, int], list[int]] | None = None

    def search(chosen: list[int], uncovered: set[str]) -> None:
        nonlocal best
        score = (len(chosen), int(sizes[chosen].sum()) if chosen else 0)
        if best is not None and score >= best[0] and uncovered:
            return
        if not uncovered:
            if best is None or score < best[0]:
                best = (score, list(chosen))
            return
        rarest = min(uncovered, key=lambda c: len(cases[c]))
        for game in sorted(cases[rarest], key=lambda g: sizes[g]):
            covered = {c for c in uncovered if game in cases[c]}
            search([*chosen, game], uncovered - covered)

    search([], set(cases))
    if best is None:
        raise SystemExit("no set of complete games covers every case")
    return sorted(best[1])


# ------------------------------------------------------------------ expected values
def possession_status(group: pd.DataFrame) -> str:
    """The complete-possession policy: every eligible play has EPA; none eligible is its own."""
    eligible = group[group["epa_eligible"]]
    if eligible.empty:
        return "zero_eligible"
    return "complete" if eligible["epa"].notna().all() else "incomplete"


def expected_row(case: Case, play: pd.Series, game: pd.DataFrame) -> dict:
    """Rule-derived expectation for one case play (``game`` is its complete game)."""
    mine = game[
        (game["drive_id"] == play["drive_id"]) & (game["offense"] == play["offense"])
    ]
    status = possession_status(mine)
    eligible = case.scrimmage
    if bool(play["epa_eligible"]) != eligible:
        raise SystemExit(
            f"{case.name}: companion epa_eligible={play['epa_eligible']} contradicts the "
            f"rule (eligible={eligible}) for {play['source_play_id']}"
        )
    retained = eligible and status == "complete"
    epa = play["epa"]
    event = case.scorer != "none"
    if event:
        if play["offense_delta"] > 0 and play["defense_delta"] == 0:
            team, pts = play["offense"], play["offense_delta"]
        elif play["defense_delta"] > 0 and play["offense_delta"] == 0:
            team, pts = play["defense"], play["defense_delta"]
        else:
            raise SystemExit(f"{case.name}: no single scoring team for the play")
        if case.scorer == "defense" and team != play["defense"]:
            raise SystemExit(f"{case.name}: scorer is not the defense")
        if case.scorer == "offense" and team != play["offense"]:
            raise SystemExit(f"{case.name}: scorer is not the offense")
        marked = any(m in play["play_type"].lower() for m in NON_OFFENSE_MARKERS)
        category = (
            "regulation_non_offense"
            if marked or team != play["offense"]
            else "eligible_regulation_offense"
        )
    else:
        team, pts, category = "", 0, NO_SCORING_EVENT
    return {
        "case": case.name,
        "season": int(play["season"]),
        "game_id": int(play["game_id"]),
        "source_play_id": play["source_play_id"],
        "play_type": play["play_type"],
        "play_text": play["play_text"],
        "drive_id": play["drive_id"],
        "offense": play["offense"],
        "defense": play["defense"],
        "possession_id": possession_id_for_v2(
            play["season"], play["game_id"], play["drive_id"], play["offense"]
        ),
        "scoring_team": team,
        "scoring_points": int(pts),
        "scoring_category": category,
        "epa_eligible": eligible,
        "possession_status": status,
        "retained": retained,
        "retained_plays_contribution": int(retained),
        "epa_contribution": float(epa) if retained else 0.0,
        "epa": float(epa) if pd.notna(epa) else np.nan,
        "rule": case.rule,
    }


def team_game_expected(plays: pd.DataFrame) -> pd.DataFrame:
    """Independent offense/defense counts per team-game (the aggregate's mirror, redone)."""
    status = plays.groupby(["game_id", "drive_id", "offense"]).apply(
        possession_status, include_groups=False
    )
    plays = plays.join(
        status.rename("possession_status"), on=["game_id", "drive_id", "offense"]
    )
    plays = plays.assign(
        retained=plays["epa_eligible"] & (plays["possession_status"] == "complete")
    )
    plays["contribution"] = plays["epa"].where(plays["retained"], 0.0)
    rows = []
    for (game_id, team), part in plays.groupby(["game_id", "offense"]):
        opponent = part["defense"].iloc[0]
        poss = part.groupby("drive_id")["possession_status"].first()
        counts = {
            "eligible_plays": int(part["epa_eligible"].sum()),
            "valued_plays": int((part["epa_eligible"] & part["epa"].notna()).sum()),
            "retained_plays": int(part["retained"].sum()),
            "epa_sum": float(part["contribution"].sum()),
            "complete_possessions": int((poss == "complete").sum()),
            "incomplete_possessions": int((poss == "incomplete").sum()),
            "zero_eligible_possessions": int((poss == "zero_eligible").sum()),
        }
        rows.append(
            {
                "game_id": game_id,
                "team": team,
                "opponent": opponent,
                "role": "offense",
                **counts,
            }
        )
        rows.append(
            {
                "game_id": game_id,
                "team": opponent,
                "opponent": team,
                "role": "defense",
                **counts,
            }
        )
    return (
        pd.DataFrame(rows)
        .sort_values(["game_id", "team", "role"])
        .reset_index(drop=True)
    )


# ------------------------------------------------------------------ direction plays
_SPOT = re.compile(
    r"(?:run|rush(?:ed)?|pass complete to [^.]*?) for (?P<gain>no gain|a loss of \d+ y(?:ar)?ds?|-?\d+ y(?:ar)?ds?)"
    r" to the (?P<token>[A-Za-z&.']+) (?P<line>\d{1,2})(?: for a 1ST down)?$",
    re.IGNORECASE,
)


def _loose_match(token: str, team: str) -> bool:
    """Whether the abbreviation's letters appear in order in the team name."""
    letters = iter(re.sub(r"[^a-z]", "", team.lower()))
    return all(ch in letters for ch in re.sub(r"[^a-z]", "", token.lower()))


def direction_candidates(f: pd.DataFrame) -> pd.DataFrame:
    """Scrimmage plays whose text ends at a named yard line, with the start derived from text.

    The text names where the play ENDED; the start is that spot plus the gain in the text. The
    side (own or opponent) comes from matching the spot's team abbreviation to exactly one of
    the two team names. The start's yards to goal is then ``100 - line`` for the offense's own
    side or ``line`` for the opponent's, plus the gain. Silver ``yards_to_goal`` is not used.
    """
    rows = []
    sub = f[
        (f["st"] == 0)
        & f["clean_play"]
        & f["play_type"].isin(["Rush", "Pass Reception"])
        & (f["turnover"] == 0)
    ]
    for r in sub.itertuples(index=False):
        text = (r.play_text or "").strip()
        m = _SPOT.search(text)
        if not m or re.search(r"fumbl|lateral|touchback", text, re.IGNORECASE):
            continue
        own = _loose_match(m["token"], r.offense)
        opp = _loose_match(m["token"], r.defense)
        if own == opp:
            continue
        gain_text = m["gain"].lower()
        if gain_text == "no gain":
            gain = 0
        elif gain_text.startswith("a loss"):
            gain = -int(re.search(r"\d+", gain_text)[0])
        else:
            gain = int(re.search(r"-?\d+", gain_text)[0])
        line = int(m["line"])
        end_ytg = 100 - line if own else line
        start_ytg = end_ytg + gain
        # Keep plays that start and end on the side the text names, so that the named
        # yard line and the start bin point the same way (own: 51-99, opponent: 1-49).
        same_side = (
            51 <= min(start_ytg, end_ytg) and max(start_ytg, end_ytg) <= 99
            if own
            else 1 <= min(start_ytg, end_ytg) and max(start_ytg, end_ytg) <= 49
        )
        if not same_side:
            continue
        rows.append(
            {
                "season": r.season,
                "game_id": r.game_id,
                "source_play_id": r.source_play_id,
                "offense": r.offense,
                "defense": r.defense,
                "play_type": r.play_type,
                "play_text": text,
                "text_side": "own" if own else "opponent",
                "text_yard_line": line,
                "text_gain": gain,
                "expected_start_yards_to_goal": start_ytg,
            }
        )
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ main flow
EXPECTED_BIN = [
    (1, 20, "opponent_red_zone"),
    (21, 49, "opponent_territory"),
    (50, 79, "own_territory"),
    (80, 99, "own_deep"),
]


def expected_bin(ytg: int) -> str:
    """The contract's offense-relative bin for a start ``yards_to_goal``."""
    for low, high, name in EXPECTED_BIN:
        if low <= ytg <= high:
            return name
    return "invalid"


def pick_direction(direction: pd.DataFrame, chosen: list[int]) -> pd.DataFrame:
    """Two plays per bin, preferring the chosen games, then the smallest game id."""
    direction = direction.assign(
        expected_bin=direction["expected_start_yards_to_goal"].map(expected_bin)
    )
    direction = direction[direction["expected_bin"] != "invalid"]
    direction = direction.assign(in_chosen=direction["game_id"].isin(chosen))
    ordered = direction.sort_values(
        ["in_chosen", "game_id", "source_play_id"], ascending=[False, True, True]
    )
    picks = ordered.groupby("expected_bin", sort=True).head(2)
    return (
        picks.drop(columns="in_chosen")
        .sort_values(["text_side", "expected_bin"])
        .reset_index(drop=True)
    )


def propose(v2: pd.DataFrame, companion: pd.DataFrame, games: list[int]):
    """Candidates, clean games and the chosen cover."""
    f = prepare_frame(joined_plays(v2, companion, games))
    masks = case_masks(f)
    cand = candidate_table(f, masks)
    sizes = f.groupby("game_id").size()
    by_case = {}
    for name in masks:
        pool = cand[cand["case"] == name]["game_id"].drop_duplicates()
        small = sorted(pool, key=lambda g: sizes[g])
        by_case[name] = small
    shortlist = sorted(
        {g for pool in by_case.values() for g in pool[: 3 * CANDIDATES_PER_CASE]}
    )
    clean = clean_games(v2, shortlist)
    covers = {
        name: {g: sizes[g] for g in pool if g in clean}
        for name, pool in by_case.items()
    }
    covers = {
        n: dict(
            itertools.islice(
                sorted(c.items(), key=lambda kv: kv[1]), CANDIDATES_PER_CASE
            )
        )
        for n, c in covers.items()
    }
    empty = [n for n, c in covers.items() if not c]
    if empty:
        raise SystemExit(f"no clean complete game holds a candidate for {empty}")
    chosen = choose_games(covers, sizes)
    return f, masks, covers, chosen


def case_plays(f: pd.DataFrame, masks: dict[str, pd.Series], chosen: list[int]):
    """The one play per case: the first candidate (play order) inside the chosen games.

    A case never reuses a play already taken by an earlier case.
    """
    taken: set[tuple[int, str]] = set()
    picked = []
    for case in CASES:
        pool = f[masks[case.name] & f["game_id"].isin(chosen)]
        pool = pool[
            [
                (g, p) not in taken
                for g, p in zip(pool["game_id"], pool["source_play_id"])
            ]
        ]
        row = pool.iloc[0]
        taken.add((row["game_id"], row["source_play_id"]))
        picked.append((case, row))
    return picked


def write_fixtures(
    v2: pd.DataFrame,
    silver: pd.DataFrame,
    companion: pd.DataFrame,
    games: list[int],
    root: Path,
) -> dict:
    f, masks, covers, chosen = propose(v2, companion, games)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    rows = v2[v2["game_id"].isin(chosen)].merge(
        companion[[*KEY, *COMPANION_COLUMNS]], on=KEY, validate="one_to_one"
    )
    silver_ytg = (
        silver[["season", "game_id", "play_id", "yards_to_goal"]]
        .rename(
            columns={
                "play_id": "source_play_id",
                "yards_to_goal": "silver_yards_to_goal",
            }
        )
        .assign(source_play_id=lambda d: d["source_play_id"].astype(str))
        .drop_duplicates()
    )
    rows = rows.merge(silver_ytg, on=KEY, how="left", validate="one_to_one")
    rows = order_plays(rows).reset_index(drop=True)
    rows.to_csv(OUT_DIR / "plays.csv", index=False)
    population_frame(silver, rows, chosen).to_csv(
        OUT_DIR / "population.csv", index=False
    )

    chosen_frame = f[f["game_id"].isin(chosen)]
    expected = pd.DataFrame(
        [
            expected_row(
                case, play, chosen_frame[chosen_frame["game_id"] == play["game_id"]]
            )
            for case, play in case_plays(f, masks, chosen)
        ]
    )
    expected.to_csv(OUT_DIR / "expected.csv", index=False)
    team_game_expected(chosen_frame).to_csv(
        OUT_DIR / "team_game_expected.csv", index=False
    )

    direction = pick_direction(direction_candidates(f), chosen).merge(
        silver_ytg, on=KEY, how="left", validate="one_to_one"
    )
    direction.to_csv(OUT_DIR / "direction.csv", index=False)

    flags = flag_differences(v2, silver, chosen, root)
    (OUT_DIR / "engine_v2_flag_differences.json").write_text(
        json.dumps(flags, indent=2, sort_keys=True, default=str) + "\n"
    )
    return {
        "games": chosen,
        "plays": len(rows),
        "cases": expected[["case", "game_id", "source_play_id"]].to_dict("records"),
        "flag_differences": {
            k: v["by_category"]
            for k, v in flags.items()
            if isinstance(v, dict) and "by_category" in v
        },
    }


def population_frame(silver: pd.DataFrame, rows: pd.DataFrame, chosen: list[int]):
    """The explicit game population ``build_measurements`` reads, for the chosen games.

    Teams come from Silver ``plays`` (``home``/``away``, canonicalized as the ledger does) and
    ``week`` from v2. There is no pinned 2021 games source in the lab mirror (it holds only
    byplay, drives and plays), so there are no final scores and no ``outcome_valid``, and
    ``kickoff_utc`` is a fixed placeholder (``PLACEHOLDER_KICKOFF``) that ``build_measurements``
    only passes through to its observations; it is not a kickoff time.
    """
    part = silver[silver["game_id"].isin(chosen)]
    teams = part.groupby("game_id")[["home", "away"]].agg(
        lambda s: s.dropna().unique().tolist()
    )
    if (teams.map(len) != 1).any().any():
        raise SystemExit("a chosen game has several home or away team names in Silver")
    weeks = rows.groupby("game_id")["week"].first()
    return pd.DataFrame(
        {
            "season": 2021,
            "game_id": teams.index,
            "week": weeks.loc[teams.index].to_numpy(),
            "kickoff_utc": PLACEHOLDER_KICKOFF,
            "home_team": teams["home"].map(lambda v: canonical_team(v[0])).to_numpy(),
            "away_team": teams["away"].map(lambda v: canonical_team(v[0])).to_numpy(),
            "forecast_eligible": True,
        }
    ).reset_index(drop=True)


def flag_differences(
    v2: pd.DataFrame, silver: pd.DataFrame, games: list[int], root: Path
):
    """Engine-versus-v2 flag differences on the fixture games, categorized."""
    from cks_picks_cfb.epa.clock import load_recovered_clock
    from cks_picks_cfb.epa.fields import companion_from_scored, score_v2_plays
    from cks_picks_cfb.epa.model import EPModel, FGModel
    from scripts.research import cfbfastr_epa_pilot as pilot

    ep, fg = EPModel.load(), FGModel.load()
    v2s = v2[v2["game_id"].isin(games)]
    plays = silver[silver["game_id"].isin(games)]
    scored = score_v2_plays(
        v2s,
        plays,
        season=2021,
        ep=ep,
        fg=fg,
        recovered_clock=load_recovered_clock(2021, root),
    )
    companion = companion_from_scored(v2s, scored, ep)
    frame = pilot.analysis_frame(v2s, companion, scored)
    report = pilot.reconciliation(frame)
    return {
        "games": games,
        "plays_compared": len(frame),
        **{
            name: {
                "by_category": report[name]["by_category"],
                "mismatches": report[name]["mismatches"],
                "list": report[name]["list"],
            }
            for name in ("scoring", "turnover", "possession_change")
        },
        "compared": report["compared"],
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--propose", action="store_true")
    mode.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    v2, silver, companion, games, root = load_sources()
    if args.propose:
        f, masks, covers, chosen = propose(v2, companion, games)
        for name, pool in covers.items():
            print(
                f"{name}: {len(pool)} clean candidate games; smallest {dict(list(pool.items())[:3])}"
            )
        print("chosen games:", chosen)
        for case, play in case_plays(f, masks, chosen):
            print(
                case.name,
                play["game_id"],
                play["source_play_id"],
                play["play_text"][:90],
            )
        return
    print(
        json.dumps(
            write_fixtures(v2, silver, companion, games, root), indent=2, default=str
        )
    )


if __name__ == "__main__":
    main()
