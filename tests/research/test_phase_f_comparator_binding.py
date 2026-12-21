"""Amendment 24: the Markdown clause, the yaml mirror and the declaration hashes agree."""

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
    parsed = yaml.safe_load((REPO / machinery.PROTOCOL_YAML_PATH).read_bytes())
    parsed.pop("phase_f_comparator")
    assert _canonical(parsed) == PRE_AMENDMENT_YAML_CANONICAL_SHA256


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
