#!/usr/bin/env python3
"""Size the 2026 ``Fumble`` EPA coverage gap and compare candidate rules (read-only).

    PYTHONPATH=src:. uv run python scripts/analysis/epa_fumble_coverage.py \\
        --run-dir <artifacts>/season/2026/epa-candidate/season-2026-0b05a41b44b750330074c196

Inputs are the refs of the committed derived EPA manifest (read from the Preview lake) and
the staged candidate's run directory. Every candidate is scored in memory; nothing is written
except the report under ``--out``. The run stops unless the unchanged rule reproduces both
the pinned ``byplay_epa`` and the served snapshot values exactly.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
from dotenv import load_dotenv

from cks_picks_cfb.charts.team_epa import build_team_epa_snapshots, build_team_game_epa
from cks_picks_cfb.data.lake import DatasetRef, read_dataset
from cks_picks_cfb.data.play_identity import BYPLAY_V2
from cks_picks_cfb.data.storage import get_storage
from cks_picks_cfb.epa import EPModel, FGModel
from cks_picks_cfb.epa.aggregate import (
    PLAY_KEY,
    play_components,
    possession_components,
    possession_play_map,
)
from cks_picks_cfb.epa.candidate import THROUGH_WEEK, in_scope_game_ids
from cks_picks_cfb.epa.fields import companion_from_scored, score_v2_plays
from cks_picks_cfb.epa.team_input import build_epa_team_games
from cks_picks_cfb.ratings.possession_measurements import build_possession_ledger
from scripts.pipeline.build_epa_candidate import _input_ref, plays_ref

SEASON = 2026
MANIFEST = Path("conf/season/2026/revision_manifest_w16_epa_v1.json")
OUT = Path("docs/plans/2026-12-09/cfbfastr-epa-adoption-evidence/fumble")
#: Newest full-season Silver ``plays`` version per earlier season in the Preview lake.
HISTORY = {
    2015: "3f9a66519bdf",
    2016: "4f44169a3679",
    2017: "cbbb83533432",
    2018: "4709987c41cc",
    2019: "c012fe1be4f5",
    2021: "0a3314a3d48c",
    2022: "500e08edceec",
    2023: "453693233200",
    2024: "ce61a0dcfc0d",
    2025: "dc723a9699bb",
}
MARKERS = {"Timeout", "End Period", "End of Half", "End of Game", "End of Regulation"}
LOST_FUMBLE = ("Fumble Recovery (Opponent)", "Fumble Return Touchdown")
#: First match wins: play text -> the provider play type the text describes.
ACTIONS = (
    (r"kickoff", "Kickoff"),
    (r"kick attempt", None),
    (r"pass intercepted", "Pass Interception Return"),
    (r"sacked", "Sack"),
    (r"pass incomplete", "Pass Incompletion"),
    (r"pass complete|pass to .+ for ", "Pass Reception"),
    (r"\brush", "Rush"),
)


def type_from_text(text: str) -> str | None:
    """The play type a ``Fumble`` row's text describes; ``None`` for a row that is no play."""
    for pattern, play_type in ACTIONS:
        if re.search(pattern, str(text), re.IGNORECASE):
            return play_type
    return None


def _ordered(plays: pd.DataFrame) -> pd.DataFrame:
    """Plays in cfbfastR order: game, then play id compared as a digit string."""
    ids = plays["play_id"].astype(str)
    return plays.assign(_n=ids.str.len(), _id=ids).sort_values(["game_id", "_n", "_id"])


def next_snap_types(plays: pd.DataFrame) -> pd.Series:
    """Own or Opponent recovery for each ``Fumble`` row, from who runs the next play."""
    ordered = _ordered(plays)
    snaps = ordered[~ordered["play_type"].isin(MARKERS)]
    following = snaps.groupby("game_id")["offense"].shift(-1)
    kept = (following == snaps["offense"]) | following.isna()
    labels = pd.Series(
        np.where(kept, "Fumble Recovery (Own)", "Fumble Recovery (Opponent)"),
        index=snaps.index,
    )
    return labels[snaps["play_type"] == "Fumble"]


