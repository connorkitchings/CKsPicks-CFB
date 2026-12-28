"""Operator checks around the one Phase F declaration (Decision E).

`before` runs ahead of `phase_f_cli declare`, `after` ahead of committing its output.
Both read the laboratory and the checkout, read no pin and write nothing. They add only
what the Phase F code does not check; everything else is the existing functions.
"""

# ruff: noqa: E402
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO))  # for `scripts`, when run by path

from cks_picks_cfb.ratings_lab import ledger
from cks_picks_cfb.ratings_lab.artifacts import sha256
from scripts.research import phase_f_execution as execution
from scripts.research import phase_f_fits as fits
from scripts.research import phase_f_machinery as machinery
from scripts.research import phase_f_teams_frame as teams_frame


class CheckError(RuntimeError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CheckError(message)


def _names(directory: Path) -> list[str]:
    """A directory's entries, hidden files (`.DS_Store`) aside; [] if it is absent."""
    if not directory.exists():
        return []
    return sorted(p.name for p in directory.iterdir() if not p.name.startswith("."))


def _ledger_files(sources, protocol_id: str, looks: int) -> None:
    """The chain reader stops at the first missing number, so look at the directory."""
    directory = sources.storage.output.root / Path(ledger._key(protocol_id, 1)).parent
    expected = [f"{n:06d}.json" for n in range(1, looks + 1)]
    _require(
        _names(directory) == expected,
        f"the ledger folder does not hold exactly entries 1 to {looks}",
    )


def before(sources, registration=machinery.REGISTERED) -> list[str]:
    """No earlier attempt, every check `declare` derives from, and the nine pins."""
    machinery.require_clean_tree(sources.repo_root)
    phase_f = sources.storage.output.root / execution.ROOT
    # a refused `declare` leaves the lock; anything else is an earlier attempt
    _require(
        set(_names(phase_f)) <= {"lock"},
        f"the Phase F folder holds earlier records: {_names(phase_f)}",
    )
    # private, and used so that none of its checks is copied here; reads no pin
    fields, _, _ = machinery._derive(sources, registration)
    _ledger_files(sources, fields["ledger"]["protocol_id"], registration.prior_looks)
    pins = fields["schedule_pins"]
    return [
        f"commit {machinery._git(sources.repo_root, 'rev-parse', 'HEAD').decode().strip()}",
        f"ledger_head {fields['ledger']['last_look_sha256']}",
        *(
            f"pin {w} {pins[str(w)]['uri']} {pins[str(w)]['sha256']}"
            for w in teams_frame.WEEKS
        ),
    ]


def _records(sources, declaration: dict, declaration_sha: str) -> None:
    """One retrieval per declared pin, all successful, in the one journalled attempt."""
    base = sources.storage.output.root / execution.ROOT
    _require(
        _names(base) == ["journal", "lock", "retrievals"],
        f"the Phase F folder holds {_names(base)}",
    )
    attempts = _names(base / "journal")
    _require(len(attempts) == 1, "the journal does not hold exactly one attempt")
    attempt = attempts[0]
    _require(
        _names(base / "journal" / attempt) == ["01-declaration_written.json"],
        "the journal holds another stage than declaration_written",
    )
    written = json.loads(
        (base / "journal" / attempt / "01-declaration_written.json").read_bytes()
    )
    _require(
        written["attempt"] == attempt and written["sha256"] == declaration_sha,
        "the journal does not record this declaration file",
    )
    expected = [
        f"{n:06d}-{kind}.json"
        for n in range(1, len(teams_frame.WEEKS) + 1)
        for kind in ("intent", "receipt")
    ]
    _require(
        _names(base / "retrievals") == expected,
        "there is not exactly one intent and one receipt per pin",
    )
    for number, week in enumerate(teams_frame.WEEKS, start=1):
        pin = declaration["schedule_pins"][str(week)]
        intent, receipt = (
            json.loads((base / "retrievals" / f"{number:06d}-{kind}.json").read_bytes())
            for kind in ("intent", "receipt")
        )
        same = {"number": number, "attempt": attempt, "uri": pin["uri"]}
        _require(
            same.items() <= intent.items()
            and intent["expected_sha256"] == pin["sha256"],
            f"retrieval {number} intent does not match the Week {week} pin",
        )
        _require(
            same.items() <= receipt.items()
            and receipt["status"] == "ok"
            and receipt["observed_sha256"] == pin["sha256"]
            and receipt["size"] > 0,
            f"retrieval {number} receipt does not show the Week {week} pin read",
        )


def after(sources, declaration_path, registration=machinery.REGISTERED) -> str:
    """The declaration file and its records; returns the file's SHA-256."""
    raw = Path(declaration_path).read_bytes()
    declaration = json.loads(raw)
    machinery.check_declaration(declaration, sources, registration=registration)
    # `check_declaration` ignores extra team columns, which could carry a score
    rows = machinery.frame_records(machinery.declared_teams(declaration))
    _require(
        fits.canonical_bytes(declaration["teams_frame"]) == fits.canonical_bytes(rows),
        "the team rows hold more than the identity fields, or other types",
    )
    _ledger_files(
        sources, declaration["ledger"]["protocol_id"], registration.prior_looks
    )
    _records(sources, declaration, sha256(raw))
    return sha256(raw)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("before", "after"))
    for flag in ("--lab-root", "--forecast-dir", "--inputs-dir"):
        parser.add_argument(flag, required=True)
    parser.add_argument("--declaration", help="for `after`")
    args = parser.parse_args(argv)
    if (args.command == "after") != bool(args.declaration):
        parser.error("--declaration goes with `after` only")
    try:
        sources = execution.lab_sources(
            REPO, args.lab_root, args.forecast_dir, args.inputs_dir
        )
        if args.command == "before":
            print("\n".join(before(sources)))
        else:
            print(f"records_reconciled {after(sources, args.declaration)}")
    except Exception as error:
        print(f"refused: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
