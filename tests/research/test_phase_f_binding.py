"""Declaration schema 2: what it binds, and that any change refuses before a retrieval.

Synthetic world only; the two protocol documents are the only real files copied.
"""

from __future__ import annotations

import copy
import inspect
import shutil
import sys
import types

import pytest

from scripts.research import phase_f_binding as binding
from scripts.research import phase_f_machinery as machinery
from scripts.research import phase_f_rehearsal as rehearsal

REVISIONS = "conf/season/2026"
HELPER = "scripts/research/rehearsal_helper.py"


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    return rehearsal.build_world(tmp_path_factory.mktemp("world"))


@pytest.fixture
def clone(world, tmp_path):
    """A private copy of the world that a test may tamper with."""
    root = tmp_path / "w"
    shutil.copytree(world["work"], root)
    old = world["sources"]
    sources = machinery.DeclarationSources(
        root / "repo",
        rehearsal.temporary_storage(root),
        old.frozen_prefix,
        old.controls_prefix,
        root / "forecasts",
        root / "inputs",
    )
    pins = rehearsal.SyntheticPins(world["pins"].blobs)
    return {**world, "work": root, "sources": sources, "pins": pins}


def build(w, **changes):
    kwargs = {
        "authorization": machinery.DECLARE_AUTHORIZATION_TEXT,
        "registration": w["registration"],
        **changes,
    }
    return machinery.build_declaration(w["sources"], w["pins"], **kwargs)


def check(w, declaration=None):
    return machinery.check_declaration(
        declaration or w["declaration"], w["sources"], registration=w["registration"]
    )


# ------------------------------------------------------------------ what is bound
def test_the_declaration_records_the_registered_items(world):
    d, registration = world["declaration"], world["registration"]
    assert d["schema"] == 2
    assert d["input_sha256"] == registration.input_sha256
    assert d["equal_information_clause_sha256"] == (
        machinery.EQUAL_INFORMATION_CLAUSE_SHA256
    )
    assert d["comparator_clause_sha256"] == machinery.EXPECTED_COMPARATOR_CLAUSE_SHA256
    assert d["population"]["games"] == 9 * 59
    assert set(d["population"]["games_per_week"].values()) == {59}
    assert d["timing_evidence"]["verified_weeks"] == list(range(7, 16))
    assert len(d["served_equality_evidence"]) == 2
    assert d["ledger"]["prior_looks"] == 13
    assert len(d["lineage_audit"]["shared_components"]) == 2
    assert d["lineage_audit"]["training_seasons"] == [2018, 2019, *range(2021, 2026)]
    assert d["outcome_source"]["finals_uri"] == "synthetic://finals"
    assert d["outcome_source"]["manifest_name"] == "final"
    assert HELPER in d["code"]["files"]
    assert "numpy" in d["dependencies"]["distributions"]
    assert not {"comparator_releases", "machinery_sha256"} & set(d)
    assert (d["authorization_text_required"]) == "Authorized: score Phase F."


def test_the_declaration_reads_exactly_the_nine_weekly_pins(world):
    pinned = [p["uri"] for p in world["declaration"]["schedule_pins"].values()]
    assert sorted(world["pins"].calls[:9]) == sorted(pinned)
    assert not any(uri.startswith("synthetic://") for uri in world["pins"].calls)


def test_the_real_registration_binds_the_registered_files():
    registration = machinery.REGISTERED
    assert registration.input_sha256 == machinery.REGISTERED_INPUT_SHA256
    assert registration.spec == machinery.population_spec()
    assert registration.command_module == "scripts.research.phase_f_cli"
    assert registration.prior_looks == 13
    repo = rehearsal.REPO
    for path, digest in (
        registration.timing_evidence,
        *registration.served_equality_evidence,
    ):
        assert machinery.sha256((repo / path).read_bytes()) == digest
    fields = machinery._evidence_fields(repo, registration)
    assert fields["timing_evidence"]["verified_weeks"] == list(range(7, 16))
    audit = (repo / registration.lineage_audit_path).read_text()
    assert len(machinery._shared_components(audit)) == 3


