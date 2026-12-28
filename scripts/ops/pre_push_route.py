"""Choose the Make targets `make pre-push` runs for a pushed `A..B` range.

Prints the targets on stdout and the reasons on stderr. CI stays comprehensive;
this only matches the local checks to the changed paths. Unknown paths get the
full `check`.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import PurePosixPath

ISOLATED_RESEARCH = (
    "scripts/research/",
    "tests/research/",
    "tests/ratings_lab/",
    "src/cks_picks_cfb/ratings_lab/",
    "conf/research/offseason_2027/",
)
DOCUMENTATION = ("docs/", "session_logs/", ".agent/", ".codex/")
DOCUMENT_SUFFIXES = {".md", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"}
WEB_E2E_TRIGGERS = (
    "web/",
    "contracts/teams.ts",
    "contracts/schema.ts",
    "contracts/projection_sets.json",
    "Makefile",
    ".github/workflows/ci.yml",
)
# Order in which Make receives the targets: cheap first, browser tests last.
ORDER = (
    "check-quick",
    "repo-tests",
    "check",
    "docs-check",
    "web-checks",
    "noon-test",
    "docs-code-tests",
    "web-e2e",
)


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def resolve_range(spec: str) -> tuple[str, str]:
    base, separator, head = spec.partition("..")
    if not (separator and base and head) or head.startswith("."):
        raise SystemExit(f"pre-push route: range must be A..B, got {spec!r}")
    commits = []
    for name in (base, head):
        try:
            commit = git("rev-parse", "--verify", "--quiet", f"{name}^{{commit}}")
        except subprocess.CalledProcessError:
            raise SystemExit(
                f"pre-push route: {name!r} is not a commit in this clone (fetch first?)"
            ) from None
        commits.append(commit.decode().strip())
    return commits[0], commits[1]


def changed_paths(base: str, head: str) -> list[tuple[str, str]]:
    """(status, path) pairs; a rename is a delete plus an add."""
    fields = git("diff", "--name-status", "--no-renames", "-z", base, head).split(b"\0")
    return [
        (status.decode(), path.decode(errors="surrogateescape"))
        for status, path in zip(fields[0::2], fields[1::2])
    ]


def grep(revisions: tuple[str, str], patterns: list[str], *options: str) -> bool | str:
    """`git grep` over both ends of the range; False when nothing matches."""
    command = ["git", "grep", "-F", *options]
    for pattern in patterns:
        command += ["-e", pattern]
    result = subprocess.run(
        [*command, *revisions, "--", ".", ":!*.md", *_research_exclusions(options)],
        capture_output=True,
        text=True,
    )
    if result.returncode > 1:
        raise SystemExit(f"pre-push route: git grep failed: {result.stderr.strip()}")
    return result.stdout if result.returncode == 0 else False


def _research_exclusions(options: tuple[str, ...]) -> list[str]:
    # A reference search (-w) looks only outside the research folders and docs.
    if "-w" not in options:
        return []
    return [f":!{p}" for p in (*ISOLATED_RESEARCH, *DOCUMENTATION)]


def is_document(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in DOCUMENT_SUFFIXES


def route(path: str) -> list[str]:
    """Targets for one path, before the hash-pin and reference modifiers."""
    if path.startswith("web/"):
        return ["web-checks"]
    if path.startswith("ops/noon-dispatch/"):
        return ["noon-test"]
    if path.startswith(ISOLATED_RESEARCH):
        return []
    if path == "mkdocs.yml" or (
        is_document(path) and (path.startswith(DOCUMENTATION) or "/" not in path)
    ):
        return ["docs-check"]
    if path.startswith("docs/"):
        return ["check", "docs-code-tests"]
    return ["check"]


def select(base: str, head: str) -> tuple[list[str], list[str]]:
    targets = {"check-quick", "repo-tests"}
    notes: list[str] = []
    old_document_hashes: dict[str, str] = {}

    for status, path in changed_paths(base, head):
        added = route(path)
        targets.update(added)
        if "check" in added:
            notes.append(f"full check: {path}")
        if path.startswith(WEB_E2E_TRIGGERS):
            targets.add("web-e2e")
        if path.startswith(ISOLATED_RESEARCH):
            notes.append(
                f"research path {path}: no local tests here; the implementer's "
                "recorded tests are required"
            )
        if is_document(path) and status != "A":
            digest = hashlib.sha256(git("show", f"{base}:{path}")).hexdigest()
            old_document_hashes[digest] = path
        if path.startswith("scripts/research/") and path.endswith(".py"):
            module = PurePosixPath(path)
            name = module.parent.name if module.stem == "__init__" else module.stem
            if grep((base, head), [name], "-w", "-q") is not False:
                targets.add("check")
                notes.append(f"full check: {path} is referenced outside research")

    if old_document_hashes:
        found = grep((base, head), list(old_document_hashes), "-h", "-o")
        for digest in sorted(set((found or "").split())):
            targets.add("check")
            notes.append(f"full check: {old_document_hashes[digest]} is hash-pinned")

    if "check" in targets:
        targets.discard("repo-tests")  # `check` runs the whole suite
    return [t for t in ORDER if t in targets], notes


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: pre_push_route.py A..B")
    targets, notes = select(*resolve_range(sys.argv[1]))
    for note in notes:
        print(f"pre-push: {note}", file=sys.stderr)
    print(f"pre-push: running {' '.join(targets)}", file=sys.stderr)
    print(" ".join(targets))


if __name__ == "__main__":
    main()
