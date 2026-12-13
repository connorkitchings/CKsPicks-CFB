"""EPA migration parity: a ``resume_v1`` release against its ``resume_v2`` rebuild."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest

from cks_picks_cfb.season.projection_common import measurement_identity
from scripts.pipeline.check_epa_parity import compare_epa_release, main
from scripts.pipeline.check_release_parity import load_candidate
from tests.season_fixtures import build_season

BASE_FAILURE = "measurement outputs differ from the active release's"
RECORDED_FAILURE = (
    "candidate run manifest identities.measurement does not match "
    "its revision and outputs"
)
PUBLICATION_FAILURE = (
    "candidate matchup_data_publications measurement_manifest_sha256 "
    "does not match its revision and outputs"
)


def _run(output: Path) -> tuple[dict, dict, Path]:
    """The prepared tables, run manifest and directory of the one run under ``output``."""
    path = next(output.rglob("run-manifest.json"))
    return load_candidate(path.parent), json.loads(path.read_bytes()), path.parent


@pytest.fixture(scope="module")
def releases(tmp_path_factory):
    """Real prepares of one season: base revision, then the derived EPA revision."""
    base_dir = tmp_path_factory.mktemp("base")
    candidate_dir = tmp_path_factory.mktemp("candidate")
    build_season(base_dir, projection_set="resume_v1")
    build_season(candidate_dir)
    base, base_manifest, _ = _run(base_dir)
    candidate, manifest, run_dir = _run(candidate_dir)
    assert base_manifest["release_id"] != manifest["release_id"]
    return {
        "base": base,
        "candidate": candidate,
        "base_revision_sha": base_manifest["revision_manifest_sha256"],
        "candidate_revision_sha": hashlib.sha256(
            (run_dir / "revision-manifest.json").read_bytes()
        ).hexdigest(),
        "recorded_identity": manifest["identities"]["measurement"],
        "output_shas": {k: r["sha256"] for k, r in manifest["output_refs"].items()},
    }


def _compare(releases, *, candidate=None, **overrides):
    keys = (
        "base_revision_sha",
        "candidate_revision_sha",
        "recorded_identity",
        "output_shas",
    )
    arguments = {key: releases[key] for key in keys} | overrides
    return compare_epa_release(
        releases["base"], candidate or releases["candidate"], **arguments
    )


def test_epa_rebuild_of_the_same_season_passes(releases):
    """Both sides of the measurement identity hold for a real prepare."""
    assert releases["candidate_revision_sha"] != releases["base_revision_sha"]

    report = _compare(releases)

    assert report["failures"] == []
    assert report["passed"]
    assert all(report["ppa_rows_removed"].values())
    assert report["new_rows"]["team_game_epa"] > 0
    assert report["rows_compared"]["predictions"] > 0


def _change_prediction(tables):
    tables["predictions"][0]["predicted_spread"] += 1e-6


def _change_measure(tables):
    next(r for r in tables["team_season_stats"] if r["value"] is not None)["value"] += (
        1.0
    )


def _drop_rating(tables):
    tables["v5_rating_snapshots"].pop()


def _restore_ppa_columns(tables):
    tables["team_game_stats"][0]["off_epa_n"] = 3


def _change_success(tables):
    tables["team_game_stats"][0]["off_success_n"] += 1


def _empty_snapshots(tables):
    tables["team_epa_snapshots"] = []


def _miscount_publication(tables):
    counts = tables["matchup_data_publications"][0]["row_counts"]
    counts[next(iter(counts))] += 1


@pytest.mark.parametrize(
    ("fault", "message"),
    [
        (_change_prediction, "predictions .*predicted_spread"),
        (_change_measure, "team_season_stats .*value"),
        (_drop_rating, "v5_rating_snapshots .*missing"),
        (_restore_ppa_columns, "EPA columns are not NULL"),
        (_change_success, "team_game_stats .*off_success_n"),
        (_empty_snapshots, "team_epa_snapshots: candidate has no rows"),
        (_miscount_publication, "row_counts differ"),
    ],
)
def test_unexpected_difference_fails(releases, fault, message):
    candidate = copy.deepcopy(releases["candidate"])
    fault(candidate)

    report = _compare(releases, candidate=candidate)

    assert not report["passed"]
    assert any(re.search(message, f) for f in report["failures"])


def test_ppa_row_left_in_the_candidate_fails(releases):
    candidate = copy.deepcopy(releases["candidate"])
    ppa = next(
        r
        for r in releases["base"]["team_season_stats"]
        if r["metric"] == "ppa_per_play"
    )
    candidate["team_season_stats"].append(ppa)

    report = _compare(releases, candidate=candidate)

    assert "team_season_stats: candidate carries 1 PPA rows" in report["failures"]


def test_changed_measurement_outputs_fail(releases):
    shas = {**releases["output_shas"], "measurements": "0" * 64}

    report = _compare(releases, output_shas=shas)

    assert not report["passed"]
    assert BASE_FAILURE in report["failures"]


def test_wrong_recorded_identity_fails_only_the_candidate_side(releases):
    report = _compare(releases, recorded_identity="0" * 64)

    assert report["failures"] == [RECORDED_FAILURE]
    assert not report["passed"]


def test_wrong_publication_identity_fails(releases):
    candidate = copy.deepcopy(releases["candidate"])
    candidate["matchup_data_publications"][0]["measurement_manifest_sha256"] = "0" * 64

    report = _compare(releases, candidate=candidate)

    assert report["failures"] == [PUBLICATION_FAILURE]
    assert not report["passed"]


def test_edited_revision_manifest_fails_before_connecting(
    tmp_path, monkeypatch, capsys
):
    revision = json.dumps({"derived_from": {"sha256": "a" * 64}}).encode()
    run_manifest = {
        "identity": {"revision_manifest_sha256": hashlib.sha256(revision).hexdigest()},
        "identities": {"measurement": "b" * 64},
        "output_refs": {},
    }
    (tmp_path / "revision-manifest.json").write_bytes(revision)
    (tmp_path / "run-manifest.json").write_text(json.dumps(run_manifest))
    connections = []

    def refuse(url):
        connections.append(url)
        raise ConnectionRefusedError

    monkeypatch.setattr(psycopg, "connect", refuse)
    monkeypatch.setenv("DATABASE_URL", "postgresql://unused")
    argv = ["--candidate-dir", str(tmp_path), "--report", str(tmp_path / "r.json")]
    # Control: the intact files get as far as the database.
    with pytest.raises(ConnectionRefusedError):
        main(argv)
    connections.clear()
    (tmp_path / "revision-manifest.json").write_bytes(revision + b"\n")

    assert main(argv) == 2

    assert connections == []
    assert "does not match the run manifest" in capsys.readouterr().out


def test_a_non_epa_candidate_is_refused(releases):
    report = _compare(releases, candidate=releases["base"])

    assert not report["passed"]
    assert "candidate is not exactly resume_v2" in report["failures"][0]


class _FakePreview:
    """A read-only Preview database holding ``{release_id: (status, sha, tables)}``."""

    def __init__(self, releases: dict):
        self.releases, self._rows, self.description = releases, [], []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return self

    def execute(self, query, params=()):
        text = query if isinstance(query, str) else query.as_string(None)
        if "FROM season_releases" in text:
            release_id = (
                params[0]
                if params
                else next(k for k, v in self.releases.items() if v[0] == "active")
            )
            found = self.releases.get(release_id)
            if found is None:
                self._rows = []
            elif text.startswith("SELECT revision_manifest_sha256"):
                self._rows = [(found[1],)]
            else:
                self._rows = [(release_id, list(found[2]))]
        else:
            rows = self.releases[params[0]][2][
                re.search(r'"season_release_(\w+)"', text)[1]
            ]
            names = sorted({name for row in rows for name in row})
            self.description = [SimpleNamespace(name=name) for name in names]
            self._rows = [tuple(row.get(name) for name in names) for row in rows]
        return self

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows


@pytest.fixture
def after_first_candidate(releases, tmp_path, monkeypatch):
    """The first EPA candidate is active, the PPA release retained; a second is prepared."""
    base_sha = releases["base_revision_sha"]
    revision = json.dumps({"derived_from": {"sha256": base_sha}}).encode()
    revision_sha = hashlib.sha256(revision).hexdigest()
    identity = measurement_identity(
        revision_sha=revision_sha, output_shas=releases["output_shas"]
    )
    candidate = copy.deepcopy(releases["candidate"])
    for row in candidate["matchup_data_publications"]:
        row["measurement_manifest_sha256"] = identity
    run_manifest = {
        "identity": {"revision_manifest_sha256": revision_sha},
        "identities": {"measurement": identity},
        "output_refs": {n: {"sha256": s} for n, s in releases["output_shas"].items()},
    }
    (tmp_path / "revision-manifest.json").write_bytes(revision)
    (tmp_path / "run-manifest.json").write_text(json.dumps(run_manifest))
    (tmp_path / "serving-projections.json").write_text(json.dumps(candidate))
    database = _FakePreview(
        {
            "ppa": ("superseded", base_sha, releases["base"]),
            "other": ("superseded", "0" * 64, releases["base"]),
            "epa": ("active", "1" * 64, releases["candidate"]),
        }
    )
    monkeypatch.setattr(psycopg, "connect", lambda url: database)
    monkeypatch.setenv("DATABASE_URL", "postgresql://unused")
    report = tmp_path / "report.json"

    def run(*extra: str) -> tuple[int, list[str]]:
        argv = ["--candidate-dir", str(tmp_path), "--report", str(report), *extra]
        code = main(argv)
        return code, json.loads(report.read_text())["failures"]

    return run


def test_retained_base_release_is_compared_by_id(after_first_candidate):
    assert after_first_candidate("--base-release-id", "ppa") == (0, [])


def test_default_base_is_the_active_release(after_first_candidate):
    code, failures = after_first_candidate()

    assert code == 1
    assert failures[0].startswith("active release was not built from")
    assert any("active release is not exactly resume_v1" in f for f in failures)


def test_base_release_from_another_manifest_fails(after_first_candidate):
    code, failures = after_first_candidate("--base-release-id", "other")

    assert code == 1
    assert failures == [
        "release other was not built from the candidate's derived_from manifest"
    ]


def test_unknown_base_release_fails(after_first_candidate):
    with pytest.raises(SystemExit, match="no Preview release missing"):
        after_first_candidate("--base-release-id", "missing")