@pytest.mark.parametrize("text", ["", "Authorized: score Phase F.", "Authorized"])
def test_declaring_needs_the_exact_authorization(clone, text):
    with pytest.raises(machinery.AuthorizationError, match="schedule pins"):
        build(clone, authorization=text)
    assert clone["pins"].calls == []


def test_checking_cannot_read_anything_remote():
    for function in (machinery.check_declaration, machinery.verify_declaration):
        assert "reader" not in inspect.signature(function).parameters


# ------------------------------------------------------------------ tamper matrix
def _flip(path):
    path.write_bytes(path.read_bytes() + b" ")


def _edit(path, old, new):
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new, 1))


def _repo(w):
    return w["sources"].repo_root


def _lab(w, prefix, name):
    return w["work"] / "output" / prefix / name


def _extra_look(w):
    rehearsal.seed_ledger_look(w["sources"].storage, 14)


#: Bound items with a registered value: declaring and checking both refuse.
REGISTERED_ITEMS = {
    "game_forecasts": lambda w: _flip(
        w["sources"].forecast_dir / "game_forecasts.parquet"
    ),
    "team_forecasts": lambda w: _flip(
        w["sources"].forecast_dir / "team_forecasts.parquet"
    ),
    "forecast_manifest": lambda w: _flip(w["sources"].forecast_dir / "manifest.json"),
    "inputs_manifest": lambda w: _flip(w["sources"].inputs_dir / "manifest.json"),
    "frozen_fit_manifest": lambda w: _flip(
        _lab(w, w["sources"].frozen_prefix, "manifest.json")
    ),
    "frozen_fit_file": lambda w: _flip(
        _lab(w, w["sources"].frozen_prefix, "stack.json")
    ),
    "control_fit_manifest": lambda w: _flip(
        _lab(w, w["sources"].controls_prefix, "manifest.json")
    ),
    "control_fit_file": lambda w: _flip(
        _lab(w, w["sources"].controls_prefix, "p_a.json")
    ),
    "fit_module": lambda w: _flip(_repo(w) / "scripts/research/phase_f_anchors.py"),
    "protocol_md": lambda w: _flip(_repo(w) / machinery.PROTOCOL_MD_PATH),
    "protocol_yaml": lambda w: _flip(_repo(w) / machinery.PROTOCOL_YAML_PATH),
    "timing_evidence": lambda w: _flip(_repo(w) / rehearsal.TIMING_PATH),
    "served_evidence_one": lambda w: _flip(_repo(w) / rehearsal.SERVED_PATHS[0]),
    "served_evidence_two": lambda w: _flip(_repo(w) / rehearsal.SERVED_PATHS[1]),
    "audit_table": lambda w: _edit(
        _repo(w) / rehearsal.AUDIT_PATH, "## Shared components", "## Other"
    ),
    "extra_ledger_look": _extra_look,
}
#: Committed items a declaration records as found: only a later change can be detected.
RECORDED_ITEMS = {
    "code_file": lambda w: _flip(_repo(w) / HELPER),
    "audit_row": lambda w: _edit(
        _repo(w) / rehearsal.AUDIT_PATH, "Comparator |", "Elsewhere |"
    ),
    "weekly_pin_hash": lambda w: _edit(
        _repo(w) / REVISIONS / "revision_manifest_w9.json",
        '"sha256": "',
        '"sha256": "0',
    ),
    "final_close_manifest": lambda w: _flip(
        _repo(w) / REVISIONS / "revision_manifest_final.json"
    ),
    "inputs_week_file": lambda w: _flip(
        w["sources"].inputs_dir / "inputs_week09.parquet"
    ),
}


