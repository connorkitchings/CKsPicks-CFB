"""Team identity bound into the Phase F declaration; orientation-safe scoring (synthetic)."""

from __future__ import annotations

import copy
import dataclasses

import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import ledger
from scripts.research import phase_f_machinery as machinery
from scripts.research import phase_f_outcomes as outcome_loader
from scripts.research import phase_f_rehearsal as rehearsal
from scripts.research import phase_f_teams_frame as tf

WEEKS = rehearsal.SYNTHETIC_WEEKS


@pytest.fixture
def world(tmp_path):
    return rehearsal.build_world(tmp_path)


def check(w, *, declaration=None, env=None, identity=None, **overrides):
    env = env or w["env"]
    machinery.check_declaration(
        declaration or w["declaration"],
        overrides.get("spec", w["spec"]),
        w["frozen"],
        w["control_fits"],
        w["team"],
        w["games"],
        repo_root=env.repo_root,
        outcome_source=env.outcome_source,
        identity=identity or env.identity,
        forecast_manifest=(env.forecast_dir / "manifest.json").read_bytes(),
    )


def run(w, *, declaration=None, env=None):
    return machinery.score(
        env or w["env"],
        declaration or w["declaration"],
        w["spec"],
        w["team"],
        w["games"],
        text=machinery.AUTHORIZATION_TEXT,
    )


def clean(w):
    """Nothing was spent: thirteen looks and no started marker."""
    key = f"{machinery.PHASE_F_ROOT}/{machinery.run_id(w['declaration'])}/started.json"
    looks = len(ledger.read_all(w["env"].storage, rehearsal.PROTOCOL_ID))
    return looks == 13 and not machinery._exists(w["env"].storage, key)


def edited(declaration, game_id, **changes):
    out = copy.deepcopy(declaration)
    for record in out["teams_frame"]:
        if record["game_id"] == game_id:
            record.update(changes)
    return out


def some_game(w):
    return w["games"].game_id.iloc[3].item()


# ------------------------------------------------------------------ declaration fields
def test_declaration_binds_frame_pins_aliases_and_comparator_table(world):
    d = world["declaration"]
    frame = tf.TEAM_FRAME_COLUMNS
    assert len(d["teams_frame"]) == len(world["games"])
    assert set(d["teams_frame"][0]) == set(frame)
    assert d["teams_frame_sha256"] == tf.frame_sha256(pd.DataFrame(d["teams_frame"]))
    assert set(d["schedule_pins"]) == {str(w) for w in tf.WEEKS}
    assert all(set(p) == {"uri", "sha256"} for p in d["schedule_pins"].values())
    assert d["alias_table"] == tf.ALIASES
    assert {r["game_id"] for r in d["comparator_releases"]} == set(
        world["games"].game_id
    )
    assert d["outcome_source"]["schedule_sha256"]


# ------------------------------------------------------------------ orientation
def test_unchanged_orientation_control_passes_with_no_swaps(world):
    result = run(world)["result"]
    assert result["outcome_alignment"]["swapped_game_ids"] == []
    assert clean(world) is False  # the control did spend look 14


def test_swapped_outcome_orientation_is_reoriented_to_the_declared_home_team(tmp_path):
    plain = rehearsal.build_world(tmp_path / "plain")
    ids = sorted(plain["games"].game_id.iloc[[0, 5, 77]].tolist())
    flipped = rehearsal.build_world(tmp_path / "flipped", swapped=ids)
    base, result = run(plain)["result"], run(flipped)["result"]
    assert result["outcome_alignment"]["swapped_game_ids"] == ids
    # after reorientation margins and totals are exactly those of the unswapped world
    for key in ("hypotheses", "gates", "sensitivity", "probability"):
        assert result[key] == base[key]


