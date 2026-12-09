"""Behavior tests for the cfbfastR EPA pilot runner (``scripts/research/cfbfastr_epa_pilot.py``).

Everything runs on the committed fixture games (485 plays, three games) or on small synthetic
frames. The lab root is a temporary directory and no real lab data is read.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.epa import EPModel, FGModel, build_byplay_epa
from cks_picks_cfb.epa.clock import CLOCK_PIN_PATH
from cks_picks_cfb.epa.fields import score_v2_plays
from cks_picks_cfb.epa.model import REPO_ROOT
from cks_picks_cfb.epa.sequence import sequence_epa
from cks_picks_cfb.epa.state import build_states
from cks_picks_cfb.features.byplay.enrichment import allplays_to_byplay
from scripts.research import cfbfastr_epa_pilot as pilot

FIXTURES = REPO_ROOT / "tests/fixtures/epa"
POSTSEASON_GAME = 401331241
COLLISION_GAME = 401310699
OTHER_GAME = 401309648
REGULAR_CAPTURE = "0" * 32
KEYS = ["season", "game_id", "source_play_id"]
_TEXT = ("game_id", "source_play_id", "play_id", "drive_id", "play_type", "play_text")
PROOF = {
    "rows_only_v2": 1,
    "outside_collision": {"rows_only_v2": 0, "rows_only_v1": 0},
}


def _read(name: str) -> pd.DataFrame:
    return pd.read_csv(
        FIXTURES / name,
        dtype={c: str for c in (*_TEXT, "wallclock")},
        keep_default_na=False,
        na_values=[""],
    )


@dataclass
class Bundle:
    v1: pd.DataFrame
    v2: pd.DataFrame
    plays: pd.DataFrame
    clock: pd.DataFrame
    ep: EPModel
    fg: FGModel
    collision: dict


@pytest.fixture(scope="module")
def bundle() -> Bundle:
    raw = _read("epa_sequences_input.csv").astype({"game_id": "int64"})
    v2 = allplays_to_byplay(raw, nullable_ppa=True, play_identity="byplay_v2")
    v1 = allplays_to_byplay(
        raw,
        nullable_ppa=True,
        v1_collision_exceptions=frozenset({COLLISION_GAME}),
    )
    # Week 5 holds the plain game and the postseason game (to prove week alone is not enough).
    for frame in (v1, v2):
        frame["week"] = np.where(
            frame["game_id"].isin([OTHER_GAME, POSTSEASON_GAME]), 5, 13
        )
    capture = json.loads(CLOCK_PIN_PATH.read_text())["seasons"]["2021"]["capture"]
    plays = raw.drop(columns="source_play_id").assign(
        __capture_id=np.where(
            raw["game_id"] == POSTSEASON_GAME, capture["capture_id"], REGULAR_CAPTURE
        )
    )
    recovered = _read("epa_clock_recovered_input.csv")
    recovered = recovered.loc[
        recovered["game_id"].astype("int64") == POSTSEASON_GAME,
        ["season", "game_id", "play_id", "clock_minutes", "clock_seconds"],
    ].astype({"game_id": "int64", "clock_minutes": "Int64", "clock_seconds": "Int64"})
    completion = json.loads(
        (
            REPO_ROOT
            / "docs/plans/2026-12-08/cfbfastr-epa-evidence/preview-completion.json"
        ).read_text()
    )
    return Bundle(
        v1=v1,
        v2=v2,
        plays=plays,
        clock=recovered.reset_index(drop=True),
        ep=EPModel.load(),
        fg=FGModel.load(),
        collision=completion["rebuild_2021"]["collision"],
    )


def _week5_reference() -> pd.DataFrame:
    expected = pd.read_csv(
        FIXTURES / "epa_sequences_expected.csv",
        dtype={"game_id": str, "source_play_id": str},
    )
    return expected[expected["game_id"] == str(OTHER_GAME)].reset_index(drop=True)


def make_inputs(
    stage: str, bundle: Bundle, tag: str = "a", **overrides
) -> pilot.Inputs:
    """Inputs for ``stage`` with the real fixture R reference (fixtures) or a one-game one."""
    r_pins, reference = {}, None
    for name in pilot.STAGES[: pilot.STAGES.index(stage) + 1]:
        if name == "fixtures":
            reference, r_pins[name] = pilot.fixture_reference()
        elif name == "week5":
            reference = _week5_reference()
            r_pins[name] = {"expected": {"path": "w5.csv", "sha256": "5" * 64}}
        else:
            reference, r_pins[name] = None, {"status": "not_applicable"}
    capture = json.loads(CLOCK_PIN_PATH.read_text())["seasons"]["2021"]["capture"]
    pins = {
        "byplay_v2": {"path": "v2.parquet", "sha256": tag * 64, "rows": len(bundle.v2)},
        "silver_plays": {"path": "plays.parquet", "sha256": "b" * 64},
        "byplay_v1": {"path": "v1.parquet", "sha256": "c" * 64},
    }
    inputs = pilot.Inputs(
        v2=bundle.v2,
        plays=bundle.plays,
        v1=bundle.v1,
        clock=bundle.clock,
        ep=bundle.ep,
        fg=bundle.fg,
        collision=bundle.collision,
        proof=PROOF,
        postseason_capture_id=capture["capture_id"],
        pins=pins,
        r_pins=r_pins,
        r_reference=reference,
        conferences=bundle.plays.rename(columns={"play_id": "source_play_id"})[
            [*KEYS, "offense_conference"]
        ],
    )
    for name, value in overrides.items():
        setattr(inputs, name, value)
    return inputs


@pytest.fixture
def lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    """Local lab root in ``tmp_path`` and a fake git: clean tree, settable code SHA."""
    state = {"sha": "a" * 40, "dirty": False, "root": tmp_path}

    def fake_git(*args):
        if args[0] == "status":
            return b" M scripts/x.py\n" if state["dirty"] else b""
        if args[0] == "rev-parse":
            return state["sha"].encode()
        raise AssertionError(args)

    for name in list(os.environ):
        if name.startswith("CFB_R2_LAB_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("CFB_LAB_LOCAL_ROOT", str(tmp_path))
    monkeypatch.setattr(pilot.benchmarks, "_git", fake_git)
    return state


def run(stage: str, bundle: Bundle, **kwargs) -> dict:
    tag = kwargs.pop("tag", "a")
    overrides = kwargs.pop("overrides", {})
    return pilot.run_stage(
        stage, loader=lambda s: make_inputs(s, bundle, tag, **overrides), **kwargs
    )


def _no_files(lab: dict) -> bool:
    """Opening local storage may create empty directories; nothing may be written."""
    return not any(p.is_file() for p in lab["root"].rglob("*"))


def _stage_dir(lab: dict, result: dict) -> Path:
    return lab["root"] / "output" / Path(result["stage_key"]).parent


# --- guards and refusals --------------------------------------------------------------


def test_r2_lab_variable_refuses_before_any_read_or_write(
    lab: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CFB_R2_LAB_BUCKET", "bucket")

    def forbidden(stage):
        raise AssertionError("inputs were read")

    with pytest.raises(RuntimeError, match="Local lab storage required"):
        pilot.run_stage("fixtures", loader=forbidden)
    assert _no_files(lab)


def test_season_other_than_2021_is_refused(lab: dict, bundle: Bundle) -> None:
    with pytest.raises(pilot.PilotError, match="2021 only"):
        run("fixtures", bundle, season=2022)
    assert _no_files(lab)


def test_dirty_tree_is_refused(lab: dict, bundle: Bundle) -> None:
    lab["dirty"] = True
    with pytest.raises(RuntimeError, match="not clean"):
        run("fixtures", bundle)
    assert _no_files(lab)


def test_missing_predecessor_is_refused(lab: dict, bundle: Bundle) -> None:
    with pytest.raises(pilot.PilotError, match="Predecessor stage fixtures"):
        run("week5", bundle)


def test_failed_predecessor_blocks_the_next_stage(lab: dict, bundle: Bundle) -> None:
    broken = pilot.fixture_reference()[0]
    broken.loc[0, "ep_before"] += 1.0
    first = pilot.run_stage(
        "fixtures",
        loader=lambda s: make_inputs(s, bundle, r_reference=broken),
    )
    assert first["passed"] is False and first["checks"]["r_parity"] is False
    with pytest.raises(pilot.PilotError, match="did not pass"):
        run("week5", bundle)


def test_passed_predecessor_from_other_code_is_stale(lab: dict, bundle: Bundle) -> None:
    assert run("fixtures", bundle)["passed"] is True
    lab["sha"] = "b" * 40
    with pytest.raises(pilot.PilotError, match="not found"):
        run("week5", bundle)


def test_passed_predecessor_from_other_input_pin_is_stale(
    lab: dict, bundle: Bundle
) -> None:
    assert run("fixtures", bundle, tag="a")["passed"] is True
    with pytest.raises(pilot.PilotError, match="not found"):
        run("week5", bundle, tag="d")


def test_predecessor_with_tampered_child_bytes_is_refused(
    lab: dict, bundle: Bundle
) -> None:
    first = run("fixtures", bundle)
    (_stage_dir(lab, first) / pilot.REPORT_MD).write_bytes(b"tampered")
    with pytest.raises(ValueError, match="checksum mismatch"):
        run("week5", bundle)


def test_stages_chain_and_each_identity_binds_its_predecessor(
    lab: dict, bundle: Bundle
) -> None:
    fixtures = run("fixtures", bundle)
    week5 = run("week5", bundle)
    season = run("regular-season", bundle)
    assert [r["passed"] for r in (fixtures, week5, season)] == [True] * 3
    assert week5["games"] == 1 and season["games"] == 2
    receipt = json.loads((lab["root"] / "output" / week5["stage_key"]).read_bytes())
    assert (
        receipt["metadata"]["predecessor"]["stage_sha256"] == fixtures["stage_sha256"]
    )
    # A different predecessor receipt means a different identity (here: other code).
    lab["sha"] = "c" * 40
    assert run("fixtures", bundle)["identity"] != fixtures["identity"]


# --- create-once ---------------------------------------------------------------------


def test_rerun_with_identical_inputs_returns_same_stage_and_bytes(
    lab: dict, bundle: Bundle
) -> None:
    first = run("fixtures", bundle)
    directory = _stage_dir(lab, first)
    before = {p.name: p.read_bytes() for p in directory.iterdir()}
    second = run("fixtures", bundle)
    assert second == first
    assert {p.name: p.read_bytes() for p in directory.iterdir()} == before
    assert set(before) == {
        pilot.COMPANION_FILE,
        pilot.REPORT_JSON,
        pilot.REPORT_MD,
        pilot.STAGE_FILE,
    }


def test_rerun_over_a_tampered_child_raises(lab: dict, bundle: Bundle) -> None:
    first = run("fixtures", bundle)
    (_stage_dir(lab, first) / pilot.REPORT_JSON).write_bytes(b"{}")
    with pytest.raises(ValueError, match="immutable object conflict"):
        run("fixtures", bundle)


def test_stage_receipt_records_pins_code_games_and_result(
    lab: dict, bundle: Bundle
) -> None:
    result = run("fixtures", bundle)
    meta = json.loads((lab["root"] / "output" / result["stage_key"]).read_bytes())[
        "metadata"
    ]
    assert meta["passed"] is True and meta["rows"] == 485
    assert meta["games"] == sorted(pilot.FIXTURE_GAMES)
    assert meta["repository"]["code_sha"] == lab["sha"]
    assert meta["repository"]["tree_clean"] is True
    assert meta["pins"]["r_reference"]["files"]
    report = json.loads((_stage_dir(lab, result) / pilot.REPORT_JSON).read_text())
    assert report["passed"] is True
    assert report["small_sample_label"] == pilot.SMALL_SAMPLE


# --- stage game selection ------------------------------------------------------------


def test_week5_and_regular_season_exclude_postseason_capture_games(
    bundle: Bundle,
) -> None:
    postseason = {POSTSEASON_GAME}
    # The postseason game is labelled week 5 here: the capture, not the week, excludes it.
    assert pilot.stage_games("week5", bundle.v2, postseason) == [OTHER_GAME]
    assert pilot.stage_games("regular-season", bundle.v2, postseason) == sorted(
        [OTHER_GAME, COLLISION_GAME]
    )
    assert COLLISION_GAME in pilot.stage_games("regular-season", bundle.v2, postseason)
    assert pilot.stage_games("fixtures", bundle.v2, postseason) == sorted(
        pilot.FIXTURE_GAMES
    )


def test_postseason_games_come_from_the_capture_and_must_match_clocks(
    bundle: Bundle,
) -> None:
    capture = json.loads(CLOCK_PIN_PATH.read_text())["seasons"]["2021"]["capture"]
    games = pilot.postseason_games(bundle.plays, capture["capture_id"], bundle.clock)
    assert games == {POSTSEASON_GAME}
    with pytest.raises(pilot.PilotError, match="differ"):
        pilot.postseason_games(
            bundle.plays, capture["capture_id"], bundle.clock.assign(game_id=1)
        )


# --- identity gate --------------------------------------------------------------------


def _identity(bundle: Bundle, v1=None, v2=None, games=None, proof=None) -> dict:
    return pilot.identity_check(
        bundle.v1 if v1 is None else v1,
        bundle.v2 if v2 is None else v2,
        games or sorted(pilot.FIXTURE_GAMES),
        bundle.collision,
        proof,
    )


def test_identity_passes_with_the_one_collision_row_and_keeps_217(
    bundle: Bundle,
) -> None:
    result = _identity(bundle, proof=PROOF)
    assert result["passed"] is True
    assert result["v2_only_rows"] == 1
    assert result["collision"]["resolution"]["retained_by_v1"] == "-217"
    assert result["collision"]["resolution"]["dropped_by_v1"] == ["-218"]


def _with_extra_v2_row(bundle: Bundle, game: int) -> pd.DataFrame:
    row = bundle.v2[bundle.v2["game_id"] == game].iloc[[0]].copy()
    row["source_play_id"] = "-999999"
    row["play_number"] = 999
    return pd.concat([bundle.v2, row], ignore_index=True)


def test_identity_fails_on_a_v2_only_row_outside_the_collision(bundle: Bundle) -> None:
    result = _identity(bundle, v2=_with_extra_v2_row(bundle, OTHER_GAME))
    assert result["passed"] is False
    assert result["outside_collision"]["v2_only_rows"] == 1


def test_identity_fails_on_a_changed_cell_in_a_non_collided_collision_game_sequence(
    bundle: Bundle,
) -> None:
    v2 = bundle.v2.copy()
    other = (v2["game_id"] == COLLISION_GAME) & (v2["play_number"] != 6)
    v2.loc[v2.index[other][0], "play_text"] = "altered"
    result = _identity(bundle, v2=v2)
    assert result["passed"] is False
    assert result["outside_collision"]["differing_cells"] == {"play_text": 1}


def test_identity_fails_when_week5_receives_any_v2_only_row(bundle: Bundle) -> None:
    clean = _identity(bundle, games=[OTHER_GAME])
    assert clean["passed"] is True and clean["v2_only_rows"] == 0
    dirty = _identity(
        bundle, v2=_with_extra_v2_row(bundle, OTHER_GAME), games=[OTHER_GAME]
    )
    assert dirty["passed"] is False


def test_identity_fails_when_v1_keeps_the_other_collision_id(bundle: Bundle) -> None:
    v1 = bundle.v1.copy()
    row = (
        (v1["game_id"] == COLLISION_GAME)
        & (v1["drive_number"] == 5)
        & (v1["play_number"] == 6)
    )
    v1.loc[row, ["play_text", "yards_gained", "play_type", "ppa"]] = [
        "Juwaun Price rush to NMSt16 for 2 yards",
        2,
        "Rush",
        -0.0293175056817016,
    ]
    result = _identity(bundle, v1=v1)
    assert result["passed"] is False
    assert result["collision"]["resolution"]["retained_by_v1"] != "-217"


def test_identity_cross_checks_the_october_invariance_figures(bundle: Bundle) -> None:
    wrong = {**PROOF, "rows_only_v2": 2}
    assert _identity(bundle, proof=wrong)["passed"] is False


def test_companion_keys_must_equal_the_v2_subset(bundle: Bundle) -> None:
    v2 = bundle.v2
    companion = v2[KEYS].assign(ppa=v2["ppa"])
    assert pilot.companion_keys_check(companion, v2)["passed"] is True
    assert pilot.companion_keys_check(companion.iloc[1:], v2)["passed"] is False


# --- PPA exactness -------------------------------------------------------------------


@pytest.fixture(scope="module")
def scored(bundle: Bundle) -> tuple[pd.DataFrame, pd.DataFrame]:
    scored = score_v2_plays(
        bundle.v2,
        bundle.plays,
        season=2021,
        ep=bundle.ep,
        fg=bundle.fg,
        recovered_clock=bundle.clock,
    )
    return scored, pilot.companion_from_scored(bundle.v2, scored, bundle.ep)


def test_ppa_matches_v2_and_v1_on_every_mapped_row(
    bundle: Bundle, scored: tuple[pd.DataFrame, pd.DataFrame]
) -> None:
    result = pilot.ppa_check(
        scored[1], bundle.v2, bundle.v1, sorted(pilot.FIXTURE_GAMES), bundle.collision
    )
    assert result["passed"] is True
    assert result["rows_compared_with_v1"] == 484
    assert result["collision_rows_not_mapped"] == ["401310699:-218"]


def test_deliberate_ppa_mismatch_fails_the_hard_check(
    bundle: Bundle, scored: tuple[pd.DataFrame, pd.DataFrame]
) -> None:
    companion = scored[1].copy()
    row = companion["ppa"].notna().idxmax()
    companion.loc[row, "ppa"] += 0.5
    result = pilot.ppa_check(
        companion, bundle.v2, bundle.v1, sorted(pilot.FIXTURE_GAMES), bundle.collision
    )
    assert result["passed"] is False
    assert result["mismatches_vs_v2"] == 1 and result["mismatches_vs_v1"] == 1


def test_ppa_null_mask_difference_fails(
    bundle: Bundle, scored: tuple[pd.DataFrame, pd.DataFrame]
) -> None:
    companion = scored[1].copy()
    row = companion["ppa"].notna().idxmax()
    companion.loc[row, "ppa"] = np.nan
    result = pilot.ppa_check(
        companion, bundle.v2, bundle.v1, sorted(pilot.FIXTURE_GAMES), bundle.collision
    )
    assert result["passed"] is False


# --- R parity gate -------------------------------------------------------------------


def test_r_parity_passes_on_the_fixture_reference(
    scored: tuple[pd.DataFrame, pd.DataFrame],
) -> None:
    reference, _ = pilot.fixture_reference()
    result = pilot.r_parity_check(reference, scored[1])
    assert result["passed"] is True
    assert result["companion_rows"] == result["reference_rows"] == 485


def test_r_parity_fails_when_a_reference_row_is_missing_even_if_companion_epa_is_null(
    scored: tuple[pd.DataFrame, pd.DataFrame],
) -> None:
    companion = scored[1]
    reference, _ = pilot.fixture_reference()
    null_key = companion.loc[
        companion["epa"].isna(), ["game_id", "source_play_id"]
    ].iloc[0]
    keep = ~(
        (reference["game_id"].astype("int64") == int(null_key["game_id"]))
        & (reference["source_play_id"] == null_key["source_play_id"])
    )
    result = pilot.r_parity_check(reference[keep], companion)
    assert result["passed"] is False
    assert result["companion_only_keys"]["count"] == 1


def test_r_parity_fails_on_an_extra_reference_row(
    scored: tuple[pd.DataFrame, pd.DataFrame],
) -> None:
    reference, _ = pilot.fixture_reference()
    extra = reference.iloc[[0]].assign(source_play_id="-1")
    result = pilot.r_parity_check(pd.concat([reference, extra]), scored[1])
    assert result["passed"] is False
    assert result["reference_only_keys"]["count"] == 1


def test_r_parity_fails_when_null_masks_differ(
    scored: tuple[pd.DataFrame, pd.DataFrame],
) -> None:
    reference, _ = pilot.fixture_reference()
    reference = reference.copy()
    reference.loc[reference["EPA"].notna().idxmax(), "EPA"] = np.nan
    result = pilot.r_parity_check(reference, scored[1])
    assert result["passed"] is False
    assert result["columns"]["epa"]["null_mask_differences"] == 1


def test_r_parity_fails_when_a_value_differs_by_more_than_1e_5(
    scored: tuple[pd.DataFrame, pd.DataFrame],
) -> None:
    reference, _ = pilot.fixture_reference()
    for delta, expected in ((5e-6, True), (2e-5, False)):
        moved = reference.copy()
        row = moved["ep_after"].notna().idxmax()
        moved.loc[row, "ep_after"] += delta
        assert pilot.r_parity_check(moved, scored[1])["passed"] is expected


# --- score_v2_plays and build_byplay_epa ----------------------------------------------


def test_score_v2_plays_returns_flags_state_and_trace_columns(
    scored: tuple[pd.DataFrame, pd.DataFrame],
) -> None:
    engine = scored[0]
    expected = {
        *KEYS,
        "scoring_play",
        "turnover",
        "turnover_vec",
        "downs_turnover",
        "change_of_pos_team",
        "end_of_half",
        "TimeSecsRem",
        "down",
        "distance",
        "yards_to_goal",
        "pos_score_diff_start",
        "new_TimeSecsRem",
        "new_down",
        "new_distance",
        "new_yardline",
        "new_pos_score_diff_start",
        "ep_after_rule",
        "ep_after_next_key",
    }
    assert expected <= set(engine.columns)
    assert len(engine) == 485


def test_build_byplay_epa_output_is_unchanged_by_the_refactor(
    bundle: Bundle, scored: tuple[pd.DataFrame, pd.DataFrame]
) -> None:
    """The pre-refactor computation (join, clock, states, sequence_epa) gives the same rows."""
    from cks_picks_cfb.epa import fields

    built = build_byplay_epa(
        bundle.v2,
        bundle.plays,
        season=2021,
        ep=bundle.ep,
        fg=bundle.fg,
        recovered_clock=bundle.clock,
    )
    joined = fields._with_recovered_clock(
        fields._join_plays(bundle.v2, bundle.plays), 2021, bundle.clock
    )
    old = sequence_epa(build_states(joined, 2021), bundle.ep, bundle.fg, 2021)
    old = old.assign(game_id=old["game_id"].astype("int64"), season=2021)
    expected = bundle.v2[KEYS].merge(old, on=KEYS, how="left", validate="one_to_one")
    for column in ("ep_before", "ep_after", "epa"):
        a, b = built[column].to_numpy(), expected[column].to_numpy(dtype="float64")
        assert ((a == b) | (np.isnan(a) & np.isnan(b))).all()
    reasons = expected["epa_missing_reason"].astype(object)
    assert (
        built["epa_missing_reason"].tolist()
        == reasons.where(reasons.notna(), None).tolist()
    )
    pd.testing.assert_frame_equal(built, scored[1])
    assert list(built.columns) == [
        *KEYS,
        "ppa",
        "ep_before",
        "ep_after",
        "epa",
        "epa_eligible",
        "epa_missing_reason",
        "epa_model_version",
    ]


# --- report logic on the fixture companion --------------------------------------------


@pytest.fixture(scope="module")
def fixture_frame(
    bundle: Bundle, scored: tuple[pd.DataFrame, pd.DataFrame]
) -> pd.DataFrame:
    return pilot.analysis_frame(
        bundle.v2,
        scored[1],
        scored[0],
        bundle.plays.rename(columns={"play_id": "source_play_id"})[
            [*KEYS, "offense_conference"]
        ],
    )


def test_four_way_coverage_counts_sum_to_the_row_count(
    fixture_frame: pd.DataFrame,
) -> None:
    counts = pilot.coverage_counts(fixture_frame)
    assert (
        sum(counts["all"]["counts"].values())
        == len(fixture_frame)
        == counts["all"]["n"]
    )
    eligible = int(fixture_frame["epa_eligible"].sum())
    assert sum(counts["eligible"]["counts"].values()) == eligible
    for scope in counts.values():
        for table in (scope["by_epa_missing_reason"], scope["by_ppa_missing_reason"]):
            assert sum(sum(v.values()) for v in table.values()) == scope["n"]


def test_disagreement_uses_only_eligible_rows_with_both_values(
    fixture_frame: pd.DataFrame,
) -> None:
    both = (
        fixture_frame["epa_eligible"]
        & fixture_frame["epa"].notna()
        & fixture_frame["ppa"].notna()
    )
    result = pilot.disagreement(fixture_frame)
    assert result["overall"]["n"] == int(both.sum())
    gap = (fixture_frame["epa"] - fixture_frame["ppa"])[both]
    assert result["overall"]["mean"] == pytest.approx(gap.mean())
    assert sum(v["n"] for v in result["by_down"].values()) == int(both.sum())


def test_top_disagreements_are_sorted_and_traced(fixture_frame: pd.DataFrame) -> None:
    source = {"path": "v2.parquet", "sha256": "a" * 64}
    top = pilot.top_disagreements(fixture_frame, source)
    gaps = [abs(r["epa_minus_ppa"]) for r in top]
    assert len(top) == 25 and gaps == sorted(gaps, reverse=True)
    for entry in top:
        assert set(entry["state_before"]) == {
            "TimeSecsRem",
            "down",
            "distance",
            "yards_to_goal",
            "pos_score_diff_start",
        }
        assert entry["ppa_source"] == source
        assert ("ep_after_next_key" in entry) == (
            entry["ep_after_rule"] in pilot.NEXT_PLAY_RULES
        )


def test_reconciliation_lists_every_mismatch_with_key_type_and_text(
    fixture_frame: pd.DataFrame,
) -> None:
    result = pilot.reconciliation(fixture_frame)
    for name in ("scoring", "turnover", "possession_change"):
        block = result[name]
        assert block["mismatches"] == len(block["list"])
        assert sum(block["by_category"].values()) == block["mismatches"]
        for record in block["list"]:
            assert {
                "game_id",
                "source_play_id",
                "play_type",
                "play_text",
                "category",
            } <= set(record)


def test_report_json_is_canonical_and_reproducible(
    bundle: Bundle, fixture_frame: pd.DataFrame
) -> None:
    kwargs = {
        "hard_checks": {"identity": {"passed": True}},
        "games": sorted(pilot.FIXTURE_GAMES),
        "ppa_source": {"path": "v2.parquet", "sha256": "a" * 64},
        "pins": {},
    }
    first = pilot.build_report("fixtures", fixture_frame, **kwargs)
    second = pilot.build_report("fixtures", fixture_frame, **kwargs)
    assert pilot.canonical_json(first) == pilot.canonical_json(second)
    assert pilot.render_markdown(first) == pilot.render_markdown(second)


def test_regular_season_markdown_leads_with_the_decision_summary(
    fixture_frame: pd.DataFrame,
) -> None:
    kwargs = {
        "hard_checks": {"identity": {"passed": True}},
        "games": [1],
        "ppa_source": {"path": "p", "sha256": "s"},
        "pins": {},
    }
    season = pilot.render_markdown(
        pilot.build_report("regular-season", fixture_frame, **kwargs)
    ).splitlines()
    small = pilot.render_markdown(pilot.build_report("week5", fixture_frame, **kwargs))
    assert season[2] == "## Decision summary"
    assert "small sample: descriptive only" in small


# --- completeness and exclusion policies on a hand-made frame -------------------------

_COLUMNS = {
    "season": 2021,
    "game_id": 1,
    "week": 1,
    "drive_id": "d1",
    "drive_number": 1,
    "play_number": 1,
    "offense": "A",
    "defense": "Z",
    "quarter": 1,
    "down": 1,
    "field_position_bin": "Own",
    "close_game": 0,
    "garbage": 0,
    "scoring": False,
    "turnover": 0,
    "interception_turnover": 0,
    "fumble_turnover": 0,
    "play_type": "Rush",
    "play_text": "rush",
    "ppa": 0.1,
    "ppa_missing_reason": "",
    "ep_before": 1.0,
    "ep_after": 1.2,
    "epa": 0.2,
    "epa_eligible": True,
    "epa_missing_reason": None,
    "offense_conference": "X",
    "e_scoring_play": 0,
    "e_turnover": 0,
    "e_turnover_vec": 0,
    "e_downs_turnover": 0,
    "e_change_of_pos_team": 0,
    "e_end_of_half": 0,
    "n_period": 1,
    "n_TimeSecsRem": 1500.0,
    "n_down": 1,
    "n_distance": 10.0,
    "n_yards_to_goal": 60.0,
    "n_pos_score_diff_start": 0.0,
    "n_new_TimeSecsRem": 1470.0,
    "n_new_down": 2,
    "n_new_distance": 6.0,
    "n_new_yardline": 56.0,
    "n_new_pos_score_diff_start": 0.0,
    "ep_after_rule": "model_after_state",
    "ep_after_next_key": None,
}


def synthetic(*plays: dict) -> pd.DataFrame:
    rows = [
        {**_COLUMNS, **play, "source_play_id": str(i), "play_number": i}
        for i, play in enumerate(plays, start=1)
    ]
    frame = pd.DataFrame(rows)
    frame.loc[frame["epa"].isna(), "epa_missing_reason"] = "missing_input:clock"
    return frame


def _valued(offense, drive, game, epa, **extra) -> dict:
    return {"offense": offense, "drive_id": drive, "game_id": game, "epa": epa, **extra}


@pytest.fixture
def policy_frame() -> pd.DataFrame:
    """A: one incomplete and one complete possession (plus a null-EPA punt); B: complete;
    C: its only game incomplete; D: a kickoff only (no eligible play)."""
    nan = np.nan
    return synthetic(
        _valued("A", "d1", 1, 0.1),
        _valued("A", "d1", 1, nan),
        _valued("A", "d2", 1, 0.3),
        _valued("A", "d2", 1, nan, play_type="Punt", epa_eligible=False),
        _valued("B", "d3", 1, 0.5),
        _valued("B", "d3", 1, 0.3),
        _valued("C", "d4", 2, 0.2),
        _valued("C", "d4", 2, nan),
        _valued("D", "d5", 2, nan, play_type="Kickoff", epa_eligible=False),
    )


def test_completeness_flags_a_possession_with_one_null_eligible_epa(
    policy_frame: pd.DataFrame,
) -> None:
    done = pilot.completeness(policy_frame)
    # A-d1 (null eligible EPA) and C-d4 are incomplete; the null punt does not count.
    assert done["possessions"]["groups_with_eligible_play"] == 4
    assert done["possessions"]["complete"] == 2
    assert done["possessions"]["pct_complete"] == pytest.approx(50.0)


def test_completeness_excludes_groups_with_no_eligible_play_from_percentages(
    policy_frame: pd.DataFrame,
) -> None:
    done = pilot.completeness(policy_frame)
    assert done["possessions"]["groups_without_eligible_play"] == 1
    assert done["team_games"]["groups_with_eligible_play"] == 3
    assert done["team_games"]["complete"] == 1
    assert done["team_games"]["pct_complete"] == pytest.approx(100 / 3)
    assert done["team_games"]["groups_without_eligible_play"] == 1


def test_exclusion_policy_counts_are_consistent_and_name_lost_teams(
    policy_frame: pd.DataFrame,
) -> None:
    result = pilot.exclusion_policies(policy_frame)
    a = result["policies"]["exclude_incomplete_possessions"]
    b = result["policies"]["exclude_incomplete_team_games"]
    c = result["policies"]["all_available"]
    assert (a["eligible_plays_retained"], b["eligible_plays_retained"]) == (3, 2)
    assert c["eligible_plays_retained"] == 7 and c["epa_valued_plays_used"] == 5
    assert b["eligible_plays_retained"] <= a["eligible_plays_retained"]
    assert a["epa_valued_plays_used"] == a["eligible_plays_retained"]
    assert a["teams_lost_entirely"] == ["C"]
    assert b["teams_lost_entirely"] == ["A", "C"]
    assert c["teams_lost_entirely"] == []
    assert {t["team"] for t in b["teams_losing_over_10pct"]} == {"A", "C"}
    assert (a["possessions_retained"], b["possessions_retained"]) == (2, 1)
    assert (a["team_games_retained"], b["team_games_retained"]) == (2, 1)


def test_policy_rankings_compare_surviving_teams_and_report_lost_count(
    policy_frame: pd.DataFrame,
) -> None:
    result = pilot.exclusion_policies(policy_frame)
    ranks = result["team_rankings"]["all_available"]
    assert ranks["B"]["rank"] == 1 and ranks["A"]["epa_per_play"] == pytest.approx(0.2)
    to_a = result["comparisons"]["exclude_incomplete_possessions"]
    assert to_a["teams_compared"] == 2 and to_a["teams_lost_entirely"] == 1
    assert to_a["spearman_rho_vs_all_available"] == pytest.approx(1.0)
    to_b = result["comparisons"]["exclude_incomplete_team_games"]
    assert to_b["teams_compared"] == 1
    assert np.isnan(to_b["spearman_rho_vs_all_available"])
    assert result["per_team_play_counts"]["A"]["eligible_plays"] == 3


def test_missing_concentration_counts_eligible_missing_only(
    policy_frame: pd.DataFrame,
) -> None:
    result = pilot.missing_concentration(policy_frame)
    assert result["eligible"] == 7 and result["missing_eligible_epa"] == 2
    assert result["by_team"]["A"]["missing"] == 1
    assert "D" not in result["by_team"]
    assert result["by_conference"]["X"]["share_of_missing"] == pytest.approx(1.0)


def test_labels_accept_nullable_integer_columns():
    frame = pd.DataFrame(
        {
            "down": pd.array([1, None, 4], dtype="Int64"),
            "n_distance": pd.array([2, 8, None], dtype="Int64"),
            "n_period": pd.array([1, 2, 4], dtype="Int64"),
            "n_TimeSecsRem": pd.array([1700, 800, 90], dtype="Int64"),
            "field_position_bin": ["a", None, "b"],
            "quarter": [1, 2, 4],
            "interception_turnover": [0, 0, 0],
            "fumble_turnover": [0, 0, 0],
            "e_downs_turnover": [0, 0, 1],
        }
    )
    out = pilot.labels(frame)
    assert out["distance"].tolist() == ["1-3", "7-10", "unknown"]
    assert out["turnover"].tolist() == ["none", "none", "turnover_on_downs"]
