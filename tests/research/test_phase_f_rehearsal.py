"""The synthetic rehearsal of contract section 6, over the 445 public game ids.

One lifecycle runs through the real command module as subprocesses; each planted scenario
runs the in-process lifecycle. Tampering with each bound item is in
`test_phase_f_binding.py`, and every state of section 3.5 (fault injection, killed and
concurrent processes) is in `test_phase_f_execution.py`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket

import pytest

from cks_picks_cfb.ratings_lab import ledger
from cks_picks_cfb.ratings_lab.artifacts import sha256
from scripts.research import phase_f_execution as execution
from scripts.research import phase_f_machinery as machinery
from scripts.research import phase_f_readouts as readouts
from scripts.research import phase_f_rehearsal as rehearsal

CREDENTIAL = re.compile("KEY|SECRET|TOKEN|PASSWORD|DATABASE_URL|ACCOUNT_ID|BUCKET")
STAGE_LINE = re.compile(r"[a-z_]+( [0-9a-f]{64})?")


def credential_names() -> set[str]:
    return {n for n in os.environ if CREDENTIAL.search(n)}


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    """No credential is visible and no socket connects; one that appears fails."""

    def refuse(*_args, **_kwargs):
        raise AssertionError("a socket connection in the rehearsal")

    for name in credential_names():
        monkeypatch.delenv(name)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    yield
    assert credential_names() == set()


def real_files() -> dict[str, str]:
    """The configuration, protocol and committed evidence of the real checkout."""
    roots = ("conf", "docs/plans/2026-11-12", "docs/plans/2026-12-20/evidence")
    roots += ("docs/plans/2026-12-21/evidence",)
    return {
        str(p): sha256(p.read_bytes())
        for root in roots
        for p in (rehearsal.REPO / root).rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    }


@pytest.fixture(scope="module", autouse=True)
def the_real_files_do_not_change():
    before = real_files()
    assert before
    yield
    assert real_files() == before


def output(w):
    return w["work"] / "lab" / "output"


def lake_reads(w) -> list[str]:
    log = w["work"] / "lake.log"
    return log.read_text().split() if log.exists() else []


def looks(w) -> int:
    return len(ledger.read_all(w["sources"].storage, rehearsal.PROTOCOL_ID))


def result_dir(w):
    (found,) = (output(w) / execution.ROOT).glob("phase-f-*/scoring.json")
    return found.parent


def commands(w, *names) -> list:
    done = [rehearsal.run_command(w, name) for name in names]
    for name, run in zip(names, done, strict=True):
        assert run.returncode == 0, f"{name}: {run.stderr}"
    return done


def copy_world(w, root) -> dict:
    shutil.copytree(w["work"], root)
    storage = rehearsal.temporary_storage(root / "lab")
    return {
        **w,
        "work": root,
        "repo": root / "repo",
        "sources": machinery.DeclarationSources(
            root / "repo",
            storage,
            w["sources"].frozen_prefix,
            w["sources"].controls_prefix,
            root / "forecasts",
            root / "inputs",
        ),
    }


# ------------------------------------------------------------------ the real command
@pytest.fixture(scope="module")
def lifecycle(tmp_path_factory):
    """declare, commit, verify; then two independent copies each score, verify and read
    out. `declared` is the untouched committed state."""
    root = tmp_path_factory.mktemp("rehearsal")
    first = rehearsal.build_public_world(root / "first", real_code=True)
    (declare,) = commands(first, "declare")
    rehearsal.commit_all(first["repo"])
    pins = lake_reads(first)
    (first["work"] / "lake.log").unlink()
    declared = copy_world(first, root / "declared")
    second = copy_world(first, root / "second")
    runs = [
        [declare, *commands(first, "verify", "score", "verify", "readout")],
        commands(second, "score", "readout"),
    ]
    return {"first": first, "second": second, "declared": declared} | {
        "runs": runs,
        "pins": pins,
    }


def test_declaring_and_verifying_succeed_and_read_only_the_nine_pins(lifecycle):
    w = lifecycle["first"]
    declaration = json.loads((w["repo"] / "declaration.json").read_bytes())
    pinned = sorted(p["uri"] for p in declaration["schedule_pins"].values())
    assert lifecycle["pins"] == pinned
    assert declaration["code"]["command_module"] == "scripts.research.phase_f_cli"
    assert "scripts/research/phase_f_readouts.py" in declaration["code"]["files"]
    assert declaration["population"]["games"] == 445
    assert lifecycle["runs"][0][1].stdout.startswith("declaration_verified ")


def test_the_declared_frame_holds_the_planted_cases(lifecycle):
    raw = (lifecycle["first"]["repo"] / "declaration.json").read_bytes()
    frame = machinery.declared_teams(json.loads(raw))
    neutral = frame[frame.neutral_site].week.value_counts()
    assert {int(w): int(n) for w, n in neutral.items()} == rehearsal.NEUTRAL_BY_WEEK
    names = set(frame.home_team) | set(frame.away_team)
    assert {"UT San Antonio", "Hawai_i"} <= names
    assert not {"UTSA", "Hawai'i"} & names


def test_scoring_yields_the_planted_label_and_the_fourteenth_look(lifecycle):
    w = lifecycle["first"]
    decisions = json.loads((result_dir(w) / "decisions.json").read_bytes())
    assert decisions["scientific_confirmation"]["label"] == "confirmed_blend"
    assert decisions["adoption_eligibility"]["blend"]["eligible"] is True
    assert decisions["population"]["fbs_vs_fbs_games"] == 445
    assert decisions["outcome_alignment"]["swapped_game_ids"] == w["swapped"]
    assert lake_reads(w) == ["synthetic://finals", "synthetic://schedule"]
    assert looks(w) == 14
    assert lifecycle["runs"][0][3].stdout == "receipt_verified\n"
    # modules loaded by each of these processes were within the declared closure
    checked = (w["work"] / "closure.log").read_text().split()
    assert checked == ["verify", "score", "verify", "readout"]


def test_the_readout_tables_hold_the_registered_games(lifecycle):
    (path,) = (output(lifecycle["first"]) / readouts.READOUTS).glob("*/tables.json")
    tables = json.loads(path.read_bytes())["tables"]
    held = {name: rows[0]["games"] for name, rows in tables.items()}
    assert held.pop("each_week") == 59
    assert held == {
        "v5_verified_as_served": 189,
        "without_listed_games": 441,
        "without_neutral_site": 436,
        "neutral_site_only": 9,
    }


def test_two_independent_runs_store_identical_result_and_readout_bytes(lifecycle):
    first, second = (
        {
            p.relative_to(output(w)).as_posix(): p.read_bytes()
            for p in output(w).rglob("*")
            if p.is_file()
        }
        for w in (lifecycle["first"], lifecycle["second"])
    )
    # journal directories are named by a random attempt id
    stable = {k for k in first if "/journal/" not in k}
    assert stable == {k for k in second if "/journal/" not in k}
    # beyond the journal, only retrieval records, the claim and the appended ledger
    # entry carry times or nonces
    records = ("/retrievals/", "/started.json", "/000014.json")
    differ = {k for k in stable if first[k] != second[k]}
    assert differ and all(any(r in k for r in records) for k in differ)
    for name in (*execution.RESULT_FILES, "scoring.json", "tables.json"):
        assert any(k.endswith(name) for k in stable - differ), name
    assert any("/readouts/register/" in k for k in stable - differ)


# ------------------------------------------------------------------ the command output
def test_the_commands_print_only_stage_names_and_hashes(lifecycle):
    for run in (r for runs in lifecycle["runs"] for r in runs):
        assert run.stderr == ""
        lines = run.stdout.splitlines()
        assert lines and all(STAGE_LINE.fullmatch(line) for line in lines)


def test_a_second_scoring_is_refused_without_a_read(lifecycle, tmp_path):
    w = copy_world(lifecycle["first"], tmp_path / "again")
    (w["work"] / "lake.log").unlink()
    run = rehearsal.run_command(w, "score")
    assert run.returncode == 1 and "RepeatEvaluationError" in run.stderr
    assert run.stdout == "" and lake_reads(w) == [] and looks(w) == 14


@pytest.mark.parametrize(
    "path",
    [
        "repo/scripts/research/phase_f_readouts.py",
        "repo/contracts/teams.py",
        "forecasts/game_forecasts.parquet",
    ],
)
def test_a_changed_bound_file_refuses_the_command_without_a_read(
    lifecycle, tmp_path, path
):
    w = copy_world(lifecycle["declared"], tmp_path / "tampered")
    target = w["work"] / path
    target.write_bytes(target.read_bytes() + b"\n")
    rehearsal.commit_all(w["repo"])
    records = output(w) / execution.ROOT / "retrievals"
    declared = sorted(records.iterdir())  # the nine pin reads of the declaration
    run = rehearsal.run_command(w, "score")
    assert run.returncode == 1 and run.stderr.startswith("refused: DeclarationError")
    assert run.stdout == "" and lake_reads(w) == [] and looks(w) == 13
    assert sorted(records.iterdir()) == declared and len(declared) == 18


# ------------------------------------------------------------------ planted scenarios
@pytest.mark.parametrize("scenario", sorted(rehearsal.SCENARIOS))
def test_scoring_each_scenario_yields_its_planted_result(tmp_path, scenario, capsys):
    w = rehearsal.build_public_world(tmp_path, scenario)
    lake = rehearsal.SyntheticPins(w["lake"])
    path, registration = w["declaration_path"], w["registration"]
    execution.declare(
        w["sources"],
        lake,
        path,
        authorization=machinery.DECLARE_AUTHORIZATION_TEXT,
        registration=registration,
    )
    rehearsal.commit_all(w["repo"])
    execution.score(
        path,
        w["sources"],
        lake,
        authorization=machinery.AUTHORIZATION_TEXT,
        registration=registration,
    )
    decisions = json.loads((result_dir(w) / "decisions.json").read_bytes())
    label, eligible, b_passes = rehearsal.SCENARIOS[scenario]
    assert decisions["scientific_confirmation"]["label"] == label
    assert decisions["adoption_eligibility"]["blend"]["eligible"] is eligible
    assert decisions["probability"]["b_passes"] is b_passes
    cleared = decisions["adoption_eligibility"]["control_clears_by_target"]
    assert all(cleared.values()) is (scenario == "blend_blocked_by_control")
    assert looks(w) == 14
    captured = capsys.readouterr()
    assert captured.out + captured.err == ""