def refusal(call):
    with pytest.raises((RuntimeError, ValueError)) as caught:
        call()
    return caught.value


@pytest.mark.parametrize("item", sorted(REGISTERED_ITEMS))
def test_an_altered_registered_item_refuses_before_any_retrieval(clone, item):
    REGISTERED_ITEMS[item](clone)
    refusal(lambda: build(clone))
    refusal(lambda: check(clone))
    assert clone["pins"].calls == []


@pytest.mark.parametrize("item", sorted(RECORDED_ITEMS))
def test_an_altered_recorded_item_refuses_at_check(clone, item):
    RECORDED_ITEMS[item](clone)
    refusal(lambda: check(clone))
    assert clone["pins"].calls == []


def test_an_altered_inputs_file_refuses_before_the_first_pin_read(clone):
    RECORDED_ITEMS["inputs_week_file"](clone)
    refusal(lambda: build(clone))
    assert clone["pins"].calls == []


def test_a_weekly_pin_naming_a_final_close_object_is_never_read(clone):
    uri = clone["declaration"]["schedule_pins"]["7"]["uri"]
    path = _repo(clone) / REVISIONS / "revision_manifest_final.json"
    _edit(path, "synthetic://finals", uri)
    with pytest.raises(machinery.DeclarationError, match="final-close"):
        build(clone)
    assert clone["pins"].calls == []


def test_a_changed_earlier_ledger_entry_refuses(clone):
    pid = clone["declaration"]["ledger"]["protocol_id"]
    path = clone["work"] / "output" / f"ratings-lab/v1/ledger/{pid}/000013.json"
    _edit(path, '"arm":"rehearsal"', '"arm":"edited"')
    with pytest.raises(machinery.DeclarationError, match="ledger"):
        check(clone)


@pytest.mark.parametrize("problem", ["unverified", "unproven_input", "week_missing"])
def test_unproven_input_timing_refuses(clone, problem):
    timing = _repo(clone) / rehearsal.TIMING_PATH
    old, new = {
        "unverified": ('"determination":"verified"', '"determination":"unproven"'),
        "unproven_input": ('"unproven_inputs":[]', '"unproven_inputs":["venues"]'),
        "week_missing": ('"week":7}', '"week":6}'),
    }[problem]
    _edit(timing, old, new)
    registration = clone["registration"]
    registration = rehearsal.dataclasses.replace(
        registration,
        timing_evidence=(rehearsal.TIMING_PATH, machinery.sha256(timing.read_bytes())),
    )
    with pytest.raises(machinery.DeclarationError, match="timing"):
        build(clone, registration=registration)
    assert clone["pins"].calls == []


def test_wrong_training_seasons_refuse(clone):
    registration = rehearsal.dataclasses.replace(
        clone["registration"], training_seasons=(2018,)
    )
    with pytest.raises(machinery.DeclarationError, match="training seasons"):
        build(clone, registration=registration)
    assert clone["pins"].calls == []


def test_every_altered_declaration_field_refuses(world, monkeypatch):
    derived = machinery._derive(world["sources"], world["registration"])
    monkeypatch.setattr(machinery, "_derive", lambda *a: derived)
    check(world)
    for key, value in world["declaration"].items():
        altered = copy.deepcopy(world["declaration"])
        if isinstance(value, dict):
            altered[key] = {**value, "altered": 1}
        elif isinstance(value, list):
            altered[key] = value[1:]
        else:
            altered[key] = f"{value}0"
        with pytest.raises((machinery.PhaseFError, ValueError)):
            check(world, altered)
    for altered in (
        {**world["declaration"], "note": "added"},
        {k: v for k, v in world["declaration"].items() if k != "ledger"},
    ):
        with pytest.raises(machinery.DeclarationError):
            check(world, altered)


# ------------------------------------------------------------------ the committed file
def verify(w, path):
    return machinery.verify_declaration(
        path, w["sources"], registration=w["registration"]
    )


