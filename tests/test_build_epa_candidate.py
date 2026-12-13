"""Behavior tests for ``scripts/pipeline/build_epa_candidate.py`` (fixtures and temp dirs only)."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.data.lake import (
    BuildRequest,
    DatasetRef,
    build_dataset_version,
    read_dataset,
)
from cks_picks_cfb.data.storage.local import LocalStorage
from cks_picks_cfb.epa.candidate import CandidateError, derived_name
from cks_picks_cfb.epa.model import REPO_ROOT as PROJECT_ROOT
from cks_picks_cfb.features.byplay.enrichment import allplays_to_byplay
from scripts.pipeline import build_epa_candidate as candidate

FIXTURES = PROJECT_ROOT / "tests/fixtures/epa"
IN_SCOPE = 401309648
COLLISION = 401310699
OUT_OF_SCOPE = 401331241  # all clocks null; played in the postseason
AS_OF = datetime(2026, 12, 6, tzinfo=timezone.utc)
BASE_NAME = "revision_manifest_w16_v1.json"
VERSIONED = re.compile(r"revision_manifest_w16_v(\d+)\.json")
_TEXT = ("game_id", "source_play_id", "play_id", "drive_id", "play_type", "play_text")


def _raw() -> pd.DataFrame:
    frame = pd.read_csv(
        FIXTURES / "epa_sequences_input.csv",
        dtype={c: str for c in (*_TEXT, "wallclock")},
        keep_default_na=False,
        na_values=[""],
    ).astype({"game_id": "int64"})
    return frame.assign(season=2026)


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _put(storage, dataset, schema, frame, parents=()):
    ref, _ = build_dataset_version(
        storage,
        build=BuildRequest(
            dataset=dataset,
            parent_refs=tuple(parents),
            code_sha="c" * 40,
            config_sha="f" * 64,
            as_of=AS_OF,
            schema_version=schema,
        ),
        records=frame.to_dict("records"),
    )
    return ref


class Env:
    """A fake Preview lake, a separate write target and a repo with the base manifest."""

    def __init__(
        self, tmp: Path, *, scope=(IN_SCOPE,), mutate_v1=None, mutate_plays=None
    ):
        self.lake = LocalStorage(str(self._dir(tmp, "lake")))
        self.sink = LocalStorage(str(self._dir(tmp, "sink")))
        self.repo = self._dir(tmp, "repo")
        conf = self._dir(tmp, "repo/conf/season/2026")
        raw = _raw()
        plays = raw.drop(columns="source_play_id").assign(
            __capture_id=np.where(raw["game_id"] == OUT_OF_SCOPE, "post", "regular")
        )
        if mutate_plays:
            plays = mutate_plays(plays)
        weeks = {g: (13 if g in scope else 17) for g in raw["game_id"].unique()}
        games = pd.DataFrame(
            {
                "season": 2026,
                "game_id": list(weeks),
                "week": list(weeks.values()),
                "provider_week": list(weeks.values()),
                "kickoff_utc": pd.Timestamp("2026-11-28", tz="UTC"),
                "home_team": "H",
                "away_team": "A",
            }
        )
        teams = pd.DataFrame({"team_id": [1, 2], "team": ["H", "A"]})
        plays_ref = _put(self.lake, "plays", "plays_v1", plays)
        games_ref = _put(self.lake, "games", "games_v2", games)
        teams_ref = _put(self.lake, "teams", "teams_v1", teams)
        v1 = allplays_to_byplay(
            plays,
            nullable_ppa=True,
            v1_collision_exceptions=frozenset({COLLISION}),
        )
        v1 = v1[v1["game_id"].isin(scope)].reset_index(drop=True)
        if mutate_v1:
            v1 = mutate_v1(v1)
        byplay_ref = _put(
            self.lake, "byplay", "byplay_v1", v1, (plays_ref, games_ref, teams_ref)
        )
        dummy = {
            "uri": "lake/silver/dataset=x/version=0/data.parquet",
            "sha256": "0" * 64,
        }
        ref = lambda r: {"uri": r.uri, "sha256": r.content_sha}  # noqa: E731
        self.base = {
            "schema_version": "season_revision_v1",
            "season": 2026,
            "revision_id": "season-2026-w16-preview-r1",
            "captured_at": "2026-12-06T23:16:15.259393Z",
            "pre_week_cutoffs": {"15": "2026-12-06T23:20:56Z"},
            "post_week_cutoffs": {"14": "2026-12-06T23:15:41Z"},
            "inputs": {
                "schedule": ref(games_ref),
                "finals": dummy,
                "byplay": ref(byplay_ref),
                "drives": dummy,
                "reconciliation": dummy,
                "teams": ref(teams_ref),
                "venue_games": ref(games_ref),
            },
        }
        self.base_path = conf / BASE_NAME
        self.write_base()

    @staticmethod
    def _dir(tmp: Path, name: str) -> Path:
        path = tmp / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    def write_base(self) -> None:
        self.base_path.write_text(json.dumps(self.base, indent=2) + "\n")

    @property
    def base_sha(self) -> str:
        return _sha(self.base_path.read_bytes())

    def run(self, *, active="match", **kwargs) -> dict:
        sha = self.base_sha if active == "match" else active
        return candidate.build_candidate(
            season=2026,
            base_manifest=Path("conf/season/2026") / BASE_NAME,
            reader=self.lake,
            writer=self.sink,
            active_manifest_sha=lambda: sha,
            code_sha="a" * 40,
            repo_root=self.repo,
            **kwargs,
        )

    def sink_files(self) -> list[str]:
        return sorted(
            p.name for p in Path(self.sink.root_path).rglob("*") if p.is_file()
        )


@pytest.fixture(scope="module")
def models():
    from cks_picks_cfb.epa import EPModel, FGModel

    return {"ep": EPModel.load(), "fg": FGModel.load()}


def test_build_writes_derived_manifest_with_refs_and_provenance(
    tmp_path, models
) -> None:
    env = Env(tmp_path)
    before = env.base_path.read_bytes()

    result = env.run(**models)

    assert result["status"] == "written"
    assert env.base_path.read_bytes() == before
    derived = json.loads(Path(result["manifest"]).read_text())
    assert derived["derived_from"] == {
        "path": f"conf/season/2026/{BASE_NAME}",
        "sha256": _sha(before),
    }
    assert derived["code_sha"] == "a" * 40
    for name, entry in env.base["inputs"].items():
        assert derived["inputs"][name] == entry
    assert set(derived["inputs"]) - set(env.base["inputs"]) == {
        "byplay_v2",
        "byplay_epa",
    }
    for key, dataset, schema in (
        ("byplay_v2", "byplay", "byplay_v2"),
        ("byplay_epa", "byplay_epa", "byplay_epa_v1"),
    ):
        entry = derived["inputs"][key]
        frame = read_dataset(
            env.sink,
            DatasetRef(dataset, "", schema, entry["sha256"], entry["uri"]),
        )
        assert len(frame) == result["rows"][key]
    v2 = read_dataset(
        env.sink,
        DatasetRef(
            "byplay", "", "byplay_v2", *_ref_tail(derived["inputs"]["byplay_v2"])
        ),
    )
    assert set(v2["game_id"]) == {IN_SCOPE}  # out-of-scope games are not built
    assert "source_play_id" in v2


def _ref_tail(entry):
    return entry["sha256"], entry["uri"]


def test_derived_filename_is_not_a_committed_manifest_version(tmp_path, models) -> None:
    env = Env(tmp_path)
    path = Path(env.run(**models)["manifest"])

    assert path.name == "revision_manifest_w16_epa_v1.json"
    assert path.parent == env.base_path.parent
    assert VERSIONED.fullmatch(path.name) is None
    assert derived_name(BASE_NAME) == path.name
    with pytest.raises(CandidateError):
        derived_name("revision_manifest_w16_epa_v1.json")


def test_rerun_is_idempotent_and_deterministic(tmp_path, models) -> None:
    env = Env(tmp_path)
    first = env.run(**models)
    manifest_bytes = Path(first["manifest"]).read_bytes()
    files = env.sink_files()

    second = env.run(**models)

    assert second["status"] == "unchanged"
    assert second["manifest_sha256"] == first["manifest_sha256"]
    assert Path(second["manifest"]).read_bytes() == manifest_bytes
    assert env.sink_files() == files


def test_existing_v1_is_never_rewritten_and_next_build_is_v2(tmp_path, models) -> None:
    env = Env(tmp_path)
    existing = env.base_path.parent / derived_name(BASE_NAME)
    existing.write_text("{}\n")

    result = env.run(**models)

    path = Path(result["manifest"])
    assert result["status"] == "written"
    assert path.name == "revision_manifest_w16_epa_v2.json"
    assert VERSIONED.fullmatch(path.name) is None
    assert json.loads(path.read_text())["revision_id"].endswith("-r1-epa-v2")
    assert existing.read_text() == "{}\n"


def test_changed_content_writes_the_next_version_and_rerun_reuses_it(
    tmp_path, models
) -> None:
    env = Env(tmp_path)
    first = Path(env.run(**models)["manifest"])
    before = first.read_bytes()
    env.base["captured_at"] = "2026-12-07T00:00:00Z"
    env.write_base()

    second = env.run(**models)
    again = env.run(**models)

    assert second["status"] == "written"
    assert Path(second["manifest"]).name == "revision_manifest_w16_epa_v2.json"
    assert again["status"] == "unchanged"
    assert again["manifest"] == second["manifest"]
    assert first.read_bytes() == before
    assert len(list(env.base_path.parent.glob("*_epa_v*.json"))) == 2


def test_summary_counts_the_fumble_rule_over_in_scope_plays(tmp_path, models) -> None:
    def fumbles(plays: pd.DataFrame) -> pd.DataFrame:
        plays = plays.copy()
        rush = plays["play_type"].eq("Rush")
        for game, texts in (
            (IN_SCOPE, ["A. Back rush for 2 yards", "A. Back"]),
            (OUT_OF_SCOPE, ["A. Back rush for 2 yards"]),
        ):
            index = plays.index[rush & plays["game_id"].eq(game)][: len(texts)]
            plays.loc[index, "play_type"] = "Fumble"
            plays.loc[index, "play_text"] = texts
        return plays

    result = Env(tmp_path, mutate_plays=fumbles).run(**models)

    assert result["fumble_rule"] == {"retyped": {"Rush": 1}, "no_play": 1}


@pytest.mark.parametrize("active", ["f" * 64, None])
def test_base_not_the_active_production_manifest_stops_before_any_write(
    tmp_path, models, active
) -> None:
    env = Env(tmp_path)

    with pytest.raises(CandidateError, match="Production"):
        env.run(active=active, **models)
    assert env.sink_files() == []
    assert not (env.base_path.parent / derived_name(BASE_NAME)).exists()


def _null_clocks(game_ids):
    def mutate(plays: pd.DataFrame) -> pd.DataFrame:
        plays = plays.copy()
        plays.loc[
            plays["game_id"].isin(game_ids), ["clock_minutes", "clock_seconds"]
        ] = np.nan
        return plays

    return mutate


def test_in_scope_capture_with_all_null_clocks_stops(tmp_path, models) -> None:
    env = Env(tmp_path, mutate_plays=_null_clocks([IN_SCOPE]))

    with pytest.raises(CandidateError, match="all-null clocks"):
        env.run(**models)
    assert env.sink_files() == []


def test_out_of_scope_capture_with_all_null_clocks_is_ignored(tmp_path, models) -> None:
    plays = _raw()
    assert plays.loc[plays["game_id"] == OUT_OF_SCOPE, "clock_minutes"].isna().all()

    assert Env(tmp_path).run(**models)["status"] == "written"


def test_v2_with_extra_provider_play_stops(tmp_path, models) -> None:
    # The collision game keeps two provider plays in v2 but one in the v1 lineage.
    env = Env(tmp_path, scope=(IN_SCOPE, COLLISION))

    with pytest.raises(CandidateError, match="duplicate sequence keys"):
        env.run(**models)
    assert env.sink_files() == []


def test_v2_cell_difference_from_base_byplay_stops(tmp_path, models) -> None:
    def mutate(v1: pd.DataFrame) -> pd.DataFrame:
        v1 = v1.copy()
        v1.loc[v1.index[5], "play_text"] = "tampered"
        return v1

    env = Env(tmp_path, mutate_v1=mutate)

    with pytest.raises(CandidateError, match="play_text"):
        env.run(**models)
    assert env.sink_files() == []


def test_changed_input_bytes_stop(tmp_path, models) -> None:
    env = Env(tmp_path)
    env.base["inputs"]["teams"]["sha256"] = "1" * 64
    env.write_base()

    with pytest.raises(CandidateError, match="verified inputs"):
        env.run(**models)
    assert env.sink_files() == []


def test_lake_writer_refuses_without_confirmation(tmp_path, capsys) -> None:
    with pytest.raises(CandidateError, match="--confirm-lake-write"):
        candidate.real_lake_writer(False)
    with pytest.raises(SystemExit, match="--confirm-lake-write"):
        candidate.main(["--season", "2026", "--base-manifest", "x.json"])


def test_generator_season_flag_defaults_to_2021_and_guards_committed_fixtures() -> None:
    script = (
        PROJECT_ROOT / "scripts/research/epa/generate_cfbfastr_fixtures.R"
    ).read_text()
    assert re.search(r"^SEASON <- 2021\b", script, re.M)
    assert 'args[[1]] == "--season"' in script
    # Without lab mode the committed 2021 fixtures are the output: other seasons are refused.
    assert "} else if (SEASON != 2021) {" in script
