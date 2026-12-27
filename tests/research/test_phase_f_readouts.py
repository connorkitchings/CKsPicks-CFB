"""The amendment 25 descriptive readouts (contract section 3.6).

Synthetic scores only. The population uses the registered weekly counts, neutral-site
counts and listed game ids, so the real table definitions run unchanged; only the
served-equality evidence is synthetic, injected through `Registration`.
"""

from __future__ import annotations

import dataclasses
import io
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab.artifacts import sha256
from scripts.research import e2_feasibility as e2
from scripts.research import phase_f_cli as cli
from scripts.research import phase_f_execution as execution
from scripts.research import phase_f_machinery as machinery
from scripts.research import phase_f_readouts as readouts
from scripts.research import phase_f_rehearsal as rehearsal

WEEKS = machinery.POPULATION_WEEKS_2026
COUNTS = machinery.POPULATION_GAMES_PER_WEEK_2026
LISTED = (401871053, 401871054, 401871067, 401871068)
EVIDENCE = ("evidence/gate.json", "evidence/audit.json")
RUN = "phase-f-" + "ab" * 6
RESULTS = f"{execution.ROOT}/{RUN}"
MODELS = ("stack", "blend", machinery.CONTROL)


def synthetic_population() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """(forecasts, outcomes, team frame) of 445 invented games."""
    rng = np.random.default_rng(7)
    week = np.repeat(WEEKS, COUNTS)
    n = len(week)
    ids = 900_000 + np.arange(n)
    ids[: len(LISTED)] = LISTED
    neutral = np.zeros(n, dtype=bool)
    for w, count in ((9, 2), (10, 1), (14, 5), (15, 1)):
        neutral[np.flatnonzero(week == w)[:count]] = True
    home, away = rng.integers(14, 42, n), rng.integers(7, 35, n)
    games = pd.DataFrame(
        {
            "season": 2026,
            "week": week,
            "game_id": ids,
            "population": "fbs_fbs",
            "g": 3.0,
            "v5_sigma": 17.9,
            "sigma_b": 17.0,
        }
    )
    for name in ("v5", *MODELS):
        games[f"{name}_margin"] = home - away + rng.normal(0, 9, n)
        games[f"{name}_total"] = home + away + rng.normal(0, 9, n)
    games["win_prob_b"] = rng.uniform(0.05, 0.95, n)
    games["win_prob_v5"] = rng.uniform(0.05, 0.95, n)
    outcomes = pd.DataFrame(
        {"season": 2026, "game_id": ids, "home_points": home, "away_points": away}
    )
    teams = pd.DataFrame(
        {
            "game_id": ids,
            "week": week,
            "home_id": np.arange(n) % 25,
            "away_id": 100 + np.arange(n) % 25,
            "home_team": [f"H{i % 25}" for i in range(n)],
            "away_team": [f"A{i % 25}" for i in range(n)],
            "neutral_site": neutral,
        }
    )
    return games, outcomes, teams


def gate_evidence(games: pd.DataFrame, failing: int = 4) -> bytes:
    """Every Week 7 and 8 game, the first `failing` of them not passing: 111 pass."""
    rows = games[games.week.isin((7, 8))]
    return json.dumps(
        {
            "games": [
                {"game_id": int(g), "week": int(w), "pass": i >= failing}
                for i, (g, w) in enumerate(zip(rows.game_id, rows.week, strict=True))
            ]
        }
    ).encode()