def test_a_committed_declaration_verifies_and_returns_the_forecasts(clone):
    path = rehearsal.commit_declaration(clone)
    declaration, team, games = verify(clone, path)
    assert declaration == clone["declaration"]
    assert len(team) == 2 * len(games) == 1080
    assert clone["pins"].calls == []


@pytest.mark.parametrize(
    "tamper, message",
    [
        (lambda repo, path: _flip(path), "not clean"),
        (lambda repo, path: (repo / "stray.py").write_text("x"), "not clean"),
        (
            lambda repo, path: rehearsal.git(repo, "rm", "-q", "--cached", path.name),
            "not clean",
        ),
    ],
    ids=["edited", "untracked_file", "removed_from_index"],
)
def test_a_dirty_tree_refuses(clone, tamper, message):
    path = rehearsal.commit_declaration(clone)
    tamper(_repo(clone), path)
    with pytest.raises(machinery.DeclarationError, match=message):
        verify(clone, path)


def test_an_ignored_uncommitted_declaration_refuses(clone):
    repo = _repo(clone)
    (repo / ".gitignore").write_text("declaration.json\n")
    path = rehearsal.commit_declaration(clone)
    with pytest.raises(machinery.DeclarationError, match="git show"):
        verify(clone, path)


def test_a_loaded_repository_module_outside_the_closure_refuses(clone, monkeypatch):
    path = rehearsal.commit_declaration(clone)
    rogue = types.ModuleType("rogue")
    rogue.__file__ = str(_repo(clone) / "scripts/research/rogue.py")
    monkeypatch.setitem(sys.modules, "rogue", rogue)
    with pytest.raises(binding.BindingError, match="rogue.py"):
        verify(clone, path)


# ------------------------------------------------------------------ closure
def module(tmp_path, source, **files):
    (tmp_path / "command.py").write_text(source)
    for name, text in files.items():
        (tmp_path / f"{name}.py").write_text(text)
    return binding.import_closure("command", tmp_path)


def test_the_closure_holds_imported_files_and_distributions_only(tmp_path):
    got = module(
        tmp_path, "import numpy\nimport helper\n", helper="X = 1\n", unused="Y = 1\n"
    )
    assert set(got["code"]["files"]) == {"command.py", "helper.py"}
    assert got["code"]["files"]["helper.py"] == machinery.sha256(b"X = 1\n")
    assert got["dependencies"]["distributions"]["numpy"]
    assert got["dependencies"]["python"] and got["dependencies"]["machine"]


def test_an_unimportable_command_module_refuses(tmp_path):
    with pytest.raises(binding.BindingError, match="cannot import"):
        module(tmp_path, "import no_such_module_anywhere\n")


def test_project_code_loaded_from_elsewhere_refuses(tmp_path):
    with pytest.raises(binding.BindingError, match="outside the repository"):
        module(tmp_path, "import cks_picks_cfb\n")


def test_importing_for_the_closure_loads_no_dotenv(tmp_path, monkeypatch):
    monkeypatch.delenv("PYTHON_DOTENV_DISABLED", raising=False)
    monkeypatch.delenv("PHASE_F_SENTINEL", raising=False)
    (tmp_path / ".env").write_text("PHASE_F_SENTINEL=1\n")
    module(
        tmp_path,
        "import os\nfrom dotenv import load_dotenv\n"
        "load_dotenv('.env')\nassert 'PHASE_F_SENTINEL' not in os.environ\n",
    )


def test_the_numeric_self_check_repeats_and_follows_the_computation(monkeypatch):
    first = binding.numeric_self_check()
    assert binding.numeric_self_check() == first
    gain = machinery._gain
    monkeypatch.setattr(
        machinery,
        "_gain",
        lambda *a: {**(g := gain(*a)), "gain": g["gain"] * (1 + 1e-9)},
    )
    assert binding.numeric_self_check() != first
