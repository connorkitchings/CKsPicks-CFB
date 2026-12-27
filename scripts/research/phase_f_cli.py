"""Phase F command: declare, score once, verify, read out (amendment 25).

    uv run python scripts/ops/run_scoped.py --scope lake-read -- \\
        uv run python -m scripts.research.phase_f_cli declare|score ...
    uv run python scripts/ops/run_scoped.py --scope offline -- \\
        uv run python -m scripts.research.phase_f_cli verify|readout ...

The process must have been started by `run_scoped.py`: the scope is checked before any
project code is imported, and it disables `.env` loading. `declare` and `score` need the
`lake-read` scope and their exact authorization text; `verify` and `readout` retrieve
nothing, and `readout` writes the descriptive tables of a completed run. The command
prints stage names and hashes only, never a score or a result.

This module is the one whose import closure the declaration binds, so every module a
scoring run uses is imported at the top.
"""

# ruff: noqa: E402
from __future__ import annotations

import os
import sys

from cks_picks_cfb.ops.credential_scope import SCOPE_ENV_VAR, enforce_credential_scope


def require_scope() -> None:
    """Exit 2 unless this process was started under a credential scope."""
    if os.environ.get(SCOPE_ENV_VAR) is None:
        print(
            "refused: unscoped process; start it with scripts/ops/run_scoped.py",
            file=sys.stderr,
        )
        sys.exit(2)
    enforce_credential_scope()


# Before the project imports below. Importing the module (as the closure check does)
# is not running the command, so it is not refused; `main` checks again.
if __name__ == "__main__":
    require_scope()

import argparse
import json
from contextlib import suppress
from pathlib import Path

from cks_picks_cfb.ratings_lab.artifacts import sha256
from scripts.research import phase_f_execution as execution
from scripts.research import phase_f_machinery as machinery
from scripts.research import phase_f_readouts as readouts

REPO = Path(__file__).resolve().parents[2]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[0], allow_abbrev=False
    )
    sub = parser.add_subparsers(dest="command", required=True)
    frozen = ("lab-root", "forecast-dir", "inputs-dir")
    for name, flags in (
        ("declare", (*frozen, "output", "bucket-var", "authorization")),
        ("score", (*frozen, "declaration", "bucket-var", "authorization")),
        ("verify", (*frozen, "declaration")),
        ("readout", ("lab-root", "declaration")),
    ):
        command = sub.add_parser(name, allow_abbrev=False)
        for flag in flags:
            command.add_argument(f"--{flag}", required=True)
    return parser


def _emit(stage: str, digest: str | None) -> None:
    # a closed output pipe must never fail a claimed attempt
    with suppress(OSError, ValueError):  # a closed pipe or a closed stream
        print(f"{stage} {digest}" if digest else stage, flush=True)


def _verify(declaration_path: str, sources) -> None:
    """A completed run's stored files against its receipt; before that, the declaration
    a scoring run would use."""
    raw = Path(declaration_path).read_bytes()
    rid = machinery.run_id(json.loads(raw))
    if (sources.storage.output.root / execution.ROOT / rid / "scoring.json").exists():
        receipt = execution.verify_receipt(sources.storage, rid)
        if receipt["declaration_sha256"] != sha256(raw):
            raise machinery.PhaseFError("the declaration differs from the one scored")
        _emit("receipt_verified", None)
    else:
        machinery.verify_declaration(declaration_path, sources)
        _emit("declaration_verified", sha256(raw))


def main(argv: list[str] | None = None) -> int:
    require_scope()
    args = _parser().parse_args(argv)
    try:
        if args.command == "readout":
            storage = readouts.lab_storage(args.lab_root)
            readouts.run(args.declaration, REPO, storage, emit=_emit)
            return 0
        sources = execution.lab_sources(
            REPO, args.lab_root, args.forecast_dir, args.inputs_dir
        )
        if args.command == "verify":
            _verify(args.declaration, sources)
            return 0
        reader = execution.LakeReader(args.bucket_var)
        if args.command == "declare":
            execution.declare(
                sources,
                reader,
                args.output,
                authorization=args.authorization,
                emit=_emit,
            )
        else:
            execution.score(
                args.declaration,
                sources,
                reader,
                authorization=args.authorization,
                emit=_emit,
            )
    except execution.AttemptError as error:
        print(f"failed: {error}", file=sys.stderr)
        return 1
    except Exception as error:  # everything else refused before any retrieval
        print(f"refused: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
