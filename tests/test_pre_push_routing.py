"""Pushes of `dev` through the real hook, Makefile and router.

A temporary repository pushes to a bare `origin`. Stand-ins for `uv`, `npm`,
`node` and `gh` record what they were asked to run.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ROUTER = "scripts/ops/pre_push_route.py"

STAND_IN = """#!{python}
import json, os, subprocess, sys
name, args = os.path.basename(sys.argv[0]), sys.argv[1:]
if name == "uv" and args[:3] == ["run", "python", "{router}"]:
    os.execv(sys.executable, [sys.executable, *args[2:]])
line = " ".join([name, *args])
if os.environ.get("CFB_UI_TEST_MODE"):
    line += " [fixtures]"
with open(os.environ["STAND_IN_LOG"], "a") as log:
    log.write(json.dumps(line) + "\\n")
if name == "gh":
    status = args[args.index("--status") + 1]
    print(int(status == os.environ.get("STAND_IN_WEEKLY")))
scratch = os.environ.get("STAND_IN_SCRATCH_REPO")
if scratch and name == "uv" and "pytest" in args:
    # Some real tests build a repository of their own like this.
    subprocess.run(["git", "init", "-q", scratch], check=True)
    for command in (
        ["config", "user.name", "scratch"],
        ["config", "user.email", "scratch@example.com"],
        ["commit", "-qm", "scratch", "--allow-empty"],
    ):
        subprocess.run(["git", *command], cwd=scratch, check=True)