def test_a_swap_without_alignment_would_have_changed_the_scores(tmp_path):
    ids = [int(rehearsal.synthetic_team_rows(WEEKS).game_id.iloc[0])]
    w = rehearsal.build_world(tmp_path, swapped=ids)
    finals = outcome_loader.load_outcomes(
        w["spec"], w["env"].outcome_source, w["env"].outcome_reader, w["games"].game_id
    )
    schedule = outcome_loader.load_schedule_identity(
        w["env"].outcome_source, w["env"].outcome_reader
    )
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
def test_swapped_ids_in_the_declared_frame_refuse_before_the_marker(world):
    g = some_game(world)
    row = next(r for r in world["declaration"]["teams_frame"] if r["game_id"] == g)
    tampered = edited(
        world["declaration"], g, home_id=row["away_id"], away_id=row["home_id"]
    )
    with pytest.raises(machinery.DeclarationError, match="teams_frame"):
        check(world, declaration=tampered)
    with pytest.raises(machinery.DeclarationError):
        run(world, declaration=tampered)
    assert clean(world)


@pytest.mark.parametrize(
    "changes",
    [
        {"home_team": "Somewhere Else"},
        {"away_id": 424242},
        {"neutral_site": True},
    ],
)
def test_a_changed_name_id_or_neutral_flag_refuses_with_a_hash_mismatch(world, changes):
    g = some_game(world)
    tampered = edited(world["declaration"], g, **changes)
    with pytest.raises(machinery.DeclarationError, match="teams_frame"):
        check(world, declaration=tampered)
    # a forger who also recomputes the frame hash is still caught by re-derivation
    tampered["teams_frame_sha256"] = tf.frame_sha256(
        pd.DataFrame(tampered["teams_frame"])
    )
    with pytest.raises(machinery.DeclarationError, match="teams_frame"):
        check(world, declaration=tampered)
    assert clean(world)


@pytest.mark.parametrize("key", ["teams_frame_sha256", "schedule_pins", "alias_table"])
def test_a_tampered_binding_field_refuses(world, key):
    d = copy.deepcopy(world["declaration"])
    d[key] = "0" * 64 if key.endswith("sha256") else {"x": 1}
    with pytest.raises(machinery.DeclarationError, match=key):
        check(world, declaration=d)


def test_a_duplicated_declared_game_refuses(world):
    d = copy.deepcopy(world["declaration"])
    d["teams_frame"].append(dict(d["teams_frame"][0]))
    with pytest.raises(machinery.DeclarationError):
        check(world, declaration=d)
    with pytest.raises(machinery.PhaseFError, match="repeats a game"):
        machinery.declared_teams(d)
    assert clean(world)


def test_inputs_that_changed_after_the_forecasts_refuse(world, tmp_path):
    (tmp_path / "other").mkdir()
    other = rehearsal.write_identity_inputs(
        tmp_path / "other",
        world["rows"],
        input_names={"T5": "T5 renamed"},
    )
    with pytest.raises(machinery.DeclarationError):
        check(world, identity=other)
    assert clean(world)


# ------------------------------------------------------------------ outcome alignment
def test_an_outcome_id_pair_neither_declared_nor_swapped_refuses_before_the_marker(
    tmp_path,
):
    def corrupt(schedule):
        schedule.loc[schedule.game_id == 900_004, "home_id"] = 99_999
        return schedule

    w = rehearsal.build_world(tmp_path, schedule_edit=corrupt)
    with pytest.raises(outcome_loader.PhaseFOutcomeError, match="identity differs"):
        run(w)
    assert clean(w)


def test_a_declared_game_absent_from_the_final_close_schedule_refuses(tmp_path):
    w = rehearsal.build_world(tmp_path, schedule_edit=lambda s: s[s.game_id != 900_004])
    with pytest.raises(outcome_loader.PhaseFOutcomeError, match="absent from schedule"):
        run(w)
    assert clean(w)


def test_a_duplicated_declared_schedule_row_refuses(tmp_path):
    w = rehearsal.build_world(
        tmp_path, schedule_edit=lambda s: pd.concat([s, s[s.game_id == 900_004]])
    )
    with pytest.raises(outcome_loader.PhaseFOutcomeError, match="duplicate"):
        run(w)
    assert clean(w)


