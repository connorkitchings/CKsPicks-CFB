"""Amendments 24 and 25: the Markdown clauses, yaml mirrors and pinned hashes agree."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest
import yaml

from scripts.research import phase_f_machinery as machinery
from scripts.research import phase_f_rehearsal as rehearsal

REPO = Path(__file__).resolve().parents[2]
#: Canonical hash of the whole parsed protocol.yaml before amendment 24 was added.
PRE_AMENDMENT_YAML_CANONICAL_SHA256 = (
    "e0dcda91a02f7bfd0d754aeb6f464336c0e6ce1855b56a8a2614e71e272fad2a"
)
MD_PREFIX = (45578, "33e40767e34581c9c07748f2a178b5b259ae8810ada0c23de67a8aa264449ae4")
YAML_PREFIX = (
    10822,
    "3a0592039da2150d0022b0e599e04b92ff4478600d9cd0e86e4e15c573bba1ee",
)
A25_CLAUSE_SHA256 = "5a5ae9e8e8e080eb10692251de3cbaa5796df9627c4d6e0c6f5312a8b7bfdb63"
#: Appended bytes: the blank line through the clause end marker, and the yaml block.
A25_SECTION = (
    18156,
    "65d910a23b2101a36c3c7dc31af02e93e3b14f0afca3c4b23371d5388dea6ff8",
)
A25_YAML = (1543, "0e11ea78a825fd66b75ac604e9cd51927af7359f8b6255ce261656f4b877ca37")
A25_BLOCK = {
    "amendment": 25,
    "rule_id": "frozen_point_in_time_v5_column",
    "evidence_class": "point_in_time_historical_not_prospective",
    "comparator": "operational_v5_at_the_weeks_registered_pre_week_cutoff",
    "served_parity": "descriptive_audit_not_a_gate",
    "served_equality": {"demonstrated_games": 189, "unverified_games": 256},
    "as_served_evaluation_amendment_24": "registered_blocked_unchanged",
    "independent_second_test": "none",
    "forecast_manifest_sha256": (
        "090f2df2d2f731178d67b8e434a42654da07b8b6bd666a6fa2687e4bb299f684"
    ),
    "game_forecasts_sha256": (
        "5f9fc3f627aff60b537e50497a80eaee185164436c00469c90a322a6708a2f72"
    ),
    "team_forecasts_sha256": (
        "a14b4e58770491dfc50789d029ead751d7b7432c8fa4f2462eb4f225a20bcb02"
    ),
    "population_games": 445,
    "results_produced": 1,
    "recovery": {
        "automatic": False,
        "maximum": 1,
        "requires": [
            "nothing_computed_exposed_or_used",
            "nothing_scientific_changed",
            "owner_authorization",
            "independent_review",
            "reviewed_code_change",
        ],
        "uncertainty": "consumes_the_attempt",
        "records": "preserved_never_deleted_replaced_or_renumbered",
        "ledger": "next_cumulative_look_count",
    },
    "clause_sha256": A25_CLAUSE_SHA256,
    "mirror": "docs/plans/2026-11-12/02-offseason-research-protocol.md#amendment-25",
}


class _UniqueKeyLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        keys = [self.construct_object(k, deep=True) for k, _ in node.value]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate YAML key")
        return super().construct_mapping(node, deep)


def _protocol_yaml():
    data = (REPO / machinery.PROTOCOL_YAML_PATH).read_bytes()
    return yaml.load(data, _UniqueKeyLoader)


def _canonical(data) -> str:
    text = json.dumps(data, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def _scaffold(tmp_path: Path) -> Path:
    rehearsal.write_protocol_scaffold(tmp_path)
    return tmp_path


def test_real_yaml_block_matches_the_markdown_clause():
    binding = machinery.comparator_binding(REPO)
    assert binding["comparator_clause_sha256"] == (
        machinery.EXPECTED_COMPARATOR_CLAUSE_SHA256
    )
    assert binding["protocol_md_sha256"] == machinery.EXPECTED_PROTOCOL_MD_SHA256


def test_real_yaml_hash_matches_the_registered_pin():
    data = (REPO / machinery.PROTOCOL_YAML_PATH).read_bytes()
    assert machinery.sha256(data) == machinery.EXPECTED_PROTOCOL_YAML_SHA256


def test_amendment_24_changes_no_threshold():
    parsed = _protocol_yaml()
    parsed.pop("phase_f_comparator")
    parsed.pop("phase_f_equal_information")
    assert _canonical(parsed) == PRE_AMENDMENT_YAML_CANONICAL_SHA256


def test_duplicate_yaml_keys_are_rejected():
    with pytest.raises(ValueError, match="duplicate"):
        yaml.load("a: {b: 1, b: 2}", _UniqueKeyLoader)


@pytest.mark.parametrize(
    "path, prefix, added",
    [
        (machinery.PROTOCOL_MD_PATH, MD_PREFIX, A25_SECTION),
        (machinery.PROTOCOL_YAML_PATH, YAML_PREFIX, A25_YAML),
    ],
)
def test_amendment_25_is_a_pure_append_with_registered_bytes(path, prefix, added):
    data = (REPO / path).read_bytes()
    end = prefix[0] + added[0]
    assert machinery.sha256(data[: prefix[0]]) == prefix[1]
    assert machinery.sha256(data[prefix[0] : end]) == added[1]


def test_amendment_25_clause_matches_the_yaml_mirror(monkeypatch):
    monkeypatch.setattr(machinery, "CLAUSE_START", "<!-- amendment-25-clause:start -->")
    monkeypatch.setattr(machinery, "CLAUSE_END", "<!-- amendment-25-clause:end -->")
    markdown = (REPO / machinery.PROTOCOL_MD_PATH).read_text()
    clause = machinery.comparator_clause_text(markdown)
    block = _protocol_yaml()["phase_f_equal_information"]
    assert machinery.sha256(clause.encode()) == A25_CLAUSE_SHA256
    assert block["clause_sha256"] == A25_CLAUSE_SHA256
    for key in (
        "forecast_manifest_sha256",
        "game_forecasts_sha256",
        "team_forecasts_sha256",
    ):
        assert block[key] in clause
    assert block["forecast_manifest_sha256"] == (
        machinery.EXPECTED_FORECAST_MANIFEST_SHA256
    )
    assert block["population_games"] == sum(machinery.POPULATION_GAMES_PER_WEEK_2026)


def test_amendment_25_block_is_exactly_as_registered():
    assert _protocol_yaml()["phase_f_equal_information"] == A25_BLOCK


def test_comparator_block_carries_the_registered_population():
    block = yaml.safe_load((REPO / machinery.PROTOCOL_YAML_PATH).read_bytes())[
        "phase_f_comparator"
    ]
    assert block["population_games"] == 445
    assert block["tier4_exceptions"] == "none"


def test_matching_scaffold_passes(tmp_path):
    assert machinery.comparator_binding(_scaffold(tmp_path))["protocol_md_sha256"]


def test_tampered_clause_refuses(tmp_path):
    root = _scaffold(tmp_path)
    path = root / machinery.PROTOCOL_MD_PATH
    path.write_text(path.read_text().replace("synthetic", "altered"))
    with pytest.raises(machinery.DeclarationError, match="differs from the Markdown"):
        machinery.comparator_binding(root)


def test_tampered_yaml_hash_refuses(tmp_path):
    root = _scaffold(tmp_path)
    path = root / machinery.PROTOCOL_YAML_PATH
    path.write_text(re.sub(r"[0-9a-f]{64}", "0" * 64, path.read_text()))
    with pytest.raises(machinery.DeclarationError, match="differs from the Markdown"):
        machinery.comparator_binding(root)


def test_duplicate_clause_markers_refuse(tmp_path):
    root = _scaffold(tmp_path)
    path = root / machinery.PROTOCOL_MD_PATH
    path.write_text(path.read_text() * 2)
    with pytest.raises(machinery.DeclarationError, match="not unique"):
        machinery.comparator_binding(root)


def test_prose_outside_the_clause_changes_the_file_hash_not_the_clause(tmp_path):
    root = _scaffold(tmp_path)
    before = machinery.comparator_binding(root)
    path = root / machinery.PROTOCOL_MD_PATH
    path.write_text(path.read_text() + "\nlater prose\n")
    after = machinery.comparator_binding(root)
    assert after["comparator_clause_sha256"] == before["comparator_clause_sha256"]
    assert after["protocol_md_sha256"] != before["protocol_md_sha256"]
