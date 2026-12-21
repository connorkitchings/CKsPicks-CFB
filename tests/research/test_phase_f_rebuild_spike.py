from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from cks_picks_cfb.season import prepare
from cks_picks_cfb.season.release import projection_check
from scripts.research import phase_f_rebuild_spike as spike
from scripts.research.phase_f_v5_parity import write_canonical

HERE = Path(__file__).resolve()
NEW_FILES = (
    HERE,
    HERE.parents[2] / "scripts" / "research" / "phase_f_rebuild_spike.py",
)


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


class FakeReader:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def read_bytes(self, uri: str) -> bytes:
        self.calls.append(uri)
        return b"bytes"

    def object_metadata(self, uri: str):
        return {"uri": uri}


REVISION = {
    "inputs": {
        "schedule": {"uri": "lake/silver/dataset=games/version=a/data.parquet"},
        "finals": {"uri": "lake/silver/dataset=game_outcomes/version=b/data.parquet"},
        "byplay": {"uri": "lake/silver/dataset=byplay/version=c/data.parquet"},
    }
}


def test_outcome_blind_reader_raises_on_finals_pin_and_allows_others():
    inner = FakeReader()
    reader = spike.OutcomeBlindReader(inner, spike.outcome_uris_of(REVISION))

    assert reader.read_bytes(REVISION["inputs"]["schedule"]["uri"]) == b"bytes"
    with pytest.raises(spike.OutcomeAccessError):
        reader.read_bytes(REVISION["inputs"]["finals"]["uri"])
    with pytest.raises(spike.OutcomeAccessError):
        reader.object_metadata(REVISION["inputs"]["finals"]["uri"])
    # An unlisted outcomes dataset is still refused by its lake dataset name.
    with pytest.raises(spike.OutcomeAccessError):
        reader.read_bytes("lake/silver/dataset=game_outcomes/version=z/data.parquet")
    assert inner.calls == [REVISION["inputs"]["schedule"]["uri"]]


def test_blind_prepare_never_hands_outcomes_to_grading(monkeypatch):
    seen: list[pd.DataFrame] = []

    def spy(predictions, schedule, finals, retained, fallback, **kwargs):
        if len(finals):
            pytest.fail("grade_predictions was handed outcome rows")
        seen.append(finals)
        return pd.DataFrame({"result": [None]})

    monkeypatch.setattr(prepare, "grade_predictions", spy)
    finals = pd.DataFrame(
        {"season": [2026], "game_id": [1], "home_points": [31], "away_points": [3]}
    )
    with spike.outcome_blind_prepare(prepare):
        # The path under test passes real finals, exactly as prepare.compute does.
        prepare.grade_predictions(
            pd.DataFrame(),
            pd.DataFrame(),
            finals,
            pd.DataFrame(),
            pd.DataFrame(),
            live_week=1,
            as_of="2026-10-26T15:09:32Z",
        )
    assert len(seen) == 1 and seen[0].empty
    # The unguarded spy refuses the same call, proving the guard is what protects it.
    with pytest.raises(pytest.fail.Exception):
        prepare.grade_predictions(
            pd.DataFrame(),
            pd.DataFrame(),
            finals,
            pd.DataFrame(),
            pd.DataFrame(),
            live_week=1,
            as_of="x",
        )


def make_world(tmp_path: Path, *, pins_present: tuple[str, ...]):
    lake = tmp_path / "lake_root"
    refs = {}
    for name in ("schedule", "byplay"):
        uri = f"lake/silver/dataset={name}/version=v/data.parquet"
        raw = name.encode()
        if name in pins_present:
            (lake / uri).parent.mkdir(parents=True, exist_ok=True)
            (lake / uri).write_bytes(raw)
        refs[name] = {"uri": uri, "sha256": sha(raw)}
    revision = {
        "captured_at": "2026-10-26T15:00:00Z",
        "inputs": {
            **refs,
            "market_quotes": {
                "uri": "lake/silver/dataset=market_quotes/version=q1/data.parquet",
                "sha256": "f" * 64,
            },
        },
    }
    revision_raw = json.dumps(revision).encode()
    model = {"inputs": {}}
    model_raw = json.dumps(model).encode()
    conf = tmp_path / "conf"
    conf.mkdir(parents=True)
    (conf / "revision.json").write_bytes(revision_raw)
    (conf / "model.json").write_bytes(model_raw)
    row = {
        "release_id": "production-season-2026-aaaaaaaaaaaaaaaaaaaaaaaa",
        "model_manifest_sha256": sha(model_raw),
        "revision_manifest_sha256": sha(revision_raw),
        "workflow_version": "season_workflow_v1",
        "grading_policy_sha256": "g" * 64,
        "code_sha": "1" * 40,
        "config_sha": "c" * 64,
        "run_manifest_uri": "season-run:x/run-manifest.json",
        "run_manifest_sha256": "r" * 64,
        "verification_uri": "season-run:x/verification.json",
        "verification_sha256": "v" * 64,
        "active_week": 9,
        "created_at": "2026-10-26 15:00:30+00:00",
    }
    export = {"production": {"season_releases": [row]}}
    audit = {
        "registered_digests": {
            "releases": [
                {
                    "release": "923f3c7b",
                    "environment": "production",
                    "authenticated": True,
                    "predictions": {"rows": 1, "sha256": "d" * 64},
                }
            ]
        }
    }
    return row, export, audit, lake, conf