def test_extra_schedule_games_unrelated_to_the_population_pass(tmp_path):
    def more(schedule):
        extra = schedule.iloc[:3].assign(game_id=[11, 12, 13])
        return pd.concat([schedule, extra, extra.assign(game_id=[11, 12, 13])])

    w = rehearsal.build_world(tmp_path, schedule_edit=more)
    assert run(w)["look_count"] == machinery.EXPECTED_LOOK


# ------------------------------------------------------------------ aliases
def _alias_identity(tmp_path, pin_spelling, input_spelling):
    rows = rehearsal.synthetic_team_rows(WEEKS)
    return rehearsal.write_identity_inputs(
        tmp_path,
        rows,
        pin_names={"T5": pin_spelling},
        input_names={"T5": input_spelling},
    )


def test_an_alias_spelling_passes_only_through_the_table(tmp_path):
    (tmp_path / "ok").mkdir()
    (tmp_path / "bad").mkdir()
    listed = _alias_identity(tmp_path / "ok", "UTSA", tf.ALIASES["UTSA"])
    frame, _ = machinery.derive_identity(listed)
    assert "UTSA" in set(frame.home_team) | set(frame.away_team)  # pin spelling kept
    unlisted = _alias_identity(tmp_path / "bad", "Texas SA", "UT San Antonio")
    with pytest.raises(machinery.DeclarationError, match="alias table"):
        machinery.derive_identity(unlisted)


# ------------------------------------------------------------------ protocol binding
def _append(path, text):
    path.write_text(path.read_text() + text)


@pytest.mark.parametrize(
    "tamper",
    [
        lambda md, ym: md.write_text(md.read_text().replace("synthetic", "altered")),
        lambda md, ym: _append(ym, "# edited\n"),
        lambda md, ym: _append(md, "\nlater prose\n"),
        lambda md, ym: ym.write_text("phase_f_comparator:\n  clause_sha256: 00\n"),
    ],
    ids=["clause", "yaml_comment", "prose_outside_clause", "yaml_clause_hash"],
)
def test_a_tampered_protocol_markdown_yaml_or_clause_refuses_before_the_marker(
    world, tamper
):
    root = world["env"].repo_root
    tamper(root / machinery.PROTOCOL_MD_PATH, root / machinery.PROTOCOL_YAML_PATH)
    with pytest.raises(machinery.DeclarationError):
        run(world)
    assert clean(world)


# ------------------------------------------------------------------ comparator table
def build(w, releases):
    d = w["declaration"]
    return machinery.build_declaration(
        w["spec"],
        w["frozen"],
        w["control_fits"],
        w["team"],
        w["games"],
        repo_root=w["env"].repo_root,
        outcome_source=w["env"].outcome_source,
        identity=w["env"].identity,
        inputs_manifest_sha256=d["inputs_manifest_sha256"],
        forecast_manifest_sha256=d["forecast_manifest_sha256"],
        comparator_releases=releases,
    )


def test_the_declaration_rebuilds_identically_from_the_same_inputs(world):
    releases = rehearsal.synthetic_comparator_releases(world["rows"])
    assert build(world, releases) == world["declaration"]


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
def test_a_gate_that_has_not_passed_refuses_to_build(world, mutate):
    releases = copy.deepcopy(rehearsal.synthetic_comparator_releases(world["rows"]))
    mutate(releases)
    with pytest.raises(machinery.DeclarationError):
        build(world, releases)


def test_a_declaration_with_a_failing_comparator_row_refuses_at_check(world):
    d = copy.deepcopy(world["declaration"])
    d["comparator_releases"][0]["tier"] = "tier4_reconstructed_unverified"
    with pytest.raises(machinery.DeclarationError):
        check(world, declaration=d)
    assert clean(world)


def test_a_missing_identity_source_refuses(world):
    env = dataclasses.replace(world["env"], identity=None)
    with pytest.raises(machinery.DeclarationError):
        run(world, env=env)
    assert clean(world)