def score(v2, plays, engine_types: pd.Series | None, ep, fg) -> pd.DataFrame:
    """``byplay_epa_v1`` rows with ``engine_types`` (play type per play key) swapped in.

    Only the EPA engine input and eligibility see the new type. A null type drops the row
    from the engine sequence and leaves it unscored and ineligible.
    """
    v2_in, plays_in, drop = v2, plays, pd.Series(False, index=v2.index)
    if engine_types is not None:
        keys = pd.MultiIndex.from_frame(v2[PLAY_KEY])
        new = pd.Series(engine_types.reindex(keys).to_numpy(), index=v2.index)
        hit = pd.Series(keys.isin(engine_types.index), index=v2.index)
        drop = hit & new.isna()
        v2_in = v2.assign(play_type=v2["play_type"].mask(hit & new.notna(), new))
        silver = pd.MultiIndex.from_frame(
            plays[["season", "game_id", "source_play_id"]]
        )
        swapped = pd.Series(engine_types.reindex(silver).to_numpy(), index=plays.index)
        plays_in = plays.assign(
            play_type=plays["play_type"].mask(swapped.notna(), swapped)
        )
    scored = score_v2_plays(
        v2_in[~drop],
        plays_in.drop(columns="source_play_id"),
        season=SEASON,
        ep=ep,
        fg=fg,
        recovered_clock=None,
    )
    companion = companion_from_scored(v2_in[~drop], scored, ep)
    if drop.any():
        rows = v2[drop]
        dropped = pd.DataFrame(
            {
                **{c: rows[c].to_numpy() for c in PLAY_KEY},
                "ppa": rows["ppa"].astype("float64").to_numpy(),
                "ep_before": np.nan,
                "ep_after": np.nan,
                "epa": np.nan,
                "epa_eligible": False,
                "epa_missing_reason": "not_a_play",
                "epa_model_version": ep.version,
            }
        )
        companion = pd.concat([companion, dropped], ignore_index=True)
    return companion


def tables(v2, companion, games, game_stats, active_week):
    """Team-game metrics and serving snapshots of one scored season."""
    metrics = build_epa_team_games(v2, companion, games)
    game_epa = build_team_game_epa(metrics, game_stats)
    snapshots = build_team_epa_snapshots(
        game_epa, season=SEASON, active_week=active_week
    )
    return game_epa, snapshots


def impact(base: pd.DataFrame, new: pd.DataFrame, as_of: int) -> dict:
    """Season-to-date changes of the two adjusted offense and defense measures."""
    key = ["team", "role", "metric"]

    def pick(s: pd.DataFrame) -> pd.DataFrame:
        ranked = s[(s.as_of_week == as_of) & s.adjusted_rank.notna()]
        columns = ["raw", "adjusted", "adjusted_rank", "cohort_size"]
        return ranked.set_index(key)[columns].astype(float)

    joined = pick(base).join(pick(new), lsuffix="_now", rsuffix="_new", how="inner")
    joined["rank_change"] = joined.adjusted_rank_new - joined.adjusted_rank_now
    out = {}
    for (role, metric), rows in joined.groupby(level=["role", "metric"]):
        rows = rows.droplevel(["role", "metric"])
        delta = rows.adjusted_new - rows.adjusted_now
        top = rows.loc[rows.rank_change.abs().sort_values(ascending=False).index[:5]]
        out[f"{role}:{metric}"] = {
            "teams": len(rows),
            "max_abs_adjusted_change": round(float(delta.abs().max()), 4),
            "mean_abs_adjusted_change": round(float(delta.abs().mean()), 4),
            "max_abs_raw_change": round(
                float((rows.raw_new - rows.raw_now).abs().max()), 4
            ),
            "teams_changing_rank": int((rows.rank_change != 0).sum()),
            "max_rank_change": int(rows.rank_change.abs().max()),
            "largest": [
                {
                    "team": team,
                    "rank_now": int(r.adjusted_rank_now),
                    "rank_new": int(r.adjusted_rank_new),
                    "adjusted_now": round(float(r.adjusted_now), 3),
                    "adjusted_new": round(float(r.adjusted_new), 3),
                }
                for team, r in top.iterrows()
            ],
        }
    return out


