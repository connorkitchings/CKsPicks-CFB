"""Team identity bound into the Phase F declaration; orientation-safe scoring (synthetic)."""

from __future__ import annotations

import copy

import pandas as pd
import pytest

from scripts.research import phase_f_machinery as machinery
from scripts.research import phase_f_outcomes as outcome_loader
from scripts.research import phase_f_rehearsal as rehearsal
from scripts.research import phase_f_teams_frame as tf

WEEKS = rehearsal.SYNTHETIC_WEEKS


@pytest.fixture
def world(tmp_path):
    return rehearsal.build_world(tmp_path)


def check(w, declaration):
    machinery.check_declaration(
        declaration, w["sources"], registration=w["registration"]
    )


def score(w):
    return rehearsal.evaluate_synthetic(w, w["declaration"], w["games"])


def edited(declaration, game_id, **changes):
    out = copy.deepcopy(declaration)
    for record in out["teams_frame"]:
        if record["game_id"] == game_id:
            record.update(changes)
    return out


def some_game(w):
    return w["games"].game_id.iloc[3].item()


# ------------------------------------------------------------------ declaration fields
def test_declaration_binds_frame_pins_and_aliases(world):
    d = world["declaration"]
    assert len(d["teams_frame"]) == len(world["games"])
    assert set(d["teams_frame"][0]) == set(tf.TEAM_FRAME_COLUMNS)
    assert d["teams_frame_sha256"] == tf.frame_sha256(pd.DataFrame(d["teams_frame"]))
    assert set(d["schedule_pins"]) == {str(w) for w in tf.WEEKS}
    assert all(set(p) == {"uri", "sha256"} for p in d["schedule_pins"].values())
    assert d["alias_table"] == tf.ALIASES
    assert d["outcome_source"]["schedule_sha256"]


# ------------------------------------------------------------------ orientation
def test_unchanged_orientation_control_passes_with_no_swaps(world):
    assert score(world)["outcome_alignment"]["swapped_game_ids"] == []


def test_swapped_outcome_orientation_is_reoriented_to_the_declared_home_team(tmp_path):
    plain = rehearsal.build_world(tmp_path / "plain")
    ids = sorted(plain["games"].game_id.iloc[[0, 5, 77]].tolist())
    flipped = rehearsal.build_world(tmp_path / "flipped", swapped=ids)
    base, result = score(plain), score(flipped)
    assert result["outcome_alignment"]["swapped_game_ids"] == ids
    # after reorientation margins and totals are exactly those of the unswapped world
    for key in ("hypotheses", "gates", "sensitivity", "probability"):
        assert result[key] == base[key]


def test_a_swap_without_alignment_would_have_changed_the_scores(tmp_path):
    ids = [int(rehearsal.synthetic_team_rows(WEEKS).game_id.iloc[0])]
    w = rehearsal.build_world(tmp_path, swapped=ids)
    finals = outcome_loader.load_outcomes(w["spec"], w["finals"], w["games"].game_id)
    schedule = outcome_loader.load_schedule_identity(w["schedule"])
    aligned = outcome_loader.align_outcomes(
        finals, schedule, machinery.declared_teams(w["declaration"])
    )
    raw = finals.set_index("game_id").loc[ids[0]]
    fixed = aligned.points.set_index("game_id").loc[ids[0]]
    assert (raw.home_points, raw.away_points) == (fixed.away_points, fixed.home_points)
    assert (raw.home_points - raw.away_points) == -(
        fixed.home_points - fixed.away_points
    )
    assert raw.home_points + raw.away_points == fixed.home_points + fixed.away_points


# ------------------------------------------------------------------ declared frame
@pytest.mark.parametrize(
    "changes",
    [
        {"home_team": "Somewhere Else"},
        {"away_id": 424242},
        {"neutral_site": True},
    ],
)
def test_a_changed_name_id_or_neutral_flag_refuses(world, changes):
    tampered = edited(world["declaration"], some_game(world), **changes)
    with pytest.raises(tf.TeamsFrameError, match="hash"):
        check(world, tampered)


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"home_team": "Somewhere Else"}, "alias table"),
        ({"away_id": 424242}, "one-to-one"),
    ],
)
def test_a_forged_frame_hash_is_still_caught_without_reading_a_pin(
    world, changes, message
):
    tampered = edited(world["declaration"], some_game(world), **changes)
    tampered["teams_frame_sha256"] = tf.frame_sha256(
        pd.DataFrame(tampered["teams_frame"])
    )
    with pytest.raises(tf.TeamsFrameError, match=message):
        check(world, tampered)