def write_world(
    root: Path, *, gate_failing: int = 4, edit_decisions=None, receipt: bool = True
) -> dict:
    """A committed repository (declaration and evidence) and a lab holding the bundle of
    one completed synthetic run."""
    games, outcomes, teams = synthetic_population()
    repo, lab = root / "repo", root / "lab"
    (repo / "evidence").mkdir(parents=True)
    (lab / "output").mkdir(parents=True)
    evidence = []
    for path, data in zip(
        EVIDENCE, (gate_evidence(games, gate_failing), b"{}"), strict=True
    ):
        (repo / path).write_bytes(data)
        evidence.append((path, sha256(data)))
    declaration = repo / "declaration.json"
    declaration.write_bytes(
        json.dumps(
            {
                "forecast_sha256": "ab" * 32,
                "readouts": machinery.READOUT_DEFINITIONS,
            }
        ).encode()
    )
    rehearsal.git(repo, "init", "-q")
    rehearsal.commit_all(repo)

    registration = dataclasses.replace(
        machinery.REGISTERED, served_equality_evidence=tuple(evidence)
    )
    decisions, sample = machinery.decide(
        registration.spec,
        games,
        outcomes,
        {"teams_frame": teams.to_dict("records")},
        registration=registration,
    )
    if edit_decisions:
        edit_decisions(decisions)
    scored = sample.frame.merge(
        teams[["game_id", "home_id", "away_id", "neutral_site"]],
        on="game_id",
        how="left",
        validate="1:1",
    )
    storage = readouts.lab_storage(lab)
    files = {
        "decisions.json": execution._json(decisions),
        "scored_games.parquet": e2.parquet_bytes(scored),
        "sensitivity.json": b"{}",
    }
    for name, data in files.items():
        storage.write(key=f"{RESULTS}/{name}", data=data)
    if receipt:
        storage.write(
            key=f"{RESULTS}/scoring.json",
            data=execution._json(
                {
                    "schema": execution.RECEIPT_SCHEMA,
                    "run_id": RUN,
                    "commit": "c" * 40,
                    "look_count": 14,
                    "declaration_sha256": sha256(declaration.read_bytes()),
                    "spec": registration.spec.to_dict(),
                    "files": {n: sha256(d) for n, d in files.items()},
                }
            ),
        )
    return {
        "repo": repo,
        "declaration": declaration,
        "storage": storage,
        "out": lab / "output",
        "registration": registration,
        "scored": scored,
    }


def run(w, **changes):
    return readouts.run(
        w["declaration"],
        w["repo"],
        w["storage"],
        registration=w["registration"],
        **changes,
    )


def snapshot(w) -> dict[str, bytes]:
    return {
        p.relative_to(w["out"]).as_posix(): p.read_bytes()
        for p in w["out"].rglob("*")
        if p.is_file()
    }


def assert_refused(w, match: str):
    before = snapshot(w)
    with pytest.raises(machinery.PhaseFError, match=match):
        run(w)
    assert snapshot(w) == before


@pytest.fixture(scope="module")
def done(tmp_path_factory):
    """One readout of one synthetic run; read-only for the tests that share it."""
    w = write_world(tmp_path_factory.mktemp("readout"))
    before = snapshot(w)
    emitted = []
    out = run(w, emit=lambda stage, digest: emitted.append((stage, digest)))
    base = w["out"] / readouts.READOUTS / out["readout_id"]
    return {
        **w,
        "before": before,
        "result": out,
        "emitted": emitted,
        "base": base,
        "tables": json.loads((base / "tables.json").read_bytes())["tables"],
    }


# ------------------------------------------------------------------ tables
@pytest.mark.parametrize(
    "table,games,blocks",
    [
        ("v5_verified_as_served", 189, 4),
        ("without_listed_games", 441, 9),
        ("without_neutral_site", 436, 8),
        ("neutral_site_only", 9, 4),
    ],
)
def test_each_subset_table_holds_its_registered_games(done, table, games, blocks):
    rows = done["tables"][table]
    assert [(r["model"], r["target"]) for r in rows] == [
        (m, t) for m in MODELS for t in ("margin", "total")
    ]
    assert {(r["games"], r["blocks"]) for r in rows} == {(games, blocks)}


def test_each_week_is_listed_without_an_interval(done):
    rows = done["tables"]["each_week"]
    assert len(rows) == 9 * 6
    assert {(r["week"], r["games"]) for r in rows} == set(
        zip(WEEKS, COUNTS, strict=True)
    )
    assert all(r["blocks"] == 1 and r["ci95"] is None for r in rows)