def coverage(companion, game_epa, base_companion, types: pd.Series | None) -> dict:
    """Possession coverage and how far the rule moves plays it did not retype."""
    both = companion.set_index(PLAY_KEY).join(
        base_companion.set_index(PLAY_KEY), rsuffix="_now"
    )
    untouched = both if types is None else both[~both.index.isin(types.index)]
    moved = ~np.isclose(untouched.epa, untouched.epa_now, atol=1e-12, equal_nan=True)
    complete = int(game_epa.off_complete_possessions.sum())
    incomplete = int(game_epa.off_incomplete_possessions.sum())
    eligible = companion[companion.epa_eligible]
    return {
        "complete_possessions": complete,
        "incomplete_possessions": incomplete,
        "incomplete_pct": round(100 * incomplete / (complete + incomplete), 3),
        "unvalued_eligible_plays": int(eligible.epa.isna().sum()),
        "other_plays_changed": int(moved.sum()),
        "other_plays_max_abs_change": round(
            float((untouched.epa - untouched.epa_now).abs().max()), 3
        ),
    }


def recovered(base_game_epa, game_epa) -> dict:
    """Mean EPA of the possessions a rule restores, against those already retained."""
    now = base_game_epa[["off_epa_sum", "off_complete_possessions"]].sum()
    new = game_epa[["off_epa_sum", "off_complete_possessions"]].sum()
    added = new - now
    return {
        "possessions": int(added.off_complete_possessions),
        "mean_epa": round(float(added.off_epa_sum / added.off_complete_possessions), 3),
        "mean_epa_already_retained": round(
            float(now.off_epa_sum / now.off_complete_possessions), 3
        ),
    }


def signs(values: pd.Series) -> dict:
    return {
        "n": len(values),
        "mean_epa": round(float(values.mean()), 3),
        "negative_share": round(float((values < 0).mean()), 3),
        "positive": int((values > 0).sum()),
    }


def play_keys(frame: pd.DataFrame) -> pd.MultiIndex:
    return pd.MultiIndex.from_frame(frame[PLAY_KEY])


def fumble_signs(v2, plays, games, game_stats, base, retyped) -> dict:
    """EPA signs of fumble plays and of the possessions that hold them.

    Lost fumbles are read from the current values. ``Fumble`` rows and the
    possessions they restore are read from the ``retyped`` (text type) values.
    """
    ids = set(games.game_id.astype(int))
    ledger, _ = build_possession_ledger(
        byplay=v2[v2.game_id.isin(ids)],
        population=pd.DataFrame({"season": SEASON, "game_id": sorted(ids)}),
        play_identity=BYPLAY_V2,
    )
    play_map = possession_play_map(ledger)

    def by_possession(companion):
        mapped = play_components(companion[companion.game_id.isin(ids)], play_map)
        return mapped, possession_components(mapped).set_index("possession_id")

    base_plays, now = by_possession(base)
    new_plays, new = by_possession(retyped)
    lost = base.set_index(PLAY_KEY).loc[play_keys(v2[v2.play_type.isin(LOST_FUMBLE)])]
    fumbles = plays[plays.play_type == "Fumble"]
    mentions = fumbles.play_text.fillna("").str.contains("fumble", case=False)
    rows = retyped.set_index(PLAY_KEY)

    def fumble_rows(mask):
        picked = rows.loc[play_keys(fumbles[mask])]
        return picked[picked.epa_eligible].epa.dropna()

    def holding(mapped, mask):
        return set(mapped[play_keys(mapped).isin(play_keys(mask))].possession_id)

    complete = now[now.status == "complete"]
    lost_ids = holding(base_plays, v2[v2.play_type.isin(LOST_FUMBLE)])
    # Restored possessions, on the team-games the serving tables hold.
    provider = {
        (int(g.game_id), getattr(g, side)): getattr(g, f"{side}_provider")
        for g in games.itertuples(index=False)
        for side in ("home_team", "away_team")
    }
    served = set(zip(game_stats.game_id.astype(int), game_stats.team))
    restored = new[
        (new.status == "complete")
        & (now.status.reindex(new.index) != "complete")
        & [(int(g), provider[g, o]) in served for g, o in zip(new.game_id, new.offense)]
    ]
    spoken = restored.index.isin(holding(new_plays, fumbles[mentions]))
    return {
        "lost_fumble_plays": signs(lost[lost.epa_eligible].epa.dropna()),
        "fumble_rows_text_mentions_fumble": signs(fumble_rows(mentions)),
        "fumble_rows_no_fumble_in_text": signs(fumble_rows(~mentions)),
        "possessions_with_lost_fumble": signs(
            complete[complete.index.isin(lost_ids)].epa_sum
        ),
        "possessions_without_lost_fumble": signs(
            complete[~complete.index.isin(lost_ids)].epa_sum
        ),
        "restored_text_mentions_fumble": signs(restored[spoken].epa_sum),
        "restored_no_fumble_in_text": signs(restored[~spoken].epa_sum),
    }