def test_swapped_home_and_away_in_the_declared_frame_refuse(world):
    g = some_game(world)
    row = next(r for r in world["declaration"]["teams_frame"] if r["game_id"] == g)
    swapped = {
        f"{a}_{k}": row[f"{b}_{k}"]
        for a, b in (("home", "away"), ("away", "home"))
        for k in ("id", "team")
    }
    tampered = edited(world["declaration"], g, **swapped)
    tampered["teams_frame_sha256"] = tf.frame_sha256(
        pd.DataFrame(tampered["teams_frame"])
    )
    with pytest.raises(tf.TeamsFrameError, match="alias table"):
        check(world, tampered)


def test_a_duplicated_declared_game_refuses(world):
    d = copy.deepcopy(world["declaration"])
    d["teams_frame"].append(dict(d["teams_frame"][0]))
    with pytest.raises(machinery.PhaseFError, match="repeats a game"):
        check(world, d)
    with pytest.raises(machinery.PhaseFError, match="repeats a game"):
        machinery.declared_teams(d)


# ------------------------------------------------------------------ outcome alignment
def test_an_outcome_id_pair_neither_declared_nor_swapped_refuses(tmp_path):
    def corrupt(schedule):
        schedule.loc[schedule.game_id == 900_004, "home_id"] = 99_999
        return schedule

    w = rehearsal.build_world(tmp_path, schedule_edit=corrupt)
    with pytest.raises(outcome_loader.PhaseFOutcomeError, match="identity differs"):
        score(w)


def test_a_declared_game_absent_from_the_final_close_schedule_refuses(tmp_path):
    w = rehearsal.build_world(tmp_path, schedule_edit=lambda s: s[s.game_id != 900_004])
    with pytest.raises(outcome_loader.PhaseFOutcomeError, match="absent from schedule"):
        score(w)


def test_a_duplicated_declared_schedule_row_refuses(tmp_path):
    w = rehearsal.build_world(
        tmp_path, schedule_edit=lambda s: pd.concat([s, s[s.game_id == 900_004]])
    )
    with pytest.raises(outcome_loader.PhaseFOutcomeError, match="duplicate"):
        score(w)


def test_extra_schedule_games_unrelated_to_the_population_pass(tmp_path):
    def more(schedule):
        extra = schedule.iloc[:3].assign(game_id=[11, 12, 13])
        return pd.concat([schedule, extra, extra.assign(game_id=[11, 12, 13])])

    w = rehearsal.build_world(tmp_path, schedule_edit=more)
    assert score(w)["population"]["fbs_vs_fbs_games"] == 9 * 59


# ------------------------------------------------------------------ aliases
def _alias_frame(tmp_path, pin_spelling, input_spelling):
    rows = rehearsal.synthetic_team_rows(WEEKS)
    inputs_dir, pins = rehearsal.write_identity_inputs(
        tmp_path,
        rows,
        pin_names={"T5": pin_spelling},
        input_names={"T5": input_spelling},
    )
    return tf.build_teams_frame(
        inputs_dir, reader=pins, revision_dir=tmp_path / "revisions"
    )


def test_an_alias_spelling_passes_only_through_the_table(tmp_path):
    (tmp_path / "ok").mkdir()
    (tmp_path / "bad").mkdir()
    frame = _alias_frame(tmp_path / "ok", "UTSA", tf.ALIASES["UTSA"])
    names = set(frame.home_team) | set(frame.away_team)
    assert "UT San Antonio" in names and "UTSA" not in names
    with pytest.raises(tf.TeamsFrameError, match="alias table"):
        _alias_frame(tmp_path / "bad", "Texas SA", "UT San Antonio")


# ------------------------------------------------------------------ comparator table
# The amendment 24 table is no longer part of this declaration; the helper is kept.
def releases():
    return [
        {
            "game_id": g,
            "comparator_release": "synthetic-release",
            "tier": "tier1_direct_production_rows",
        }
        for g in (1, 2, 3)
    ]


def test_a_passing_gate_gives_one_row_per_game():
    table = machinery.comparator_release_table(releases()[::-1], [1, 2, 3])
    assert [r["game_id"] for r in table] == [1, 2, 3]
    assert machinery.comparator_release_table(None, [1]) is None


@pytest.mark.parametrize(
    "mutate",
    [
        lambda r: r[0].update(tier="tier4_reconstructed_unverified"),
        lambda r: r[0].update(tier="unresolved"),
        lambda r: r[0].update(comparator_release="UNCOVERED", tier="UNCOVERED"),
        lambda r: r.pop(),
        lambda r: r.append(dict(r[0])),
    ],
    ids=["tier4", "unresolved", "uncovered", "missing_game", "duplicate_game"],
)
def test_a_gate_that_has_not_passed_refuses(mutate):
    rows = releases()
    mutate(rows)
    with pytest.raises(machinery.DeclarationError):
        machinery.comparator_release_table(rows, [1, 2, 3])