def inventory(tmp_path, *, pins_present, manifests=True, run_id_for=lambda i: "no"):
    row, export, audit, lake, conf = make_world(tmp_path, pins_present=pins_present)
    row["release_id"] = "production-season-2026-923f3c7bb97d007642b4d14c"
    index = spike.json_sha_index([("conf", conf)]) if manifests else {}
    return spike.release_inventory(
        "923f3c7b",
        export=export,
        audit=audit,
        manifests=index,
        lake_roots=[("lake", lake)],
        run_roots=[tmp_path / "no_runs"],
        repo=tmp_path,
        run_id_for=run_id_for,
    )


def test_missing_pin_is_named_exactly(tmp_path):
    inv = inventory(tmp_path, pins_present=("schedule",))

    assert not inv["complete"]
    byplay = [g for g in inv["required_gaps"] if "'byplay'" in g]
    assert byplay == [
        "revision pin 'byplay' bytes absent: "
        "lake/silver/dataset=byplay/version=v/data.parquet "
        f"(sha256 {sha(b'byplay')})"
    ]
    assert not [g for g in inv["required_gaps"] if "'schedule'" in g]
    assert (
        "market snapshot captured_at timestamps unreadable: market_quotes "
        "version q1 bytes not present"
    ) in inv["required_gaps"]
    assert any("code_sha " + "1" * 40 in g for g in inv["required_gaps"])


def test_missing_revision_manifest_is_named_exactly(tmp_path):
    inv = inventory(tmp_path, pins_present=(), manifests=False)

    expected = (
        "revision manifest with sha256 "
        f"{inv['revision_manifest']['sha256']} not found in any search root"
    )
    assert expected in inv["required_gaps"]
    assert inv["revision_pins"] == []


def test_as_of_is_accepted_only_when_it_hashes_to_the_run_id(tmp_path):
    target = "2026-10-26T15:00:07Z"

    def run_id_for(identity):
        ok = (
            identity["as_of"] == target
            and identity["through_week"] == 8
            and identity["next_week_mode"] == "live"
        )
        return "season-2026-aaaaaaaaaaaaaaaaaaaaaaaa" if ok else "other"

    # release_id keeps its environment prefix; the run id is everything after it.
    inv = inventory(tmp_path, pins_present=(), run_id_for=run_id_for)
    assert inv["identity_recovery"]["status"] == "unrecoverable"  # id mismatch here

    row = {
        **make_world(tmp_path / "w", pins_present=())[0],
        "release_id": "production-season-2026-aaaaaaaaaaaaaaaaaaaaaaaa",
    }
    found = spike.recover_as_of(row, "2026-10-26T15:00:00Z", run_id_for)
    assert found["status"] == "verified_against_run_id"
    assert (found["as_of"], found["through_week"]) == (target, 8)
    none = spike.recover_as_of(row, "2026-10-26T15:00:00Z", lambda i: "other")
    assert none["status"] == "unrecoverable" and none["hits"] == []


def test_inventory_output_is_deterministic_and_has_no_absolute_paths(tmp_path):
    outputs = []
    for run in ("a", "b"):
        built = spike.build_inventory(
            repo_main=tmp_path / "main",
            lab_root=tmp_path / "lab",
            releases=("923f3c7b",),
            run_id_for=lambda identity: "never",
        )
        path = tmp_path / f"{run}.json"
        write_canonical(built, path)
        outputs.append(path.read_bytes())
    assert outputs[0] == outputs[1]
    assert str(tmp_path).encode() not in outputs[0]
    assert b'"release": "923f3c7b"' in outputs[0]


def test_classify_rebuild_requires_exact_digest_equality():
    rows = [
        {"game_id": 1, "predicted_spread": 3.5},
        {"game_id": 2, "predicted_spread": -1.0},
    ]
    registered = projection_check(rows)

    ok = spike.classify_rebuild(rows, registered, projection_check)
    assert ok["status"] == "tier3_reconstructed_verified"
    assert ok["rebuilt_row_hash"] == registered["sha256"]

    changed = [dict(rows[0], predicted_spread=3.6), rows[1]]
    bad = spike.classify_rebuild(changed, registered, projection_check)
    assert bad["status"] == "unresolved"
    assert bad["confirmed"]["digest_equal"] is False
    assert bad["confirmed"]["row_count_equal"] is True
    assert (
        bad["suspected_causes"]
        and "first differing field" in bad["suspected_causes"][0]
    )


def test_rebuild_decision_stops_on_incomplete_inventory():
    decision = spike.rebuild_decision(
        {"release": "923f3c7b", "complete": False, "required_gaps": ["x absent"]}
    )
    assert decision["status"] == "unresolved"
    assert decision["missing"] == ["x absent"]


def test_new_files_hardcode_no_user_paths():
    for path in NEW_FILES:
        assert "/" + "Users/" not in path.read_text(), path
