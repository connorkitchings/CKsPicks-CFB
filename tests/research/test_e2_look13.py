"""E2 look 13 runner: ordering, refusals, resume, declaration drift, receipts, preflight.

Fakes and temporary labs, except two tests that read one stored summary from a real
lab when the run opts in (see `tests/real_lab.py`). No outcome file or ledger is
touched.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import e2_decisions, e2_layer, ledger
from cks_picks_cfb.ratings_lab.artifacts import (
    LocalLabStore,
    ReadOnlySource,
    ResearchStorage,
    sha256,
)
from scripts.research import e2_feasibility as e2
from scripts.research import e2_look13 as look13
from scripts.research import e2_look13_scoring as scoring
from scripts.research import e2_synthetic_worker as core
from scripts.research import simple_benchmarks as benchmarks
from tests import real_lab

COMMIT = "a" * 40
REAL_SUMMARY = None
if real_lab.ROOT:
    REAL_SUMMARY = next(
        real_lab.ROOT.glob(
            "output/ratings-lab/v1/runs/"
            "e2-feasibility-synthetic-supplement-summary-5b4440cb9f5b/summary.json"
        ),
        None,
    )
NO_LAB = "no real lab: set CKS_REAL_LAB_TESTS=1 and CFB_LAB_LOCAL_ROOT"
PROTOCOL = b"protocol_id: test-protocol\n"
SEASONS = (2018, 2019, 2021, 2022, 2023, 2024, 2025)
MODULES = ("mod_a.py", "mod_b.py")
CONFIG_PATH_IN_REPO = look13.CONFIG_IN_REPO


# ------------------------------------------------------------------ toy world
def toy_structure() -> core.StudyStructure:
    """Seven seasons of 5 weeks x 2 games among 8 teams per season (own copy)."""
    rng = np.random.default_rng(1)
    cols: dict[str, list] = {
        k: [] for k in ("season", "week", "game", "home", "team", "opp")
    }
    game = 0
    for season in SEASONS:
        for week in range(1, 6):
            order = rng.permutation(8)
            for pair in range(2):
                a, b = order[2 * pair], order[2 * pair + 1]
                game += 1
                for team, opp, home in ((a, b, True), (b, a, False)):
                    for key, value in zip(
                        cols, (season, week, game, home, team, opp), strict=True
                    ):
                        cols[key].append(value)
    c = {k: np.array(v) for k, v in cols.items()}
    n = len(c["season"])
    inputs = rng.normal(size=(n, 5))
    inputs[rng.random((n, 5)) < 0.03] = np.nan
    plc_int = np.stack([inputs.copy() for _ in range(20)])
    plc_add = np.stack([inputs.copy() for _ in range(20)])
    for m in range(20):
        plc_int[m][:, 3:] = np.roll(inputs[:, 3:], m + 1, axis=0)
        plc_add[m] = np.roll(inputs, 3 * (m + 1), axis=0)
    return core.StudyStructure(
        season=c["season"],
        week=c["week"],
        game_id=c["game"],
        is_home=c["home"],
        inputs=inputs,
        blend=27 + rng.normal(0, 3, n),
        plc_int=plc_int,
        plc_add=plc_add,
        geo_week=c["season"] * 100 + c["week"],
        geo_game=c["game"],
        geo_offense=c["season"] * 100 + c["team"],
        geo_defense=c["season"] * 100 + c["opp"],
        resamples=30,
    )


@pytest.fixture(scope="module")
def structure():
    return toy_structure()


@pytest.fixture(scope="module")
def truth(structure):
    """Row outcomes, the matching target frames and a V5 prediction frame."""
    rng = np.random.default_rng(7)
    a = structure.arrays
    y = a["blend"] + 2 * structure.add_basis + rng.normal(0, 2, structure.n_rows)
    rows = pd.DataFrame(
        {k: a[k] for k in ("season", "game_id", "is_home")} | {"points": y}
    )
    home = rows[rows.is_home].set_index(["season", "game_id"]).points
    away = rows[~rows.is_home].set_index(["season", "game_id"]).points
    games = pd.DataFrame({"home_points": home, "away_points": away}).reset_index()
    early = games.season < 2022
    team = structure.blend_eval + rng.normal(0, 1, len(structure.blend_eval))
    table = structure.table[["season", "game_id", "is_home"]].assign(team=team)
    wide = table.pivot(index=["season", "game_id"], columns="is_home", values="team")
    v5 = []
    for target, values in (
        ("margin", wide[True] - wide[False]),
        ("total", wide[True] + wide[False]),
    ):
        v5.append(values.rename("prediction").reset_index().assign(target=target))
    return {
        "training": games[early].reset_index(drop=True),
        "headline": games[~early].reset_index(drop=True),
        "v5": pd.concat(v5, ignore_index=True),
        "training_rows": int(structure.train.sum()),
    }


def headline_keys(structure) -> pd.DataFrame:
    table = structure.table
    keys = table.loc[table.season.isin(e2.SEASONS_HEADLINE), ["season", "game_id"]]
    return keys.drop_duplicates().sort_values(["season", "game_id"], ignore_index=True)


def sha_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass
class World:
    """A temporary lab, repo and loader spies wired into a `LookEnvironment`."""

    root: Path
    structure: object
    truth: dict
    env: look13.LookEnvironment = None
    head: dict = field(default_factory=dict)  # path -> bytes committed at HEAD
    commit: str = COMMIT
    calls: list = field(default_factory=list)  # (loader, ledger looks at call time)
    v5_shift: float = 0.0

    @property
    def repo(self) -> Path:
        return self.root / "repo"

    def looks(self) -> list[dict]:
        return ledger.read_all(self.env.base.storage, "test-protocol")

    def append_looks(self, count: int, family: str = "other") -> None:
        start = len(self.looks())
        for i in range(start + 1, start + count + 1):
            ledger.append(
                self.env.base.storage,
                ledger.LedgerEntry(
                    run_id=f"run-{i}",
                    commit=COMMIT,
                    protocol_hash=sha256(PROTOCOL),
                    family=f"{family}-{i}",
                    arm="arm",
                    look_count=i,
                    protocol_id="test-protocol",
                ),
                protocol_reader=lambda _c: PROTOCOL,
            )

    def commit_all(self) -> None:
        for path in (*MODULES, CONFIG_PATH_IN_REPO):
            file = self.repo / path
            if file.exists():
                self.head[path] = file.read_bytes()

    def spy(self, name, value):
        def load(*args):
            self.calls.append((name, len(self.looks())))
            return value() if callable(value) else value

        return load


def _git_show(world: World):
    def show(spec: str) -> bytes:
        ref, path = spec.split(":", 1)
        if ref == "HEAD":
            if path not in world.head:
                raise FileNotFoundError(path)
            return world.head[path]
        return (world.repo / path).read_bytes()

    return show


@pytest.fixture
def world(tmp_path, structure, truth, monkeypatch):
    w = World(root=tmp_path, structure=structure, truth=truth)
    (w.repo / "docs").mkdir(parents=True)
    for name in MODULES:
        (w.repo / name).write_text(f"# {name}\n")
    for doc in (look13.RESULTS_DOC, look13.CONTRACT_DOC):
        (w.repo / doc).parent.mkdir(parents=True, exist_ok=True)
        (w.repo / doc).write_text(f"document {doc}\n")
    (w.repo / "calibration").mkdir()
    (w.repo / "calibration" / "calibration.json").write_text("{}")
    out = LocalLabStore(tmp_path / "output")
    storage = e2.recording_storage(
        ResearchStorage(
            source=ReadOnlySource(LocalLabStore(tmp_path / "source")), output=out
        )
    )

    def unavailable(*_a, **_k):
        raise AssertionError("loader must not be called")

    base = e2.Environment(
        storage=storage,
        lab_root=tmp_path / "lab",
        commit=lambda: w.commit,
        git_show=_git_show(w),
        read_repo_file=lambda p: (w.repo / p).read_bytes(),
        protocol_id=lambda: "test-protocol",
        schedule_loader=unavailable,
        target_loader=unavailable,
        forecast_loader=unavailable,
        play_loader=unavailable,
    )

    def fake_preflight(_base):
        return {
            "commit": w.commit,
            "contract": {"sha256": e2.CONTRACT_SHA256},
            "review_pin": {"sha256": e2.REVIEW_SHA256},
        }

    def v5_frame():
        frame = w.truth["v5"].copy()
        frame["prediction"] += w.v5_shift
        return frame

    w.env = look13.LookEnvironment(
        base=base,
        config_path=w.repo / CONFIG_PATH_IN_REPO,
        work_dir=tmp_path / "work",
        supplement_work_dir=w.repo / "calibration",
        repo_root=w.repo,
        module_paths=MODULES,
        protocol_reader=lambda _c: PROTOCOL,
        base_preflight=fake_preflight,
        structure_builder=lambda _b: (structure, {}),
        training_loader=w.spy("training", lambda: w.truth["training"]),
        headline_loader=w.spy("headline", lambda: w.truth["headline"]),
        v5_loader=w.spy("v5", v5_frame),
        headline_keys_loader=lambda _root: headline_keys(structure),
    )
    w.append_looks(12)
    monkeypatch.setattr(look13, "STRUCTURE_CONTENT_SHA256", structure.sha256)
    monkeypatch.setattr(
        look13,
        "CALIBRATION_FILE_SHA256",
        sha_of(w.repo / "calibration/calibration.json"),
    )
    monkeypatch.setattr(
        look13,
        "RESULTS_DOC_SHA256",
        sha_of(w.repo / look13.RESULTS_DOC),
    )
    monkeypatch.setattr(
        look13,
        "SUPPLEMENT_CONTRACT_SHA256",
        sha256(b"supplement contract"),
    )
    base_show = base.git_show

    def show(spec: str) -> bytes:
        if spec.startswith(f"{look13.SUPPLEMENT_CONTRACT_COMMIT}:"):
            return b"supplement contract"
        return base_show(spec)

    w.env = w.env.with_base(git_show=show)
    summaries = {label: {"check": "toy"} for label in look13.EXPECTED_LABELS}
    monkeypatch.setattr(look13, "verify_stages", lambda env, stages=None: summaries)
    monkeypatch.setattr(look13, "power_disclosure", lambda reader: {"synthetic": True})
    return w


def declared(world: World) -> None:
    """Preflight, declare and 'commit' the configuration and modules."""
    look13.preflight(world.env)
    look13.declare(world.env, authorized=True)
    world.commit_all()


# ------------------------------------------------------------------ frozen constants
def test_frozen_constants_match_the_feasibility_contract():
    assert look13.CONSTANTS["delta"] == 0.03
    assert (look13.CONSTANTS["tau_main"], look13.CONSTANTS["tau_interaction"]) == (
        0.5,
        0.25,
    )
    assert look13.CONSTANTS["holm_family"] == ["H_int", "H_add"]
    assert look13.CONSTANTS["feasibility_contract_sha256"] == (
        "4ab6b9736063e437052d46e44f1aad4674c99c72fca05b5cbd3aeef0ef1c5c4e"
    )
    assert (look13.FAMILY, look13.ARM, look13.EXPECTED_LOOK) == (
        "v6_e2_matchup_interaction",
        "e2_matchup_interaction",
        13,
    )
    assert look13.LOOKS_BEFORE == 12
    assert look13.EXPECTED_HEADLINE_GAMES == 2998
    assert e2_decisions.DELTA == 0.03 and e2_layer.TAU_MAIN == 0.5


def test_expected_stages_are_sixteen_with_the_pinned_summary():
    assert len(look13.EXPECTED_LABELS) == 16 == len(set(look13.EXPECTED_LABELS))
    assert len(look13.SUPPLEMENT_STAGES) == 5
    assert look13.SUPPLEMENT_STAGES["supplement-summary"][1] == (
        "9dd9d9bd5c9e6706ee631051e677808e40f7a3550afa8211f2109293b3efd519"
    )
    assert "receipts-summary" in look13.EXPECTED_STAGES


def test_stage_names_follow_the_contract():
    assert (
        look13.stage_identity("preflight", COMMIT) == "e2-look13-preflight-aaaaaaaaaaaa"
    )
    assert look13.stage_identity("scoring", COMMIT) == "e2-look13-scoring-aaaaaaaaaaaa"


@pytest.mark.skipif(
    not (look13.ledger.REPO_ROOT / look13.RESULTS_DOC).exists(), reason="docs"
)
def test_pinned_documents_hold_in_the_repository():
    root = look13.ledger.REPO_ROOT
    assert sha_of(root / look13.RESULTS_DOC) == look13.RESULTS_DOC_SHA256
    assert sha_of(root / e2.CONTRACT_PATH) == e2.CONTRACT_SHA256


# ------------------------------------------------------------------ verify_stages
def publish_toy_stages(world: World, stale: str | None = None) -> dict:
    """16 manifests in the toy lab whose recorded module hashes are current."""
    storage = world.env.base.storage
    pins = {}
    for label in look13.EXPECTED_LABELS:
        modules = e2.module_hashes(e2.DEPENDENCY_MODULES, world.repo)
        if label == stale:
            modules = {**modules, "scripts/research/changed.py": "0" * 64}
        child = storage.write(key=f"ratings-lab/v1/runs/{label}/x.json", data=b"{}")
        ref = storage.publish_stage(
            stage="toy",
            identity=label,
            children=[child],
            metadata={"module_sha256": modules},
        )
        pins[label] = (ref.key, ref.sha256)
    return pins


@pytest.fixture
def real_stages(world, monkeypatch):
    monkeypatch.undo()  # drop the verify_stages fake; keep the toy lab
    return world, publish_toy_stages(world)


def test_verify_stages_returns_all_sixteen_in_order(real_stages):
    world, pins = real_stages
    result = look13.verify_stages(world.env, pins)
    assert list(result) == list(look13.EXPECTED_LABELS)
    assert result["receipts-summary"]["check"] == "manifest"
    assert result["supplement-summary"]["stale"] is False


def test_verify_stages_missing_stage_is_refused(real_stages):
    world, pins = real_stages
    del pins["supplement-study"]
    with pytest.raises(
        look13.StageVerificationError, match="missing.*supplement-study"
    ):
        look13.verify_stages(world.env, pins)


def test_verify_stages_extra_stage_is_refused(real_stages):
    world, pins = real_stages
    pins["unexpected"] = pins["history"]
    with pytest.raises(look13.StageVerificationError, match="extra.*unexpected"):
        look13.verify_stages(world.env, pins)


def test_verify_stages_silently_skipped_stage_is_refused(real_stages, monkeypatch):
    world, pins = real_stages
    original = e2.verify_currency

    def dropping(reader, stages, **kwargs):
        report = original(reader, stages, **kwargs)
        report["stages"].pop("history", None)
        return report

    monkeypatch.setattr(e2, "verify_currency", dropping)
    with pytest.raises(look13.StageVerificationError, match="history.*skipped"):
        look13.verify_stages(world.env, pins)


@pytest.mark.parametrize(
    "label", ["history", "synthetic-benchmark", "supplement-study"]
)
def test_verify_stages_stale_stage_is_refused(world, monkeypatch, label):
    monkeypatch.undo()
    pins = publish_toy_stages(world, stale=label)
    with pytest.raises(look13.StageVerificationError, match="is stale"):
        look13.verify_stages(world.env, pins)


def test_verify_stages_stale_upstream_stage_is_refused(world, monkeypatch):
    monkeypatch.undo()
    pins = publish_toy_stages(world, stale="measurements")
    with pytest.raises(look13.StageVerificationError, match="stale"):
        look13.verify_stages(world.env, pins)


def test_verify_stages_pin_mismatch_is_refused(real_stages):
    world, pins = real_stages
    key, _ = pins["receipts-summary"]
    pins["receipts-summary"] = (key, "0" * 64)
    with pytest.raises(e2.StageAccessError):
        look13.verify_stages(world.env, pins)


# ------------------------------------------------------------------ power disclosure
@pytest.mark.skipif(REAL_SUMMARY is None, reason=NO_LAB)
def test_power_disclosure_quotes_the_corrected_fixed_fold_figures():
    summary = json.loads(REAL_SUMMARY.read_text())
    disclosure = look13.derive_power_disclosure(summary)
    f = disclosure["procedure_F"]
    interaction = f["P_fitted_int_add_le_comparator_by_injected_rms"]
    additive = f["P_fitted_add_blend_ge_comparator_by_injected_rms"]
    assert [
        round(interaction[k]["p"] * 100, 1) for k in ("0", "0.15", "0.25", "0.4")
    ] == [
        45.7,
        32.7,
        19.2,
        4.9,
    ]
    assert all(interaction[k]["k"] == 0 for k in ("0.8", "1.5"))
    assert additive["0"]["k"] == 0 and additive["0"]["n"] == 13500
    assert round(additive["0.8"]["p"] * 100, 2) == 0.20
    assert round(additive["1.2"]["p"] * 100, 1) == 33.9
    assert disclosure["procedure_E"]["additive_by_injected_rms"]["1.2"]["sensitivity"]
    assert disclosure["early_week_stability"]["diagnostic_only"] is True
    assert look13._json_bytes(disclosure) == look13._json_bytes(
        look13.derive_power_disclosure(summary)
    )


@pytest.mark.skipif(REAL_SUMMARY is None, reason=NO_LAB)
def test_power_disclosure_refuses_a_summary_that_disagrees_with_the_results():
    summary = json.loads(REAL_SUMMARY.read_text())
    summary["by_interaction_level"]["eq|0.4"]["F"]["fitted_rms"]["int_add"][
        "P_pooled_le_comparator"
    ]["p"] = 0.5
    with pytest.raises(e2.PreflightError, match="0.4"):
        look13.derive_power_disclosure(summary)


# ------------------------------------------------------------------ preflight
def test_preflight_publishes_the_named_stage_with_allowlisted_children(world):
    result = look13.preflight(world.env)
    assert result["stage_key"].endswith(
        "e2-look13-preflight-aaaaaaaaaaaa/preflight.json"
    )
    assert set(result["receipt_sha256"]) == look13.PREFLIGHT_ALLOWLIST
    _, payload = benchmarks.load_stage(world.env.base.storage, result["stage_key"])
    meta = payload["metadata"]
    assert set(meta["module_sha256"]) == set(MODULES)
    assert meta["constants"] == json.loads(look13._json_bytes(look13.CONSTANTS))


def test_preflight_is_byte_identical_on_two_runs(world):
    first = look13.preflight(world.env)
    second = look13.preflight(world.env)
    assert first == second


def test_preflight_touches_no_outcome_loader_or_outcome_file(world):
    look13.preflight(world.env)
    assert world.calls == []
    logged = {key.rsplit("/", 1)[-1] for _, key in world.env.base.storage.output.log}
    assert not logged & {"outcomes.parquet", "pairs.parquet"}
    assert len(world.looks()) == 12
    exposure = json.loads(
        world.env.base.storage.output.read(
            "ratings-lab/v1/runs/e2-look13-preflight-aaaaaaaaaaaa/exposure.json"
        )
    )
    assert exposure["headline_loader_called"] is False
    assert exposure["prohibited_files_opened"] is False


def test_preflight_refuses_a_ledger_that_is_not_twelve_looks(world):
    world.append_looks(1)
    with pytest.raises(e2.PreflightError, match="exactly 12"):
        look13.preflight(world.env)
    assert len(world.looks()) == 13


def test_preflight_refuses_a_ledger_that_already_holds_the_family(world):
    ledger.append(
        world.env.base.storage,
        ledger.LedgerEntry(
            run_id="x",
            commit=COMMIT,
            protocol_hash=sha256(PROTOCOL),
            family=look13.FAMILY,
            arm=look13.ARM,
            look_count=13,
            protocol_id="test-protocol",
        ),
        protocol_reader=lambda _c: PROTOCOL,
    )
    with pytest.raises(e2.PreflightError):
        look13.preflight(world.env)


def test_preflight_refuses_a_structure_pin_mismatch(world, monkeypatch):
    monkeypatch.setattr(look13, "STRUCTURE_CONTENT_SHA256", "0" * 64)
    with pytest.raises(e2.PreflightError, match="structure"):
        look13.preflight(world.env)


def test_preflight_refuses_a_calibration_pin_mismatch(world, monkeypatch):
    monkeypatch.setattr(look13, "CALIBRATION_FILE_SHA256", "0" * 64)
    with pytest.raises(e2.PreflightError, match="calibration"):
        look13.preflight(world.env)


def test_preflight_refuses_a_changed_supplement_results_document(world):
    (world.repo / look13.RESULTS_DOC).write_text("edited\n")
    with pytest.raises(e2.PreflightError, match="results"):
        look13.preflight(world.env)


def test_preflight_refuses_a_changed_feasibility_contract(world):
    world.env = replace(
        world.env,
        base_preflight=lambda _b: {
            "commit": COMMIT,
            "contract": {"sha256": "0" * 64},
            "review_pin": {},
        },
    )
    with pytest.raises(e2.PreflightError, match="feasibility contract"):
        look13.preflight(world.env)


def test_preflight_refuses_missing_modules(world):
    (world.repo / MODULES[1]).unlink()
    with pytest.raises(e2.PreflightError, match="missing"):
        look13.preflight(world.env)


def test_preflight_export_guard_refuses_candidate_metric_keys(world, monkeypatch):
    monkeypatch.setattr(look13, "CONSTANTS", {**look13.CONSTANTS, "crps": 1})
    with pytest.raises(ValueError, match="forbidden"):
        look13.preflight(world.env)


# ------------------------------------------------------------------ declare
def test_declare_refuses_without_authorization(world):
    look13.preflight(world.env)
    with pytest.raises(PermissionError):
        look13.declare(world.env)
    assert not world.env.config_path.exists()


def test_declare_writes_the_config_from_the_preflight_stage(world):
    look13.preflight(world.env)
    config = look13.declare(world.env, authorized=True)
    assert json.loads(world.env.config_path.read_text()) == config
    assert config["family"] == look13.FAMILY and config["expected_look"] == 13
    assert set(config["modules"]) == set(MODULES)
    assert config["preflight_stage"]["key"].endswith("preflight.json")


def test_declare_refuses_when_modules_changed_since_the_preflight(world):
    look13.preflight(world.env)
    (world.repo / MODULES[0]).write_text("# changed\n")
    with pytest.raises(look13.DeclarationError, match="module hashes"):
        look13.declare(world.env, authorized=True)


def test_declare_refuses_a_ledger_that_is_not_twelve_looks(world):
    look13.preflight(world.env)
    world.append_looks(1)
    with pytest.raises(e2.PreflightError):
        look13.declare(world.env, authorized=True)


def test_declare_and_score_command_line_refuse_without_the_flag(capsys):
    for command in ("declare", "score"):
        with pytest.raises(SystemExit):
            look13.main(["--lab-root", "/nonexistent", command])
    assert "requires --authorized" in capsys.readouterr().err


# ------------------------------------------------------------------ score: refusals
def test_score_refuses_without_authorization_before_any_work(world):
    declared(world)
    with pytest.raises(PermissionError):
        look13.score(world.env)
    assert world.calls == [] and len(world.looks()) == 12


def test_score_refuses_a_missing_declaration(world):
    look13.preflight(world.env)
    with pytest.raises(look13.DeclarationError, match="not written"):
        look13.score(world.env, authorized=True)
    assert world.calls == [] and len(world.looks()) == 12


def test_score_refuses_an_uncommitted_declaration(world):
    look13.preflight(world.env)
    look13.declare(world.env, authorized=True)
    for path in MODULES:
        world.head[path] = (world.repo / path).read_bytes()  # config not committed
    with pytest.raises(look13.DeclarationError, match="not committed"):
        look13.score(world.env, authorized=True)
    assert world.calls == [] and len(world.looks()) == 12


def test_score_refuses_a_config_that_differs_from_the_committed_one(world):
    declared(world)
    world.env.config_path.write_text(world.env.config_path.read_text() + "\n")
    with pytest.raises(look13.DeclarationError, match="not committed"):
        look13.score(world.env, authorized=True)
    assert len(world.looks()) == 12


def test_score_refuses_a_module_changed_after_the_declaration(world):
    declared(world)
    (world.repo / MODULES[0]).write_text("# drifted\n")
    with pytest.raises(look13.DeclarationError, match="mismatch|differs"):
        look13.score(world.env, authorized=True)
    assert world.calls == [] and len(world.looks()) == 12


def test_score_refuses_a_module_not_committed_at_head(world):
    declared(world)
    world.head[MODULES[1]] = b"# older head\n"
    with pytest.raises(look13.DeclarationError, match=MODULES[1]):
        look13.score(world.env, authorized=True)
    assert world.calls == [] and len(world.looks()) == 12


def test_score_refuses_a_declaration_whose_constants_were_edited(world):
    declared(world)
    config = json.loads(world.env.config_path.read_text())
    config["constants"]["delta"] = 0.05
    world.env.config_path.write_text(
        json.dumps(config, indent=2, sort_keys=True) + "\n"
    )
    world.commit_all()
    with pytest.raises(look13.DeclarationError, match="differs"):
        look13.score(world.env, authorized=True)
    assert len(world.looks()) == 12


def test_score_refuses_a_ledger_that_is_not_twelve_looks(world):
    declared(world)
    world.append_looks(1)
    with pytest.raises(ValueError, match="Expected 12"):
        look13.score(world.env, authorized=True)
    assert world.calls == [] and len(world.looks()) == 13


# ------------------------------------------------------------------ score: ordering and result
def test_score_appends_look_13_before_every_outcome_loader(world):
    declared(world)
    result = look13.score(world.env, authorized=True)
    assert [name for name, _ in world.calls] == ["training", "headline", "v5"]
    assert all(looks == 13 for _, looks in world.calls)
    entries = world.looks()
    assert len(entries) == 13
    entry = entries[-1]
    assert (entry["family"], entry["arm"], entry["look_count"]) == (
        look13.FAMILY,
        look13.ARM,
        13,
    )
    assert entry["run_id"] == "e2-look13-scoring-aaaaaaaaaaaa"
    assert result["look_count"] == 13
    assert set(result["output_sha256"]) == set(scoring.OUTPUT_NAMES)


def test_score_writes_every_output_and_the_scoring_stage(world):
    declared(world)
    result = look13.score(world.env, authorized=True)
    storage = world.env.base.storage
    _, payload = benchmarks.load_stage(storage, result["scoring_stage"]["key"])
    stored = {c["key"].rsplit("/", 1)[-1]: c["sha256"] for c in payload["children"]}
    assert stored == result["output_sha256"]
    assert payload["metadata"]["output_sha256"] == stored


def test_score_trains_the_first_fold_on_every_training_row(world):
    declared(world)
    result = look13.score(world.env, authorized=True)
    prefix = world.looks()[-1]["metadata"]["output_prefix"]
    folds = json.loads(world.env.base.storage.output.read(f"{prefix}folds.json"))
    assert folds[0]["season"] == 2022
    assert folds[0]["n_train"] == world.truth["training_rows"]
    assert result["decision"]["status"] in {"ok", "invalid"}


def test_second_completed_scoring_is_refused(world):
    declared(world)
    look13.score(world.env, authorized=True)
    world.calls.clear()
    with pytest.raises(ValueError, match="second scoring"):
        look13.score(world.env, authorized=True)
    assert world.calls == [] and len(world.looks()) == 13


def test_identical_registration_resumes_after_an_interrupted_scoring(world):
    declared(world)
    failing = world.env.headline_loader

    def broken(*_a):
        raise RuntimeError("interrupted")

    world.env = replace(world.env, headline_loader=broken)
    with pytest.raises(RuntimeError, match="interrupted"):
        look13.score(world.env, authorized=True)
    assert len(world.looks()) == 13  # registered, not scored
    world.env = replace(world.env, headline_loader=failing)
    result = look13.score(world.env, authorized=True)
    assert len(world.looks()) == 13 and result["look_count"] == 13


def test_a_different_registration_is_never_resumed(world):
    declared(world)

    def broken(*_a):
        raise RuntimeError("interrupted")

    good = world.env.headline_loader
    world.env = replace(world.env, headline_loader=broken)
    with pytest.raises(RuntimeError):
        look13.score(world.env, authorized=True)
    world.env = replace(world.env, headline_loader=good)
    world.calls.clear()
    world.commit = "b" * 40  # a later commit: a different run id and declaration
    with pytest.raises(ValueError, match="refusing to resume"):
        look13.score(world.env, authorized=True)
    assert world.calls == [] and len(world.looks()) == 13


def test_a_failed_loader_input_leaves_the_registered_look_in_place(world):
    declared(world)
    world.truth = {**world.truth, "training": world.truth["training"].iloc[0:0]}
    world.env = replace(
        world.env, training_loader=world.spy("training", world.truth["training"])
    )
    with pytest.raises(ValueError, match="no outcome"):
        look13.score(world.env, authorized=True)
    assert len(world.looks()) == 13


# ------------------------------------------------------------------ report
def test_report_requires_a_registered_look(world):
    declared(world)
    with pytest.raises(ValueError, match="no registered look"):
        look13.report(world.env)
    assert world.calls == [] and len(world.looks()) == 12


def test_report_requires_a_completed_scoring_and_registers_nothing(world):
    declared(world)

    def broken(*_a):
        raise RuntimeError("interrupted")

    good = world.env.headline_loader
    world.env = replace(world.env, headline_loader=broken)
    with pytest.raises(RuntimeError):
        look13.score(world.env, authorized=True)
    world.env = replace(world.env, headline_loader=good)
    with pytest.raises(ValueError, match="needs a score"):
        look13.report(world.env)
    assert len(world.looks()) == 13


def test_report_reproduces_the_registered_outputs_without_a_new_look(world):
    declared(world)
    scored = look13.score(world.env, authorized=True)
    reported = look13.report(world.env)
    assert reported["reproduced"] is True
    assert reported["output_sha256"] == scored["output_sha256"]
    assert len(world.looks()) == 13


def test_report_detects_a_changed_input_as_a_tampered_output(world):
    declared(world)
    look13.score(world.env, authorized=True)
    world.v5_shift = 0.5
    with pytest.raises(ValueError, match="does not reproduce"):
        look13.report(world.env)
    assert len(world.looks()) == 13


def test_report_detects_a_tampered_stored_output(world):
    declared(world)
    look13.score(world.env, authorized=True)
    prefix = world.looks()[-1]["metadata"]["output_prefix"]
    (world.root / "output" / f"{prefix}decision.json").write_bytes(b"{}")
    with pytest.raises(ValueError):
        look13.report(world.env)


# ------------------------------------------------------------------ real loaders
def test_real_loaders_refuse_without_the_registered_entry(tmp_path):
    for loader in (look13.load_headline_targets, look13.load_v5_team_points):
        for entry in (None, {}, {"family": look13.FAMILY, "look_count": 12}):
            with pytest.raises(PermissionError):
                loader(tmp_path / "no-such-lab", entry)


REGISTERED = {"family": look13.FAMILY, "arm": look13.ARM, "look_count": 13}


def write_pinned_lab(tmp_path, monkeypatch, *, extra_rows=()):
    """Synthetic pinned files in the real layout; returns the three eligible game keys.

    Eligible: (2022, 1), (2022, 2), (2023, 5). Excluded: a postseason FBS-FBS game,
    an FBS-FCS game, and (2019, 1), which matches an eligible game_id but not its season.
    """
    # season, week, game_id, home class, away class
    games = [
        (2022, 1, 1, "fbs", "fbs"),
        (2022, 2, 2, "fbs", "fbs"),
        (2022, 3, 3, "fbs", "fcs"),
        (2022, 15, 4, "fbs", "fbs"),
        (2023, 1, 5, "fbs", "fbs"),
        (2019, 1, 1, "fbs", "fbs"),
        *extra_rows,
    ]
    frame = pd.DataFrame(games, columns=["season", "week", "game_id", "h", "a"])
    features = frame[["season", "week", "game_id"]].assign(
        home_points=frame.game_id * 10.0, away_points=frame.game_id * 1.0
    )
    population = frame.rename(
        columns={"h": "home_classification", "a": "away_classification"}
    )
    features.to_parquet(tmp_path / "features.parquet", index=False)
    population.to_parquet(tmp_path / "population.parquet", index=False)
    (tmp_path / "postseason.json").write_text(json.dumps([[2022, 4]]))

    def pin(name):
        return {"path": name, "sha256": sha_of(tmp_path / name)}

    monkeypatch.setattr(e2, "FEATURE_FRAME", pin("features.parquet"))
    monkeypatch.setattr(e2, "POSTSEASON", pin("postseason.json"))
    monkeypatch.setattr(benchmarks, "GAME_POPULATION", pin("population.parquet"))
    monkeypatch.setattr(look13, "EXPECTED_HEADLINE_GAMES", 3)
    return {(2022, 1), (2022, 2), (2023, 5)}


def test_headline_loaders_keep_only_regular_season_fbs_games(tmp_path, monkeypatch):
    eligible = write_pinned_lab(tmp_path, monkeypatch)
    keys = look13.headline_game_keys(tmp_path)
    assert list(keys.columns) == ["season", "game_id"]
    assert set(zip(keys.season, keys.game_id)) == eligible
    out = look13.load_headline_targets(tmp_path, REGISTERED)
    assert list(out.columns) == e2.TARGET_COLUMNS
    assert list(zip(out.season, out.game_id)) == sorted(eligible)
    assert list(out.home_points) == [10.0, 20.0, 50.0]


def test_headline_loaders_stop_on_a_wrong_game_count(tmp_path, monkeypatch):
    write_pinned_lab(tmp_path, monkeypatch)
    monkeypatch.setattr(look13, "EXPECTED_HEADLINE_GAMES", 2998)
    with pytest.raises(ValueError, match="2998"):
        look13.headline_game_keys(tmp_path)
    with pytest.raises(ValueError, match="2998"):
        look13.load_headline_targets(tmp_path, REGISTERED)


def test_headline_loaders_stop_on_a_game_id_repeated_across_seasons(
    tmp_path, monkeypatch
):
    write_pinned_lab(tmp_path, monkeypatch, extra_rows=[(2024, 1, 1, "fbs", "fbs")])
    with pytest.raises(ValueError, match="not unique"):
        look13.headline_game_keys(tmp_path)
    with pytest.raises(ValueError, match="not unique"):
        look13.load_headline_targets(tmp_path, REGISTERED)


def test_outcome_columns_are_read_only_with_a_game_key_filter(tmp_path, monkeypatch):
    write_pinned_lab(tmp_path, monkeypatch)
    reads = []
    real = look13.pq.read_table

    def spy(*args, **kwargs):
        reads.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(look13.pq, "read_table", spy)
    look13.headline_game_keys(tmp_path)
    assert reads and not any(
        {"home_points", "away_points"} & set(r.get("columns") or ["home_points"])
        for r in reads
    )
    reads.clear()
    look13.load_headline_targets(tmp_path, REGISTERED)
    outcome_reads = [r for r in reads if "home_points" in (r.get("columns") or [])]
    assert len(outcome_reads) == 1
    assert any(f[0] == "game_id" for f in outcome_reads[0]["filters"])


def test_preflight_stops_when_headline_keys_differ_from_the_structure(world):
    keys = headline_keys(world.structure)
    for broken in (keys.iloc[1:], keys.assign(game_id=keys.game_id + 1000)):
        env = replace(world.env, headline_keys_loader=lambda _root, b=broken: b)
        with pytest.raises(e2.PreflightError, match="headline game keys"):
            look13.preflight(env)


def test_v5_loader_projects_columns_and_never_reads_actual(tmp_path, monkeypatch):
    frame = pd.DataFrame(
        {
            "season": [2022, 2022],
            "game_id": [1, 1],
            "target": ["margin", "total"],
            "prediction": [3.0, 50.0],
            "actual": [7.0, 55.0],
        }
    )
    path = tmp_path / "v5.parquet"
    frame.to_parquet(path, index=False)
    monkeypatch.setitem(
        benchmarks.V5_PINS, "headline", {"path": "v5.parquet", "sha256": sha_of(path)}
    )
    out = look13.load_v5_team_points(tmp_path, REGISTERED)
    assert list(out.columns) == ["season", "game_id", "target", "prediction"]