def disagreement(first, second, index, types) -> dict:
    """Eligible ``Fumble`` rows two rules value differently, by the type the text gives."""
    a = first.set_index(PLAY_KEY).loc[index]
    b = second.set_index(PLAY_KEY).loc[index]
    gap = (a.epa.fillna(0) - b.epa.fillna(0)).abs()
    differs = (a.epa_eligible != b.epa_eligible) | (gap > 0.1)
    return {
        "rows": int(differs.sum()),
        "by_text_type": types[differs.to_numpy()]
        .fillna("no play")
        .value_counts()
        .to_dict(),
        "max_abs_epa_gap": round(float(gap.max()), 3),
    }


def label_profile(v2, plays, base) -> dict:
    """What the 2026 ``Fumble`` rows are."""
    fumbles = plays[plays.play_type == "Fumble"]
    keys = pd.MultiIndex.from_frame(fumbles[["season", "game_id", "source_play_id"]])
    rows = base.set_index(PLAY_KEY).loc[keys]
    text = fumbles.play_text.fillna("")
    recovery = next_snap_types(plays).reindex(fumbles.index)
    flags = v2.set_index(PLAY_KEY).loc[keys]
    return {
        "rows": len(fumbles),
        "eligible": int(rows.epa_eligible.sum()),
        "eligible_without_epa": int((rows.epa_eligible & rows.epa.isna()).sum()),
        "missing_reasons": rows.epa_missing_reason.fillna("valued")
        .value_counts()
        .to_dict(),
        "text_mentions_fumble": int(text.str.contains("fumble", case=False).sum()),
        "text_says_out_of_bounds": int(text.str.contains("out of bounds").sum()),
        "text_says_recovered": int(text.str.contains("recover", case=False).sum()),
        "text_type": text.map(lambda t: type_from_text(t) or "no play")
        .value_counts()
        .to_dict(),
        "next_snap": recovery.fillna("no next snap").value_counts().to_dict(),
        "by_week": fumbles.week.value_counts().sort_index().to_dict(),
        "teams": int(fumbles.offense.nunique()),
        "games": int(fumbles.game_id.nunique()),
        "most_per_team": fumbles.offense.value_counts().head(8).to_dict(),
        "v2_dropback_or_rush_attempt": int(
            ((flags.dropback == 1) | (flags.rush_attempt == 1)).sum()
        ),
        "v2_success_not_null": int(flags.success.notna().sum()),
    }


def history(reader) -> dict:
    listed = reader.list_files("lake/silver/dataset=plays/")
    out = {}
    for season, version in HISTORY.items():
        (uri,) = [
            f
            for f in listed
            if f"version={version}" in f and f.endswith("manifest.json")
        ]
        meta = json.loads(reader.read_bytes(uri))
        ref = DatasetRef(
            "plays",
            meta["version_id"],
            meta["schema_version"],
            meta["content_sha"],
            meta["uri"],
        )
        plays = read_dataset(reader, ref)
        rows = plays[plays.play_type == "Fumble"]
        out[season] = {
            "version_id": meta["version_id"],
            "plays": len(plays),
            "fumble_label": len(rows),
            "text_type": rows.play_text.map(lambda t: type_from_text(t) or "no play")
            .value_counts()
            .to_dict(),
        }
    return out


