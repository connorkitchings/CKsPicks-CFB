"""No new or touched Phase F file may hardcode a user-specific path."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = [
    *sorted((ROOT / "scripts/research").glob("phase_f_*.py")),
    *sorted((ROOT / "tests/research").glob("test_phase_f_*.py")),
]


def test_phase_f_files_hardcode_no_user_paths():
    marker = "/" + "Users" + "/"
    offenders = [p.name for p in FILES if marker in p.read_text()]
    assert offenders == []