def test_a_subset_row_is_the_mean_over_exactly_its_games(done):
    games = done["scored"]
    games = games[~games.game_id.isin(LISTED)]
    actual = (games.home_points + games.away_points).to_numpy(float)
    v5 = np.abs(games.v5_total.to_numpy() - actual)
    blend = np.abs(games.blend_total.to_numpy() - actual)
    row = next(
        r
        for r in done["tables"]["without_listed_games"]
        if (r["model"], r["target"]) == ("blend", "total")
    )
    assert (row["v5_mae"], row["model_mae"]) == (v5.mean(), blend.mean())
    assert row["mean_gain"] == (v5 - blend).mean()
    assert row["ci95"][0] < row["mean_gain"] < row["ci95"][1]


def test_only_the_neutral_table_is_rounded_and_it_has_no_interval(done):
    for row in done["tables"]["neutral_site_only"]:
        assert row["ci95"] is None
        for key in ("v5_mae", "model_mae", "mean_gain"):
            assert row[key] == round(row[key], 1)
    assert all(r["ci95"] for r in done["tables"]["without_neutral_site"])


# ------------------------------------------------------------------ record
def test_the_receipt_and_register_record_inputs_outputs_and_command(done):
    raw = (done["base"] / "receipt.json").read_bytes()
    receipt = json.loads(raw)
    tables = (done["base"] / "tables.json").read_bytes()
    assert receipt["outputs"]["tables.json"]["sha256"] == sha256(tables)
    assert receipt["inputs"]["declaration_sha256"] == sha256(
        done["declaration"].read_bytes()
    )
    assert set(receipt["inputs"]["result_files"]) == set(execution.RESULT_FILES)
    assert len(receipt["anchors_reproduced"]) == 6
    assert len(receipt["code_commit"]) == 40
    assert "readout --declaration" in receipt["command"]
    assert "after the registered look (ledger look 14)" in receipt["statement"]
    entry = json.loads((done["out"] / readouts.REGISTER / "000001.json").read_bytes())
    assert entry["receipt_sha256"] == sha256(raw)
    assert (entry["sequence"], entry["previous_entry_sha256"]) == (1, None)
    assert all(d is None or len(d) == 64 for _, d in done["emitted"])


def test_it_writes_only_readout_objects_and_no_ledger_entry(done):
    added = set(snapshot(done)) - set(done["before"])
    assert added and all(k.startswith(f"{readouts.READOUTS}/") for k in added)
    assert not (done["out"] / "ratings-lab/v1/ledger").exists()


def test_a_second_run_reproduces_the_bytes_and_adds_nothing(done):
    before = snapshot(done)
    assert run(done) == done["result"]
    assert snapshot(done) == before


def test_a_stored_output_that_differs_is_refused(tmp_path):
    w = write_world(tmp_path)
    out = run(w)
    target = w["out"] / readouts.READOUTS / out["readout_id"] / "tables.json"
    target.write_bytes(target.read_bytes() + b" ")
    assert_refused(w, "tables.json differs")


def test_a_second_readout_chains_in_the_register(tmp_path):
    w = write_world(tmp_path)
    run(w)
    rehearsal.commit_all(w["repo"])
    run(w)
    register = w["out"] / readouts.REGISTER
    first = (register / "000001.json").read_bytes()
    second = json.loads((register / "000002.json").read_bytes())
    assert second["previous_entry_sha256"] == sha256(first)


# ------------------------------------------------------------------ refusals
@pytest.mark.parametrize("name", execution.RESULT_FILES)
def test_a_changed_result_file_is_refused(tmp_path, name):
    w = write_world(tmp_path)
    target = w["out"] / RESULTS / name
    target.write_bytes(target.read_bytes() + b" ")
    assert_refused(w, f"{name} does not match")


def test_a_run_without_a_receipt_is_refused(tmp_path):
    assert_refused(write_world(tmp_path, receipt=False), "FileNotFoundError")


@pytest.mark.parametrize("path", EVIDENCE)
def test_changed_served_equality_evidence_is_refused(tmp_path, path):
    w = write_world(tmp_path)
    (w["repo"] / path).write_bytes(b"[]")
    rehearsal.commit_all(w["repo"])
    assert_refused(w, "registered SHA-256")


def test_a_declaration_other_than_the_scored_one_is_refused(tmp_path):
    w = write_world(tmp_path)
    w["declaration"].write_bytes(w["declaration"].read_bytes() + b"\n")
    rehearsal.commit_all(w["repo"])
    assert_refused(w, "differs from the one scored")


