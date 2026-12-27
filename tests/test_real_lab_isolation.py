"""Routine tests never reach a real ratings laboratory (see ``tests/real_lab.py``).

The laboratory here is a fake with no permissions: any stat, listing or read of its
contents raises ``PermissionError``.
"""

from __future__ import annotations

import os
import re
import runpy
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

import pytest

TESTS = Path(__file__).resolve().parent
REPO = TESTS.parent
RUNS = "output/ratings-lab/v1/runs"
# What each gate probes for.
GATE_FILES = (
    f"{RUNS}/e2-look13-scoring-ecf6be53c35c/scoring.json",
    f"{RUNS}/e2-feasibility-synthetic-supplement-summary-5b4440cb9f5b/summary.json",
    "output/regular-season-benchmark-2026-11-15/predictions_operational_v5.parquet",
    "output/step3-2026-11-15/predictions_preseason_prior_only.parquet",
    "output/probabilistic-probes-2026-11-29/probe_report.json",
    "output/epa-r-reference/2021-week5/epa_sequences_expected.csv",
    "output/epa-r-reference/2021-postseason/epa_sequences_expected.csv",
    "output/epa-r-reference/2026-week5/epa_sequences_expected.csv",
)
# One gated test from each file that can reach a laboratory.
GATED = {
    "ratings_lab/test_phase_e_rehearsal.py": (
        "test_the_real_canonical_lab_ledger_and_declaration_are_protected"
    ),
    "research/test_historical_scorecard_readout.py": (
        "test_real_lab_reproduces_every_anchor"
    ),
    "research/test_e2_look13.py": (
        "test_power_disclosure_quotes_the_corrected_fixed_fold_figures"
    ),
    "ratings_lab/test_scoring_probe_parity.py": (
        "test_p6_matches_recorded_report_and_corrected_mde"
    ),
    "test_epa_sequence.py": "test_end_to_end_matches_cfbfastr_on_2021_week5",
}


@pytest.fixture
def fake_home(tmp_path):
    lab = tmp_path / "home" / "cfb_ratings_lab_v6"
    for relative in GATE_FILES:
        (lab / relative).parent.mkdir(parents=True, exist_ok=True)
        (lab / relative).write_text("{}")
    lab.chmod(0o000)
    yield lab.parent
    lab.chmod(0o700)


def environment(home: Path, **extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k != "CKS_REAL_LAB_TESTS"}
    env.update(HOME=str(home), PYTHONPATH=f"{REPO / 'src'}{os.pathsep}{REPO}")
    env["CFB_LAB_LOCAL_ROOT"] = str(home / "cfb_ratings_lab_v6")
    env.update(extra)
    return env


def test_a_laboratory_path_alone_opens_nothing(fake_home, tmp_path):
    report = tmp_path / "report.xml"

    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider"]
        + [f"--junitxml={report}"]
        + [f"tests/{name}" for name in GATED],
        cwd=REPO,
        env=environment(fake_home),
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stdout[-4000:]
    cases = list(ElementTree.parse(report).iter("testcase"))
    skips = {
        case.get("name"): case.find("skipped").get("message")
        for case in cases
        if case.find("skipped") is not None
    }
    assert set(GATED.values()) <= set(skips), skips
    assert all("CKS_REAL_LAB_TESTS" in reason for reason in skips.values()), skips
    assert len(cases) > len(skips)  # the ungated tests ran


def test_without_the_opt_in_the_test_process_cannot_name_a_laboratory(tmp_path):
    names = ["CFB_LAB_LOCAL_ROOT", "CFB_MODEL_DATA_ROOT"] + [
        f"CFB_R2_LAB_{source}{name}"
        for source in ("", "SOURCE_")
        for name in ("BUCKET", "ACCOUNT_ID", "ACCESS_KEY", "SECRET_KEY", "ENDPOINT")
    ]
    code = (
        "import tests.conftest, os, pathlib\n"
        f"print(pathlib.Path.home()); print([os.environ[n] for n in {names!r}])"
    )

    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO,
        env=environment(tmp_path, **dict.fromkeys(names, "real")),
        capture_output=True,
        text=True,
        check=True,
    )

    home, values = result.stdout.splitlines()
    assert Path(home) != tmp_path
    assert values == str([""] * len(names))


@pytest.mark.parametrize(
    ("flag", "root", "expected"),
    [
        (None, "/lab", None),
        ("1", None, None),
        ("1", "", None),
        ("true", "/lab", None),
        ("1", "/lab", Path("/lab")),
    ],
)
def test_the_gate_needs_both_the_flag_and_the_path(monkeypatch, flag, root, expected):
    for name, value in (("CKS_REAL_LAB_TESTS", flag), ("CFB_LAB_LOCAL_ROOT", root)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)

    assert runpy.run_path(str(TESTS / "real_lab.py"))["ROOT"] == expected


def test_no_test_names_a_real_laboratory():
    forbidden = re.compile(
        r"/Users/[\w.-]+/cfb_ratings"
        r"|Path\.home\(\)\s*/\s*[\"']cfb_ratings"
        r"|[\"'](~|\$HOME)/cfb_ratings"
    )

    offenders = [
        f"{path.relative_to(REPO)}: {match.group()}"
        for path in sorted(TESTS.rglob("*.py"))
        for match in forbidden.finditer(path.read_text())
    ]

    assert offenders == []