def markdown(report: dict) -> str:
    lines = [
        "# 2026 `Fumble` coverage: candidate comparison",
        "",
        "Generated by `scripts/analysis/epa_fumble_coverage.py`; full numbers in "
        "`report.json`.",
        "",
        "## Coverage",
        "",
        "| Rule | Incomplete possessions | % | Unvalued eligible plays | "
        "Other plays re-valued | Largest such change (EPA) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, c in report["coverage"].items():
        lines.append(
            f"| {name} | {c['incomplete_possessions']} | {c['incomplete_pct']} | "
            f"{c['unvalued_eligible_plays']} | {c['other_plays_changed']} | "
            f"{c['other_plays_max_abs_change']} |"
        )
    lines += [
        "",
        "## Restored possessions",
        "",
        "| Rule | Restored | Mean EPA of restored | Mean EPA of those already kept |",
        "|---|---:|---:|---:|",
    ]
    for name, r in report["restored_possessions"].items():
        lines.append(
            f"| {name} | {r['possessions']} | {r['mean_epa']} | "
            f"{r['mean_epa_already_retained']} |"
        )
    lines += [
        "",
        "## EPA signs",
        "",
        "Plays are single scrimmage EPA values; possessions are summed EPA. Fumble rows "
        "and restored possessions use the text type rule.",
        "",
        "| Group | Count | Mean EPA | Share negative |",
        "|---|---:|---:|---:|",
    ]
    for name, v in report["fumble_signs"].items():
        lines.append(
            f"| {name.replace('_', ' ')} | {v['n']} | {v['mean_epa']} | "
            f"{v['negative_share']} |"
        )
    lines += [
        "",
        "## Season-to-date adjusted values against the current candidate",
        "",
        "| Rule | Role and metric | Teams changing rank | Largest rank move | "
        "Largest value change | Mean value change |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for name, groups in report["impact"].items():
        for group, v in groups.items():
            lines.append(
                f"| {name} | {group} | {v['teams_changing_rank']} of {v['teams']} | "
                f"{v['max_rank_change']} | {v['max_abs_adjusted_change']} | "
                f"{v['mean_abs_adjusted_change']} |"
            )
    lines += ["", "## Largest offense EPA/possession rank moves", ""]
    for name, groups in report["impact"].items():
        moves = ", ".join(
            f"{t['team']} {t['rank_now']} to {t['rank_new']}"
            for t in groups["offense:epa_per_possession"]["largest"]
        )
        lines.append(f"- **{name}:** {moves}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)
    load_dotenv()
    reader = get_storage(environment="preview")

    inputs = json.loads(MANIFEST.read_text())["inputs"]
    games_ref = _input_ref("games", inputs["schedule"])
    teams_ref = _input_ref("teams", inputs["teams"])
    byplay_ref = _input_ref("byplay", inputs["byplay"])
    plays = read_dataset(
        reader,
        plays_ref(reader, byplay_ref, {"games": games_ref, "teams": teams_ref}),
    )
    scope = in_scope_game_ids(read_dataset(reader, games_ref), THROUGH_WEEK)
    plays = plays[plays.game_id.astype("int64").isin(scope)].reset_index(drop=True)
    plays["source_play_id"] = plays.play_id.astype(str)
    v2 = read_dataset(
        reader, _input_ref("byplay", inputs["byplay_v2"], schema_version="byplay_v2")
    ).reset_index(drop=True)
    pinned = read_dataset(
        reader,
        _input_ref("byplay_epa", inputs["byplay_epa"], schema_version="byplay_epa_v1"),
    )
    for frame in (v2, pinned):
        frame["source_play_id"] = frame.source_play_id.astype(str)

    payload = json.loads((args.run_dir / "serving-projections.json").read_text())
    served = pd.DataFrame(payload["team_epa_snapshots"])
    game_stats = pd.DataFrame(payload["team_game_stats"])
    active_week = int(served.as_of_week.max())
    schedule = pd.read_parquet(args.run_dir / "schedule.parquet")
    games = schedule[schedule.game_id.isin(scope & set(plays.game_id.astype(int)))]
    games = games[games.game_id.isin(game_stats.game_id)]

    ep, fg = EPModel.load(), FGModel.load()
    base = score(v2, plays, None, ep, fg)
    check = base.set_index(PLAY_KEY).join(pinned.set_index(PLAY_KEY), rsuffix="_pinned")
    if not np.isclose(
        check.epa, check.epa_pinned, rtol=0, atol=1e-12, equal_nan=True
    ).all():
        raise SystemExit("STOP: re-scoring does not reproduce the pinned byplay_epa")
    game_epa, snapshots = tables(v2, base, games, game_stats, active_week)
    key = ["as_of_week", "team", "role", "metric"]
    values = ["raw", "adjusted", "adjusted_rank"]
    mine = snapshots.set_index(key)[values].astype(float).sort_index()
    theirs = served.set_index(key)[values].astype(float).sort_index()
    if not (
        list(mine.index) == list(theirs.index)
        and np.isclose(mine, theirs, rtol=0, atol=1e-9, equal_nan=True).all()
    ):
        raise SystemExit("STOP: rebuilt snapshots differ from the served candidate")

    fumbles = plays[plays.play_type == "Fumble"]
    index = pd.MultiIndex.from_frame(fumbles[["season", "game_id", "source_play_id"]])
    zero = base.copy()
    hole = (
        pd.MultiIndex.from_frame(zero[PLAY_KEY]).isin(index)
        & zero.epa_eligible
        & zero.epa.isna()
    )
    zero.loc[hole, "epa"] = 0.0
    zero.loc[hole, "epa_missing_reason"] = None
    rules = {
        "next_snap": pd.Series(
            next_snap_types(plays).reindex(fumbles.index).to_numpy(), index=index
        ),
        "text_type": pd.Series(
            [type_from_text(t) for t in fumbles.play_text], index=index, dtype=object
        ),
    }
    scored = {
        name: (score(v2, plays, types, ep, fg), types) for name, types in rules.items()
    }
    scored["zero_epa"] = (zero, pd.Series(None, index=index, dtype=object))

    report = {
        "season": SEASON,
        "manifest": MANIFEST.as_posix(),
        "candidate_run": args.run_dir.name,
        "as_of_week": active_week,
        "label": label_profile(v2, plays, base),
        "history": history(reader),
        "coverage": {"current": coverage(base, game_epa, base, None)},
        "impact": {},
        "retyped_plays": {},
        "restored_possessions": {},
        "next_snap_vs_text_type": disagreement(
            scored["next_snap"][0], scored["text_type"][0], index, rules["text_type"]
        ),
    }
    for name, (companion, types) in scored.items():
        game_new, snaps_new = tables(v2, companion, games, game_stats, active_week)
        report["coverage"][name] = coverage(companion, game_new, base, types)
        report["impact"][name] = impact(snapshots, snaps_new, active_week)
        report["restored_possessions"][name] = recovered(game_epa, game_new)
        epa = companion.set_index(PLAY_KEY).loc[index]
        valued = epa[epa.epa_eligible & epa.epa.notna()].epa
        report["retyped_plays"][name] = {
            "eligible_valued": len(valued),
            "mean_epa": round(float(valued.mean()), 3),
            "ineligible": int((~epa.epa_eligible).sum()),
        }

    report["fumble_signs"] = fumble_signs(
        v2, plays, games, game_stats, base, scored["text_type"][0]
    )
    split = sum(
        report["fumble_signs"][k]["n"]
        for k in ("restored_text_mentions_fumble", "restored_no_fumble_in_text")
    )
    if split != report["restored_possessions"]["text_type"]["possessions"]:
        raise SystemExit("STOP: the restored-possession split does not add up")

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True, default=int) + "\n"
    )
    (args.out / "report.md").write_text(markdown(report))
    print(markdown(report))
    print(
        json.dumps(
            {k: report[k] for k in ("history", "next_snap_vs_text_type")}, indent=1
        )
    )


if __name__ == "__main__":
    main()
