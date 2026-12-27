"""What a Phase F declaration binds about the code that will score.

The closure is every repository file loaded or opened by importing the command module in a
fresh interpreter (so data the import reads, such as `contracts/teams.py`, is bound), with
each file's SHA-256, plus the installed version of every distribution
that import loads, the Python version and the CPU architecture. The numeric self-check
hashes `evaluate()` on a fixed synthetic case.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
from collections.abc import Mapping
from importlib import metadata
from pathlib import Path

import numpy as np
import pandas as pd

#: Top-level packages that must load from the bound repository and nowhere else.
REPO_PACKAGES = ("scripts", "cks_picks_cfb")
_LIST_MODULES = (
    "import importlib, json, os, sys\n"
    "opened = set()\n"
    "def hook(event, args):\n"
    "    if event == 'open' and isinstance(args[0], (str, bytes, os.PathLike)):\n"
    "        opened.add(os.path.abspath(os.fsdecode(args[0])))\n"
    "sys.addaudithook(hook)\n"
    "importlib.import_module(sys.argv[1])\n"
    "modules = {n: getattr(m, '__file__', None) for n, m in list(sys.modules.items())}\n"
    "print()\n"
    "print(json.dumps([modules, sorted(opened)]))\n"
)


class BindingError(RuntimeError):
    """The code or environment cannot be bound, or differs from what was bound."""


def _repo_path(filename: str, root: Path) -> str | None:
    """The file's path relative to `root`; None for installed or outside files."""
    path = Path(filename).resolve()
    for prefix in (sys.prefix, sys.base_prefix):
        if path.is_relative_to(Path(prefix).resolve()):
            return None
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else None


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def import_closure(command_module: str, repo_root: str | Path) -> dict:
    """`{"code": {command_module, files}, "dependencies": {...}}` for one module."""
    root = Path(repo_root).resolve()
    env = {
        k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TMPDIR") if k in os.environ
    }
    env |= {
        "PYTHONPATH": os.pathsep.join((str(root / "src"), str(root))),
        # no credential may load while importing, whatever the caller's environment
        "PYTHON_DOTENV_DISABLED": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    run = subprocess.run(
        [sys.executable, "-c", _LIST_MODULES, command_module],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
    )
    if run.returncode:
        last = run.stderr.strip().splitlines()[-1:]
        raise BindingError(f"cannot import {command_module}: {' '.join(last)}")
    modules, opened = json.loads(run.stdout.splitlines()[-1])
    providers = metadata.packages_distributions()
    files, distributions = {}, {}
    for name, filename in modules.items():
        top = name.partition(".")[0]
        relative = _repo_path(filename, root) if filename else None
        if relative:
            files[relative] = _file_sha256(root / relative)
        elif filename and top in REPO_PACKAGES:
            raise BindingError(f"{name} loaded from outside the repository")
        else:
            for dist in providers.get(top, ()):
                distributions[dist] = metadata.version(dist)
    for filename in opened:
        relative = _repo_path(filename, root)
        if not relative or relative.endswith(".pyc") or not (root / relative).is_file():
            continue
        if Path(relative).name.startswith(".env"):
            raise BindingError(f"importing {command_module} opens {relative}")
        files[relative] = _file_sha256(root / relative)
    if not files:
        raise BindingError(f"{command_module} loaded no repository file")
    return {
        "code": {
            "command_module": command_module,
            "files": dict(sorted(files.items())),
        },
        "dependencies": {
            "python": platform.python_version(),
            "machine": platform.machine(),
            "distributions": dict(sorted(distributions.items())),
        },
    }


def require_loaded_in_closure(
    files: Mapping[str, str],
    repo_root: str | Path,
    code_root: str | Path | None = None,
) -> None:
    """Refuse if this process holds a repository module that was not declared, or any
    `REPO_PACKAGES` module (this one included) loaded from outside `code_root`, the
    checkout that runs; it is `repo_root` except in a synthetic rehearsal."""
    root = Path(repo_root).resolve()
    code = Path(code_root or repo_root).resolve()
    if _repo_path(__file__, code) is None:
        raise BindingError(f"{__name__} is loaded from outside {code}")
    loaded, foreign = set(), []
    for name, module in list(sys.modules.items()):
        if not (filename := getattr(module, "__file__", None)):
            continue
        if name.partition(".")[0] in REPO_PACKAGES and not _repo_path(filename, code):
            foreign.append(name)
        loaded.add(_repo_path(filename, root))
    if foreign:
        raise BindingError(f"modules loaded from outside {code}: {sorted(foreign)}")
    if extra := sorted(loaded - set(files) - {None}):
        raise BindingError(f"loaded files are outside the declared closure: {extra}")


# ------------------------------------------------------------------ numeric self-check
def _rounded(value):
    if isinstance(value, float):
        return float(f"{value:.12g}")
    if isinstance(value, dict):
        return {k: _rounded(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_rounded(v) for v in value]
    return value


def numeric_self_check() -> str:
    """SHA-256 of `evaluate()` on a fixed synthetic case, to 12 significant digits."""
    from scripts.research import phase_f_machinery as machinery

    weeks, per_week = tuple(range(7, 16)), 10
    n = per_week * len(weeks)
    rng = np.random.default_rng(0)
    home, away = rng.integers(14, 42, n), rng.integers(7, 35, n)
    games = pd.DataFrame(
        {
            "season": 2026,
            "week": np.repeat(weeks, per_week),
            "game_id": np.arange(n),
            "population": "fbs_fbs",
            "g": 3.0,
            "v5_sigma": 17.9,
            "sigma_b": 17.0,
        }
    )
    for name in ("v5", "blend", "stack", machinery.CONTROL):
        games[f"{name}_margin"] = home - away + rng.normal(0, 9, n)
        games[f"{name}_total"] = home + away + rng.normal(0, 9, n)
    games["win_prob_b"] = rng.uniform(0.05, 0.95, n)
    games["win_prob_v5"] = rng.uniform(0.05, 0.95, n)
    outcomes = pd.DataFrame(
        {
            "season": 2026,
            "game_id": games.game_id,
            "home_points": home,
            "away_points": away,
        }
    )
    declaration = {
        "teams_frame": [
            {
                "game_id": i,
                "week": int(games.week[i]),
                "home_id": i % 25,
                "away_id": 100 + i % 25,
                "home_team": f"H{i % 25}",
                "away_team": f"A{i % 25}",
                "neutral_site": False,
            }
            for i in range(n)
        ]
    }
    result = machinery.evaluate(
        machinery.PhaseFSpec(verified_weeks=weeks, early_week_max=None),
        games,
        outcomes,
        declaration,
        registration=machinery.Registration(weeks, (per_week,) * len(weeks)),
    )
    plain = json.loads(json.dumps(result, default=float))
    text = json.dumps(_rounded(plain), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()
