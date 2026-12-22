#!/usr/bin/env python3
"""Run a command with a least-privilege credential environment.

Usage: ``python scripts/ops/run_scoped.py --scope archive-read -- python scripts/ops/preserve_serving_exports.py --verify-only``

The scoped environment is built here and handed to ``os.execve``, so it exists before
the child interpreter starts and before any project import can call ``load_dotenv``.
Only variable NAMES are printed.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))

from cks_picks_cfb.ops.credential_scope import SCOPES, build_scoped_env  # noqa: E402


def find_dotenv_upward(start: Path) -> Path | None:
    """First ``.env`` at or above ``start`` (a worktree reaches the main checkout's)."""
    for directory in (start, *start.parents):
        candidate = directory / ".env"
        if candidate.is_file():
            return candidate
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scope", required=True, choices=sorted(SCOPES))
    parser.add_argument(
        "--dotenv", type=Path, help="Defaults to the nearest .env above the repo root."
    )
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("missing command after --")

    dotenv_path = args.dotenv or find_dotenv_upward(REPO_ROOT)
    if dotenv_path is not None and not dotenv_path.is_file():
        parser.error(f"--dotenv file not found: {dotenv_path}")
    env = build_scoped_env(args.scope, dotenv_path, os.environ)
    print(
        f"scope={args.scope} dotenv={'yes' if dotenv_path else 'none'} "
        f"keys={','.join(sorted(env))}",
        file=sys.stderr,
    )
    try:
        os.execvpe(command[0], command, env)
    except OSError as exc:
        print(f"cannot exec {command[0]!r}: {exc.strerror}", file=sys.stderr)
        return 127


if __name__ == "__main__":
    sys.exit(main())