def test_tables_other_than_the_declared_ones_are_refused(tmp_path, monkeypatch):
    w = write_world(tmp_path)
    monkeypatch.setattr(
        machinery, "READOUT_DEFINITIONS", machinery.READOUT_DEFINITIONS[:-1]
    )
    assert_refused(w, "declared tables differ")


def test_an_uncommitted_tree_is_refused(tmp_path):
    w = write_world(tmp_path)
    (w["repo"] / "stray").write_text("x")
    assert_refused(w, "not clean")


@pytest.mark.parametrize(
    "path",
    [
        ("hypotheses", "stack_margin", "gain"),
        ("hypotheses", "blend_total", "se"),
        ("hypotheses", "blend_pa_v5_margin", "p"),
        ("gates", "blend_pa_v5_total", "pooled_mae", "v5"),
        ("hypotheses", "stack_total", "ci95", 0),
    ],
)
def test_a_registered_statistic_that_does_not_reproduce_is_refused(tmp_path, path):
    def nudge(decisions):
        node = decisions
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = float(np.nextafter(node[path[-1]], np.inf))

    w = write_world(tmp_path, edit_decisions=nudge)
    assert_refused(w, "is not reproduced")


def test_a_gate_set_other_than_the_111_registered_games_is_refused(tmp_path):
    assert_refused(write_world(tmp_path, gate_failing=5), "gate games differ")


def test_a_library_failure_carries_no_message(tmp_path, monkeypatch):
    def leak(*_args, **_kwargs):
        raise ValueError("SCORE-VALUE-99173")

    w = write_world(tmp_path)
    monkeypatch.setattr(readouts, "build_tables", leak)
    with pytest.raises(machinery.PhaseFError) as failure:
        run(w)
    assert str(failure.value) == "readout failed: ValueError"


def test_the_committed_gate_evidence_gives_the_111_games():
    """Outcome-free committed evidence; only the count is compared."""
    path, digest = machinery.REGISTERED.served_equality_evidence[0]
    raw = machinery._registered_file(rehearsal.REPO, path, digest)
    passing = [
        g["game_id"]
        for g in json.loads(raw)["games"]
        if g["pass"] and g["week"] in readouts.SERVED_GATE_WEEKS
    ]
    assert len(set(passing)) == readouts.SERVED_GATE_GAMES


# ------------------------------------------------------------------ against a real run
def test_the_bundle_a_scoring_run_stores_reproduces(tmp_path):
    w = rehearsal.build_world(tmp_path)
    path = rehearsal.commit_declaration(w)
    source = w["declaration"]["outcome_source"]
    execution.score(
        path,
        w["sources"],
        rehearsal.SyntheticPins(
            {
                source["finals_uri"]: w["finals"],
                source["schedule_uri"]: w["schedule"],
            }
        ),
        authorization=machinery.AUTHORIZATION_TEXT,
        registration=w["registration"],
    )
    receipt, files, _ = readouts.load_bundle(
        w["sources"].storage, machinery.run_id(w["declaration"])
    )
    frame = pd.read_parquet(io.BytesIO(files["scored_games.parquet"]))
    decisions = json.loads(files["decisions.json"])
    assert len(readouts.reproduce(frame, decisions, receipt["spec"])) == 6


# ------------------------------------------------------------------ command
def test_the_readout_command_takes_the_declaration_and_lab_only(
    tmp_path, monkeypatch, capsys
):
    seen = {}

    def fake_run(declaration, repo, storage, *, emit):
        seen.update(declaration=declaration, repo=repo, out=storage.output.root)
        emit("readout_tables", "a" * 64)

    (tmp_path / "output").mkdir()
    monkeypatch.setattr(cli, "require_scope", lambda: None)
    monkeypatch.setattr(readouts, "run", fake_run)
    argv = ["readout", "--declaration", "d", "--lab-root", str(tmp_path)]
    assert cli.main(argv) == 0
    assert seen == {"declaration": "d", "repo": cli.REPO, "out": tmp_path / "output"}
    assert capsys.readouterr().out == f"readout_tables {'a' * 64}\n"
    with pytest.raises(SystemExit):
        cli.main([*argv, "--forecast-dir", "f"])
