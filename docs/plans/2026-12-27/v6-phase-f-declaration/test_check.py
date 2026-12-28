"""The checks `check.py` adds, on the synthetic public rehearsal world."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from scripts.research import phase_f_execution as execution
from scripts.research import phase_f_machinery as machinery
from scripts.research import phase_f_rehearsal as rehearsal

_SPEC = importlib.util.spec_from_file_location(
    "phase_f_declaration_check", Path(__file__).with_name("check.py")
)
check = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(check)


@pytest.fixture
def world(tmp_path):
    return rehearsal.build_public_world(tmp_path)


def _before(w):
    return check.before(w["sources"], w["registration"])


def _after(w):
    return check.after(w["sources"], w["declaration_path"], w["registration"])


def _declare(w):
    return execution.declare(
        w["sources"],
        w["pins"],
        w["declaration_path"],
        authorization=machinery.DECLARE_AUTHORIZATION_TEXT,
        registration=w["registration"],
    )


def _phase_f(w):
    return w["lab"] / "output" / execution.ROOT


def test_clean_run_passes(world):
    (_phase_f(world)).mkdir(parents=True)
    (_phase_f(world) / "lock").touch()  # what a refused `declare` leaves behind
    lines = _before(world)
    digest = _declare(world)
    declared = json.loads(world["declaration_path"].read_bytes())["schedule_pins"]
    assert lines[2:] == [
        f"pin {w} {p['uri']} {p['sha256']}"
        for w, p in sorted(declared.items(), key=lambda item: int(item[0]))
    ]
    assert _after(world) == digest


def test_earlier_retrieval_records_refuse_before(world):
    records = _phase_f(world) / "retrievals"
    records.mkdir(parents=True)
    (records / "000001-intent.json").write_bytes(b"{}")
    with pytest.raises(check.CheckError, match="earlier records"):
        _before(world)


def test_stray_ledger_file_refuses_before(world):
    (entry,) = (world["lab"] / "output").rglob("000013.json")
    (entry.parent / "000015.json").write_bytes(entry.read_bytes())
    with pytest.raises(check.CheckError, match="ledger folder"):
        _before(world)


def test_extra_team_field_passes_the_declaration_check_but_not_after(world):
    _declare(world)
    declaration = json.loads(world["declaration_path"].read_bytes())
    declaration["teams_frame"][0]["home_points"] = 0
    world["declaration_path"].write_bytes(machinery.declaration_bytes(declaration))
    # the gap: the existing check accepts the field
    machinery.check_declaration(
        declaration, world["sources"], registration=world["registration"]
    )
    with pytest.raises(check.CheckError, match="team rows"):
        _after(world)


@pytest.mark.parametrize(
    ("record", "change", "message"),
    [
        ("000003-receipt.json", {"status": "hash_mismatch"}, "receipt"),
        ("000003-intent.json", {"uri": "synthetic://other"}, "intent"),
        ("000010-intent.json", {}, "one intent and one receipt"),
    ],
)
def test_records_that_do_not_match_the_declaration_refuse_after(
    world, record, change, message
):
    _declare(world)
    path = _phase_f(world) / "retrievals" / record
    old = json.loads(path.read_bytes()) if path.exists() else {}
    path.write_text(json.dumps(old | change))
    with pytest.raises(check.CheckError, match=message):
        _after(world)


def test_edited_declaration_file_refuses_after(world):
    _declare(world)
    path = world["declaration_path"]
    # same parsed content, other bytes than the journal recorded
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(check.CheckError, match="does not record this declaration"):
        _after(world)