fail = os.environ.get("STAND_IN_FAIL")
sys.exit(1 if fail and fail in line else 0)
"""

# One recognisable command per Make target.
MARKERS = {
    "check-quick": "uv run ruff check .",
    "repo-tests": "tests/test_repository_boundaries.py",
    "py-tests": "uv run pytest tests -q -n 4",
    "docs-check": "uv run mkdocs build --strict",
    "web-checks": "npm --prefix web run lint",
    "noon-test": "node --experimental-strip-types --test",
    "docs-code-tests": "uv run pytest -q docs",
    "web-e2e": "npm --prefix web run test:ui",
}
BASE = {"check-quick", "repo-tests"}
FULL = {"check-quick", "py-tests", "docs-check", "web-checks", "noon-test"}

SEED = {
    "README.md": "readme\n",
    "docs/guide.md": "guide\n",
    "docs/protocol.md": "registered protocol\n",
    "scripts/research/lonely.py": "x = 1\n",
    "scripts/research/shared_probe.py": "x = 1\n",
    "src/cks_picks_cfb/core.py": "import shared_probe\n",
    "ops/noon-dispatch/src/index.ts": "export {}\n",
    "web/page.tsx": "export {}\n",
}


class Repo:
    def __init__(self, tmp_path: Path):
        self.work = tmp_path / "work"
        self.origin = tmp_path / "origin.git"
        self.log = tmp_path / "commands.log"
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        for name in ("uv", "npm", "node", "gh"):
            stand_in = bin_dir / name
            stand_in.write_text(STAND_IN.format(python=sys.executable, router=ROUTER))
            stand_in.chmod(0o755)
        # GIT_* and MAKE* leak in when the real hook runs this suite.
        self.env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("GIT_", "MAKE", "MFLAGS", "CFB_"))
            and key != "PRE_PUSH_RANGE"
        }
        self.env.update(
            HOME=str(tmp_path),
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            STAND_IN_LOG=str(self.log),
        )

        self.git("init", "--bare", "-q", str(self.origin), cwd=tmp_path)
        self.git("init", "-q", "-b", "dev", str(self.work), cwd=tmp_path)
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@example.com")
        self.git("remote", "add", "origin", str(self.origin))
        for source in ("Makefile", ".githooks/pre-push", ROUTER):
            (self.work / source).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / source, self.work / source)
        pin = hashlib.sha256(SEED["docs/protocol.md"].encode()).hexdigest()
        for path, text in {**SEED, "conf/pins.json": f'"{pin}"\n'}.items():
            self.write(path, text)
        (self.work / "web/node_modules").mkdir()
        (self.work / ".gitignore").write_text("web/node_modules\n__pycache__\n")
        self.commit()
        self.git("push", "-q", "origin", "dev")
        self.git("config", "core.hooksPath", ".githooks")

    def git(self, *args: str, cwd: Path | None = None) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=cwd or self.work,
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def write(self, path: str, text: str = "changed\n") -> None:
        target = self.work / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def commit(self) -> None:
        self.git("add", "-A")
        self.git("commit", "-qm", "change")

    def push(
        self, fail: str = "", weekly: str = ""
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "push", "origin", "dev"],
            cwd=self.work,
            env={**self.env, "STAND_IN_FAIL": fail, "STAND_IN_WEEKLY": weekly},
            capture_output=True,
            text=True,
        )

    def commands(self) -> list[str]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def pushed(self) -> bool:
        return self.git("rev-parse", "dev", cwd=self.origin) == self.git(
            "rev-parse", "HEAD"
        )

    def ran(self) -> set[str]:
        """Targets that ran, asserting that none ran twice."""
        commands = self.commands()
        counts = {
            target: sum(marker in command for command in commands)
            for target, marker in MARKERS.items()
        }
        assert max(counts.values()) <= 1, counts
        return {target for target, count in counts.items() if count}


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo(tmp_path)


def assert_pushed(repo: Repo, expected: set[str]) -> None:
    result = repo.push()
    assert result.returncode == 0, result.stderr
    assert repo.pushed()
    assert repo.ran() == expected


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        (["docs/guide.md", "session_logs/a.md", "mkdocs.yml"], BASE | {"docs-check"}),
        ([".agent/a.md", "docs/a.png", "NOTES.md"], BASE | {"docs-check"}),
        (
            [
                "scripts/research/lonely.py",
                "tests/research/test_a.py",
                "tests/ratings_lab/test_a.py",
                "src/cks_picks_cfb/ratings_lab/a.py",
                "conf/research/offseason_2027/a.json",
            ],
            BASE,
        ),
        (["ops/noon-dispatch/README.md"], BASE | {"noon-test"}),
        (["web/README.md"], BASE | {"web-checks", "web-e2e"}),
        (["src/cks_picks_cfb/core.py"], FULL),
        (["pyproject.toml"], FULL),
        (["somewhere/new.thing"], FULL),
        (["contracts/README.md"], FULL),
        (["contracts/teams.ts"], FULL | {"web-e2e"}),
        ([".github/workflows/ci.yml"], FULL | {"web-e2e"}),
        (["scripts/research/shared_probe.py"], FULL),
        (["docs/plans/check.py"], FULL | {"docs-code-tests"}),
        (["docs/evidence.json"], FULL | {"docs-code-tests"}),
        (["docs/protocol.md"], FULL),
        (
            ["docs/guide.md", "web/page.tsx", "ops/noon-dispatch/src/index.ts"],
            BASE | {"docs-check", "web-checks", "noon-test", "web-e2e"},
        ),
        (
            ["src/cks_picks_cfb/core.py", "web/page.tsx", "docs/guide.md"],
            FULL | {"web-e2e"},
        ),
    ],
)
def test_route_runs_the_selected_checks(
    repo: Repo, paths: list[str], expected: set[str]
):
    for path in paths:
        repo.write(path)
    repo.commit()
    assert_pushed(repo, expected)


@pytest.mark.parametrize(
    ("source", "destination", "expected"),
    [
        ("web/page.tsx", "docs/page.md", {"docs-check", "web-checks", "web-e2e"}),
        ("docs/guide.md", "ops/noon-dispatch/guide.md", {"docs-check", "noon-test"}),
    ],
)
def test_rename_routes_both_paths(
    repo: Repo, source: str, destination: str, expected: set[str]
):
    (repo.work / destination).parent.mkdir(parents=True, exist_ok=True)
    repo.git("mv", source, destination)
    repo.commit()
    assert_pushed(repo, BASE | expected)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("web/page.tsx", BASE | {"web-checks", "web-e2e"}),
        ("docs/protocol.md", FULL),
        ("src/cks_picks_cfb/core.py", FULL),
    ],
)
def test_delete_is_routed(repo: Repo, path: str, expected: set[str]):
    repo.git("rm", "-q", path)
    repo.commit()
    assert_pushed(repo, expected)


def test_web_checks_run_in_ci_order_before_the_fixture_build(repo: Repo):
    repo.write("web/page.tsx")
    repo.commit()
    assert repo.push().returncode == 0
    assert [c for c in repo.commands() if c.startswith("npm")] == [
        "npm --prefix web run lint",
        "npm --prefix web run build",
        "npm --prefix web run typecheck",
        "npm --prefix web run test:publication",
        "npm --prefix web run build [fixtures]",
        "npm --prefix web run test:ui",
    ]


@pytest.mark.parametrize(
    ("path", "failing"),
    [
        ("docs/guide.md", "ruff format"),
        ("docs/guide.md", "tests/test_repository_boundaries.py"),
        ("docs/guide.md", "mkdocs"),
        ("src/cks_picks_cfb/core.py", "pytest tests -q -n 4"),
        ("web/page.tsx", "run typecheck"),
        ("web/page.tsx", "run test:ui"),
        ("ops/noon-dispatch/src/index.ts", "node "),
        ("docs/plans/check.py", "pytest -q docs"),
    ],
)
def test_failing_check_leaves_origin_unchanged(repo: Repo, path: str, failing: str):
    repo.write(path)
    repo.commit()
    assert repo.push(fail=failing).returncode != 0
    assert not repo.pushed()
    assert any(failing in command for command in repo.commands())


@pytest.mark.parametrize(
    "bad_range", ["", "HEAD", "HEAD...HEAD", "..HEAD", "0" * 40 + "..HEAD"]
)
def test_unusable_range_fails_before_any_check(repo: Repo, bad_range: str):
    result = subprocess.run(
        ["make", "pre-push", f"PRE_PUSH_RANGE={bad_range}"],
        cwd=repo.work,
        env=repo.env,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "pre-push route:" in result.stderr
    assert repo.commands() == []


def test_range_without_changes_runs_the_base_checks(repo: Repo):
    subprocess.run(
        ["make", "pre-push", "PRE_PUSH_RANGE=HEAD..HEAD"],
        cwd=repo.work,
        env=repo.env,
        check=True,
        capture_output=True,
    )
    assert repo.ran() == BASE


def test_unfetched_remote_commit_fails_the_hook(repo: Repo):
    result = subprocess.run(
        [".githooks/pre-push", "origin"],
        input=f"refs/heads/dev {repo.git('rev-parse', 'HEAD')} "
        f"refs/heads/dev {'1' * 40}\n",
        cwd=repo.work,
        env=repo.env,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "fetch first" in result.stderr


def weekly_queries(repo: Repo) -> list[str]:
    queries = [c for c in repo.commands() if c.startswith("gh ")]
    assert all(c.count("--status") == 1 for c in queries)
    return [c.split("--status ")[1].split()[0] for c in queries]


@pytest.mark.parametrize(
    ("status", "queried"),
    [("queued", ["queued"]), ("in_progress", ["queued", "in_progress"])],
)
def test_active_weekly_update_stops_the_push(
    repo: Repo, status: str, queried: list[str]
):
    repo.write("docs/guide.md")
    repo.commit()
    result = repo.push(weekly=status)
    assert result.returncode != 0
    assert f"weekly season update is {status}" in result.stderr
    assert not repo.pushed()
    assert weekly_queries(repo) == queried
    assert repo.ran() == set()


@pytest.mark.parametrize("fail", ["", "gh "])
def test_push_proceeds_when_no_weekly_update_is_detected(repo: Repo, fail: str):
    repo.write("docs/guide.md")
    repo.commit()
    assert repo.push(fail=fail).returncode == 0
    assert repo.pushed()
    assert weekly_queries(repo) == ["queued", "in_progress"]


def test_linked_worktree_push_keeps_test_repositories_separate(
    repo: Repo, tmp_path: Path
):
    """Git exports GIT_DIR to hooks run from a linked worktree."""
    linked, scratch = tmp_path / "linked", tmp_path / "scratch"
    repo.git("worktree", "add", "-q", "-b", "side", str(linked))
    (linked / "docs/guide.md").write_text("changed\n")
    repo.git("commit", "-qam", "change", cwd=linked)

    def refs() -> dict[str, str]:
        listing = repo.git("for-each-ref", "--format=%(refname) %(objectname)")
        return dict(line.split() for line in listing.splitlines())

    config = repo.work / ".git/config"
    config_before, refs_before = config.read_bytes(), refs()

    result = subprocess.run(
        ["git", "push", "origin", "HEAD:dev"],
        cwd=linked,
        env={**repo.env, "STAND_IN_SCRATCH_REPO": str(scratch)},
        capture_output=True,
        text=True,
    )

    assert config.read_bytes() == config_before, result.stderr
    assert result.returncode == 0, result.stderr
    head = repo.git("rev-parse", "HEAD", cwd=linked)
    assert refs() == {**refs_before, "refs/remotes/origin/dev": head}
    assert repo.git("rev-parse", "dev", cwd=repo.origin) == head
    assert (scratch / ".git").is_dir()
    assert repo.git("log", "--format=%s", cwd=scratch) == "scratch"
    assert weekly_queries(repo) == ["queued", "in_progress"]
    assert repo.ran() == BASE | {"docs-check"}
