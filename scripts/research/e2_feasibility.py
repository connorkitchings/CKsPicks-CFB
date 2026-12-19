"""E2 feasibility runner: plumbing only (non-scoring, outcome-blind).

Contract: docs/plans/2026-12-19/e2-feasibility-contract.md (frozen, pinned by SHA-256).

    uv run python -m scripts.research.e2_feasibility measurements
    uv run python -m scripts.research.e2_feasibility reliability
    uv run python -m scripts.research.e2_feasibility history
    uv run python -m scripts.research.e2_feasibility derangements
    uv run python -m scripts.research.e2_feasibility fold-2022
    uv run python -m scripts.research.e2_feasibility verify-currency
    uv run python -m scripts.research.e2_feasibility summary

This module holds the environment, pins and preflight, the selective verified stage
reader, the four outcome-isolated loaders, the E2 export guard and allowlists, stage
publishing and the currency check. The command bodies are stubs; the scientific
computation lives in `cks_picks_cfb.ratings_lab.e2_*`.

Owner safeguard 1 (selective verified reader)
---------------------------------------------
`ResearchStorage.stage_at` reads and verifies EVERY child of a stage, so any helper
that calls it on the Phase D parent stage would read `outcomes.parquet`. Audit of the
reused loaders (verdict: does it read siblings eagerly?):

| Loader                                        | Eager sibling reads | Use here        |
|-----------------------------------------------|---------------------|-----------------|
| `ResearchStorage.stage_at`                    | YES (all children)  | never called    |
| `benchmarks.load_stage`                       | YES (stage_at)      | never called    |
| `benchmarks.stage_child`                      | no (one child), but |                 |
|                                               | needs a payload     | never called    |
|                                               | from `load_stage`   |                 |
| `phase_d_selection.load_history`              | YES (load_stage)    | replaced by     |
|                                               |                     | `load_history`  |
| `phase_e.load_context`                        | YES (outcomes,      | never called    |
|                                               | pairs, history)     |                 |
| `phase_d_selection._read`                     | no (one pinned      | replaced by     |
|                                               | file, hash + column | `_read_pinned`  |
|                                               | projection)         |                 |
| `repeatable_signals.read_mirrored`            | no (one file) but   | replaced by     |
|                                               | decodes ALL columns | `_read_partition`|
|                                               | incl. scores        | (projection)    |
| `replay_frozen_p3._verified_file`             | no (hashes one file)| used            |
| `repeatable_signals.silver_refs`              | no (two small JSON  | used            |
|                                               | files; skips 2022+) |                 |
| `success_rate_ridge.silver_byplay_refs`       | no (two small JSON  | used            |
|                                               | files; 2022-2025)   |                 |
| `ledger.read_all`                             | no (ledger chain    | used            |
|                                               | objects only)       |                 |

`SelectiveStageReader` reads the stage manifest bytes only, verifies their SHA-256
against the pin, and fetches a child only if it is on the explicit per-stage
allowlist; `outcomes.parquet` and `pairs.parquet` and every unlisted child are
refused before any storage call.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from cks_picks_cfb.preseason_features import canonical_team
from cks_picks_cfb.ratings_lab import ledger
from cks_picks_cfb.ratings_lab import predictive_distributions as pl
from cks_picks_cfb.ratings_lab.artifacts import (
    ROOT,
    LabStore,
    ResearchArtifact,
    ResearchStorage,
    canonical_json,
    sha256,
)
from scripts.research import phase_d_selection as d
from scripts.research import phase_e_distributions as pe
from scripts.research import repeatable_signals as signals
from scripts.research import simple_benchmarks as benchmarks
from scripts.research import success_rate_ridge as ridge
from scripts.research.replay_frozen_p3 import REFERENCE, _verified_file

# ------------------------------------------------------------------ pins
CONTRACT_PATH = "docs/plans/2026-12-19/e2-feasibility-contract.md"
CONTRACT_SHA256 = "4ab6b9736063e437052d46e44f1aad4674c99c72fca05b5cbd3aeef0ef1c5c4e"
CONTRACT_COMMIT = "baeba06d33f5daee0a53d79de1e191515698b12f"
REVIEW_PATH = "docs/plans/2026-12-19/e2-matchup-interaction-review.md"
REVIEW_COMMIT = "f52a09311cc9da70a154d9555847a3d2b6c979d3"
REVIEW_SHA256 = "528546172bc63de89a19e0a47e642072c6de8e14d9be8df57c363c9efcf25c36"
RULES_COMMIT = "77c6b20e"  # contract section 10: external rules pinned by path
EXTERNAL_FILES = (
    "src/cks_picks_cfb/ratings_lab/adjusted_game.py",
    "src/cks_picks_cfb/data/play_filters.py",
    "src/cks_picks_cfb/ratings_lab/measurements.py",
    "src/cks_picks_cfb/features/byplay/enrichment.py",
    "src/cks_picks_cfb/ratings_lab/predictive_distributions.py",
    "scripts/research/phase_e_distributions.py",
    "scripts/research/phase_e_rehearsal.py",
    "src/cks_picks_cfb/ratings_lab/contracts.py",
)
UNRELATED_OVERRIDES: frozenset[str] = frozenset()  # files cleared by the owner
RESULTS_PATH = "docs/plans/2026-12-19/e2-feasibility-results.md"
CLARIFICATION = {
    "date": "2026-12-19",
    "commit": "4837355f7dbd7d2ebd225dd7d0998994586c8ce3",
    "results_doc_sha256": (
        "f247b8f2d21ec2278abb5d0a9df0a52dbc839d88528256a746c5c867a34e48f9"
    ),
}
CLARIFICATION_HEADING = "## Implementation clarification"
EXPECTED_LOOKS = 12
RUNS = benchmarks.RUNS
THIS_MODULE = "scripts/research/e2_feasibility.py"

E2_SCIENTIFIC_MODULES = (
    "src/cks_picks_cfb/ratings_lab/e2_measurements.py",
    "src/cks_picks_cfb/ratings_lab/e2_layer.py",
    "src/cks_picks_cfb/ratings_lab/e2_placebo.py",
    "src/cks_picks_cfb/ratings_lab/e2_decisions.py",
    THIS_MODULE,
)
PINNED_MODULES = (
    "src/cks_picks_cfb/ratings_lab/adjusted_game.py",
    "src/cks_picks_cfb/data/play_filters.py",
    "src/cks_picks_cfb/ratings_lab/measurements.py",
    "src/cks_picks_cfb/ratings_lab/predictive_distributions.py",
    "src/cks_picks_cfb/ratings_lab/contracts.py",
    "src/cks_picks_cfb/ratings_lab/scoring.py",
)
DEPENDENCY_MODULES = (*E2_SCIENTIFIC_MODULES, *PINNED_MODULES)
DOCS_ONLY_PREFIXES = ("docs/", "session_logs/")

SEASONS_WARMUP = (2015, 2016, 2017)
SEASONS_TRAIN = (2018, 2019, 2021)
SEASONS_HEADLINE = (2022, 2023, 2024, 2025)
SEASONS_TARGET_ALLOWED = (2015, 2016, 2017, 2018, 2019, 2021)  # 2015-2019 and 2021
SEASONS_ALL = (*SEASONS_TARGET_ALLOWED, *SEASONS_HEADLINE)
FIRST_HEADLINE = SEASONS_HEADLINE[0]
EXPECTED_HEADLINE_FBS_GAMES = 2998


# ------------------------------------------------------------------ selective reader
PROHIBITED_CHILDREN = frozenset({"outcomes.parquet", "pairs.parquet"})
_HEX64 = re.compile(r"[0-9a-f]{64}")


class StageAccessError(ValueError):
    """A stage child was requested that is prohibited, unlisted or unverifiable."""


@dataclass(frozen=True)
class StagePin:
    """A stage manifest pinned by SHA-256, with the only children that may be read.

    `child_sha256` optionally pins a permitted child's SHA-256 as well.
    """

    key: str
    sha256: str
    children: frozenset[str]
    child_sha256: Mapping[str, str] = field(default_factory=dict)


def _phase_d_pin(name: str, children: Iterable[str]) -> StagePin:
    stage = pe.PHASE_D_STAGES[name]
    return StagePin(stage["key"], stage["sha256"], frozenset(children))


# The parent's only permitted child is the forecast rows; the scoring stage (pairs)
# has an empty allowlist and so can never be read.
PARENT_PIN = _phase_d_pin("parent", {"forecast_parent.parquet"})
HISTORY_PIN = _phase_d_pin(
    "history",
    {"earlier_fold_forecasts.parquet", "feasibility.json", "fold_provenance.json"},
)
SCORING_PIN = _phase_d_pin("scoring", set())
NEUTRAL_PIN = StagePin(
    signals.NEUTRAL_STAGE["key"],
    signals.NEUTRAL_STAGE["sha256"],
    frozenset({benchmarks.NEUTRAL_FILE}),
)
VERIFY_HISTORY_PIN = StagePin(
    f"{RUNS}/phase-e-verify-history-6480686c6b38/verify-history.json",
    "8b1809165648046ed6d107224c2fc98acd1b2b97bf83bef913a7d2fc8ed347ed",
    frozenset({"receipt.json"}),
    {
        "receipt.json": (
            "e27cbda459967c03b0d0be2395d75c5e3181fe9e83b577d2a77fea00295d55b1"
        )
    },
)


class SelectiveStageReader:
    """Verified access to single children of pinned stages; siblings stay unread."""

    def __init__(self, storage: ResearchStorage):
        self.storage = storage
        self.requests: list[tuple[str, str]] = []  # (stage key, child) attempted
        self._manifests: dict[str, tuple[ResearchArtifact, dict]] = {}

    def manifest(self, key: str, pinned_sha256: str) -> tuple[ResearchArtifact, dict]:
        """The stage manifest, verified against the pin; no child is fetched."""
        if key in self._manifests:
            return self._manifests[key]
        if not key.startswith(ROOT) or not key.endswith(".json"):
            raise StageAccessError(f"invalid laboratory stage key: {key}")
        data = self.storage.output.read(key)
        if sha256(data) != pinned_sha256:
            raise StageAccessError(f"stage {key} SHA-256 differs from its pin")
        payload = json.loads(data)
        if payload.get("schema_version") != "ratings_lab_stage_v1":
            raise StageAccessError(f"unknown research stage schema: {key}")
        ref = ResearchArtifact(
            self.storage.output.identity, key, sha256(data), len(data)
        )
        self._manifests[key] = (ref, payload)
        return ref, payload

    def child(self, pin: StagePin, name: str) -> bytes:
        """One permitted child, verified by SHA-256 and size; refusals precede storage."""
        self.requests.append((pin.key, name))
        if name in PROHIBITED_CHILDREN or name not in pin.children:
            raise StageAccessError(f"child {name!r} of {pin.key} is not permitted")
        _, payload = self.manifest(pin.key, pin.sha256)
        found = [
            c
            for c in payload.get("children", [])
            if str(c.get("key", "")).rsplit("/", 1)[-1] == name
        ]
        if len(found) != 1:
            raise StageAccessError(f"child {name!r} is not listed once in {pin.key}")
        meta = found[0]
        if not (
            isinstance(meta.get("size"), int)
            and _HEX64.fullmatch(str(meta.get("sha256", "")))
            and meta.get("storage_identity") == self.storage.output.identity
        ):
            raise StageAccessError(f"child {name!r} of {pin.key} has bad metadata")
        pinned = pin.child_sha256.get(name)
        if pinned is not None and meta["sha256"] != pinned:
            raise StageAccessError(f"child {name!r} SHA-256 differs from its pin")
        return self.storage.read_output(ResearchArtifact(**meta))


def load_history(reader: SelectiveStageReader) -> dict:
    """`phase_d_selection.load_history` through the selective reader (same structure)."""
    ref, payload = reader.manifest(HISTORY_PIN.key, HISTORY_PIN.sha256)
    feasible = json.loads(reader.child(HISTORY_PIN, "feasibility.json"))
    exported = pd.read_parquet(
        io.BytesIO(reader.child(HISTORY_PIN, "earlier_fold_forecasts.parquet"))
    )
    d.assert_no_outcomes(exported)
    ridge.require_seasons(exported)
    qualified = [
        int(s)
        for s, record in feasible["historical_folds"].items()
        if record["valid"] and d._exported_finite(exported, int(s))
    ]
    return {
        "ref": ref,
        "payload": payload,
        "feasibility": feasible,
        "forecasts": exported,
        "qualified_seasons": sorted(qualified),
    }


# ------------------------------------------------------------------ environment
class RecordingStore:
    """A lab store that logs every attempted access as (operation, key)."""

    def __init__(self, inner: LabStore):
        self._inner = inner
        self.identity = inner.identity
        self.log: list[tuple[str, str]] = []

    def read(self, key: str) -> bytes:
        self.log.append(("read", key))
        return self._inner.read(key)

    def create_once(self, key: str, data: bytes) -> str:
        self.log.append(("write", key))
        return self._inner.create_once(key, data)


def recording_storage(storage: ResearchStorage) -> ResearchStorage:
    return ResearchStorage(source=storage.source, output=RecordingStore(storage.output))


def _git_blob_sha1(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()  # noqa: S324


@dataclass(frozen=True)
class Environment:
    """Everything a command reads from the outside world, injected explicitly.

    `commit()` returns the clean HEAD commit; `git_show(spec)` the bytes of
    `git show spec`; `read_repo_file(path)` a repo-relative working-tree file;
    `protocol_id()` names the ledger protocol; `lab_root` is the lab directory; the
    four loaders are the outcome-isolated data readers. No implicit default: only
    `real()` builds the production wiring. Nothing here reads a clock.
    """

    storage: ResearchStorage
    lab_root: Path
    commit: Callable[[], str]
    git_show: Callable[[str], bytes]
    read_repo_file: Callable[[str], bytes]
    protocol_id: Callable[[], str]
    schedule_loader: Callable[[Path, SelectiveStageReader], pd.DataFrame]
    target_loader: Callable[[Path], pd.DataFrame]
    forecast_loader: Callable[[SelectiveStageReader], pd.DataFrame]
    play_loader: Callable[[Path, int], tuple[pd.DataFrame, dict]]

    @classmethod
    def real(cls) -> Environment:
        """Production wiring: local lab storage (logged), working-tree git."""
        return cls(
            storage=recording_storage(benchmarks._local_storage()),
            lab_root=Path(os.environ["CFB_LAB_LOCAL_ROOT"]).expanduser(),
            commit=benchmarks._require_clean,
            git_show=lambda spec: benchmarks._git("show", spec),
            read_repo_file=lambda path: (ledger.REPO_ROOT / path).read_bytes(),
            protocol_id=pe.protocol_id,
            schedule_loader=load_schedule,
            target_loader=load_training_targets,
            forecast_loader=load_forecasts,
            play_loader=load_plays,
        )

    def reader(self) -> SelectiveStageReader:
        return SelectiveStageReader(self.storage)


# ------------------------------------------------------------------ preflight
class PreflightError(RuntimeError):
    """A pin does not hold; the run stops."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise PreflightError(message)


def clarification_block(env: Environment) -> dict:
    """The owner clarification: text, date, commit and verified document SHA-256."""
    spec = f"{CLARIFICATION['commit']}:{RESULTS_PATH}"
    document = env.git_show(spec)
    _require(
        sha256(document) == CLARIFICATION["results_doc_sha256"],
        "results document hash differs from the clarification pin",
    )
    text = document.decode()
    start = text.index(CLARIFICATION_HEADING)
    following = re.search(r"^## ", text[start + 1 :], flags=re.MULTILINE)
    end = start + 1 + following.start() if following else len(text)
    return {**CLARIFICATION, "text": text[start:end].strip()}


def external_file_report(env: Environment) -> dict[str, dict]:
    """Blob hashes of the pinned rule files at the rules commit and at HEAD."""
    report = {}
    for path in EXTERNAL_FILES:
        pinned = _git_blob_sha1(env.git_show(f"{RULES_COMMIT}:{path}"))
        current = _git_blob_sha1(env.git_show(f"HEAD:{path}"))
        report[path] = {
            "pinned_blob": pinned,
            "head_blob": current,
            "unchanged": pinned == current,
            "override": path in UNRELATED_OVERRIDES,
        }
    return report


def preflight(env: Environment) -> dict:
    """Verify every pin; the receipt is the allowlist C administrative block."""
    contract = env.read_repo_file(CONTRACT_PATH)
    _require(
        sha256(contract) == CONTRACT_SHA256,
        "contract file SHA-256 differs from the pin",
    )
    _require(
        env.git_show(f"{CONTRACT_COMMIT}:{CONTRACT_PATH}") == contract,
        "contract blob at the pinned commit differs from the working file",
    )
    review = env.git_show(f"{REVIEW_COMMIT}:{REVIEW_PATH}")
    _require(sha256(review) == REVIEW_SHA256, "review pin differs")
    externals = external_file_report(env)
    changed = [
        p for p, r in externals.items() if not r["unchanged"] and not r["override"]
    ]
    _require(not changed, f"pinned rule files changed since {RULES_COMMIT}: {changed}")
    reader = env.reader()
    receipt_bytes = reader.child(VERIFY_HISTORY_PIN, "receipt.json")
    looks = len(ledger.read_all(env.storage, env.protocol_id()))
    _require(
        looks == EXPECTED_LOOKS, f"ledger holds {looks} looks, not {EXPECTED_LOOKS}"
    )
    return {
        "commit": env.commit(),
        "contract": {
            "path": CONTRACT_PATH,
            "sha256": CONTRACT_SHA256,
            "commit": CONTRACT_COMMIT,
        },
        "review_pin": {
            "path": REVIEW_PATH,
            "commit": REVIEW_COMMIT,
            "sha256": REVIEW_SHA256,
        },
        "external_files": externals,
        "verify_history_receipt": {
            "stage_key": VERIFY_HISTORY_PIN.key,
            "stage_sha256": VERIFY_HISTORY_PIN.sha256,
            "receipt_sha256": sha256(receipt_bytes),
        },
        "ledger_count": looks,
        "clarifications": clarification_block(env),
        "reused_loader_audit": LOADER_AUDIT,
    }


LOADER_AUDIT = {
    "ResearchStorage.stage_at": "eager sibling reads; never called",
    "simple_benchmarks.load_stage": "eager (stage_at); never called",
    "phase_d_selection.load_history": "eager (load_stage); replaced by selective reader",
    "phase_e_distributions.load_context": "eager; never called",
    "phase_d_selection._read": "single file; replaced by projected read",
    "repeatable_signals.read_mirrored": "single file, all columns; replaced by projection",
    "replay_frozen_p3._verified_file": "single file hash; used",
    "repeatable_signals.silver_refs": "two JSON files, seasons 2015-2021 only; used",
    "success_rate_ridge.silver_byplay_refs": "two JSON files; used",
    "ledger.read_all": "ledger chain only; used",
}


# ------------------------------------------------------------------ loaders
# Pinned root files read by the loaders (for the access receipt).
FEATURE_FRAME = json.loads(REFERENCE.read_text())["inputs"]["features"]
POSTSEASON = json.loads(REFERENCE.read_text())["inputs"]["postseason"]
SCHEDULE_COLUMNS = [
    "season",
    "week",
    "game_id",
    "kickoff_utc",
    "home_team",
    "away_team",
]
TARGET_COLUMNS = ["season", "game_id", "home_points", "away_points"]
PLAY_SCORE_COLUMNS = ["offense_score", "defense_score"]
PLAY_COLUMNS = [
    "season",
    "game_id",
    "offense",
    "defense",
    "quarter",
    "down",
    "yards_to_first",
    "yards_to_goal",
    "yards_gained",
    "st",
    "penalty",
    "twopoint",
    "garbage",
    "rush_attempt",
    "dropback",
    "play_type",
    "play_number",
    "play_text",
]
PLAY_OUTPUT_COLUMNS = [
    "season",
    "game_id",
    "offense",
    "defense",
    "quarter",
    "down",
    "distance",
    "yards_to_goal",
    "yards_gained",
    "st",
    "penalty",
    "twopoint",
    "garbage",
    "garbage_check",
    "rush_attempt",
    "dropback",
    "play_type",
    "play_number",
    "kneel",
    "spike",
    "scramble_text",
    "sack_text",
    "neutral",
    "diff_clip",
]
DROPPED_PLAY_COLUMNS = (
    "offense_score",
    "defense_score",
    "relative_score",
    "scoring",
    "td_play",
    "ppa",
    "play_text",
)
NEUTRAL_DIFF = 14
GARBAGE_RULES = ((3, 35), (4, 27))  # (quarter, |diff| threshold)
PLAY_PATTERNS = {
    "kneel": re.compile(r"\bkneel", re.IGNORECASE),
    "spike": re.compile(r"\bspike", re.IGNORECASE),
    "scramble_text": re.compile(r"\bscramble", re.IGNORECASE),
    "sack_text": re.compile(r"\bsack", re.IGNORECASE),
}


def _read_pinned(root: Path, pin: Mapping[str, str], **read_args) -> pd.DataFrame:
    """One hash-verified root file with an explicit column projection or filter."""
    return pq.read_table(_verified_file(root, pin), **read_args).to_pandas()


def _regular_season_keys(root: Path) -> set[tuple[int, str]]:
    postseason = json.loads(_verified_file(root, POSTSEASON).read_text())
    return {(int(season), str(game)) for season, game in postseason}


def _canonical_teams(frame: pd.DataFrame) -> pd.DataFrame:
    for side in ("home", "away"):
        frame[f"{side}_team"] = frame[f"{side}_team"].map(canonical_team)
    return frame


def load_schedule(root: Path, reader: SelectiveStageReader) -> pd.DataFrame:
    """Schema G: keys, kickoff, teams, site and classification; no score column.

    The feature frame is read with a column projection that omits `home_points` and
    `away_points`; they are set to NaN and asserted NaN for every season.
    """
    games = _read_pinned(
        root,
        FEATURE_FRAME,
        columns=SCHEDULE_COLUMNS,
        filters=[("season", "in", list(SEASONS_ALL))],
    )
    excluded = _regular_season_keys(root)
    keep = [
        (int(s), str(g)) not in excluded for s, g in zip(games.season, games.game_id)
    ]
    games = games.loc[keep]
    population = _read_pinned(
        root,
        benchmarks.GAME_POPULATION,
        columns=[
            "season",
            "week",
            "game_id",
            "home_classification",
            "away_classification",
        ],
    )
    games = games.merge(
        population,
        on=["season", "week", "game_id"],
        how="inner",
        validate="one_to_one",
    )
    neutral = pq.read_table(
        io.BytesIO(reader.child(NEUTRAL_PIN, benchmarks.NEUTRAL_FILE)),
        columns=["season", "game_id", "status"],
        filters=[("season", "in", list(SEASONS_ALL))],
    ).to_pandas()
    games = games.merge(
        neutral, on=["season", "game_id"], how="left", validate="one_to_one"
    )
    if not games.status.isin(["neutral", "non_neutral"]).all():
        raise ValueError("Neutral-site status unknown or missing")
    games["neutral_site"] = games.pop("status").eq("neutral")
    games["home_fbs"] = games.pop("home_classification").eq("fbs")
    games["away_fbs"] = games.pop("away_classification").eq("fbs")
    if not isinstance(games.kickoff_utc.dtype, pd.DatetimeTZDtype):
        raise ValueError("Kickoffs must be timezone-aware")
    games["kickoff_utc"] = games.kickoff_utc.dt.tz_convert("UTC")
    games["home_points"] = np.nan
    games["away_points"] = np.nan
    games = _canonical_teams(games)
    assert_schedule_without_scores(games)
    return games.sort_values(["season", "week", "game_id"], ignore_index=True)[
        [
            "season",
            "week",
            "game_id",
            "kickoff_utc",
            "home_team",
            "away_team",
            "neutral_site",
            "home_fbs",
            "away_fbs",
            "home_points",
            "away_points",
        ]
    ]


def assert_schedule_without_scores(games: pd.DataFrame) -> None:
    """The schedule carries no points for any season (headline seasons above all)."""
    late = games.season.ge(FIRST_HEADLINE)
    if games.loc[late, ["home_points", "away_points"]].notna().any().any():
        raise ValueError("Schedule rows for seasons >= 2022 carry points")
    if games[["home_points", "away_points"]].notna().any().any():
        raise ValueError("The schedule loader must return no points at all")


def load_training_targets(root: Path) -> pd.DataFrame:
    """Final points for seasons 2015-2019 and 2021 only.

    The season filter is a pyarrow row filter on the file read, so later seasons never
    reach Python; the result is asserted free of any season >= 2022.
    """
    targets = _read_pinned(
        root,
        FEATURE_FRAME,
        columns=TARGET_COLUMNS,
        filters=[("season", "in", list(SEASONS_TARGET_ALLOWED))],
    )
    assert_targets_allowed(targets)
    return targets.sort_values(["season", "game_id"], ignore_index=True)


def assert_targets_allowed(targets: pd.DataFrame) -> None:
    if targets.empty or targets.season.ge(FIRST_HEADLINE).any():
        raise ValueError("Training targets must exist and hold no season >= 2022")
    if outside := sorted(set(map(int, targets.season)) - set(SEASONS_TARGET_ALLOWED)):
        raise ValueError(f"Training targets include refused seasons: {outside}")


FORECAST_KEYS = ["season", "week", "game_id"]
FORECAST_OUTPUT = [
    *FORECAST_KEYS,
    "population",
    "blend_home",
    "blend_away",
    "source",
    "fold",
    "fit_through_season",
]


def load_forecasts(reader: SelectiveStageReader) -> pd.DataFrame:
    """Per-row frozen blend expected points: 2018/2019/2021 (history), 2022-2025 (parent).

    Parent rows come from `forecast_parent.parquet` alone (column projection:
    keys + `mu_margin`, `mu_total`; home = (total + margin) / 2, away = (total -
    margin) / 2). Earlier-fold rows use `blend_f3a_v5_home/away` and must be
    out of fold (`fit_through_season` < season).
    """
    parent = pq.read_table(
        io.BytesIO(reader.child(PARENT_PIN, "forecast_parent.parquet")),
        columns=[
            *FORECAST_KEYS,
            "population",
            "fold",
            "fit_through_season",
            "mu_margin",
            "mu_total",
        ],
    ).to_pandas()
    pe.assert_no_outcome_columns(parent)
    parent = parent.assign(
        blend_home=(parent.mu_total + parent.mu_margin) / 2,
        blend_away=(parent.mu_total - parent.mu_margin) / 2,
        source="forecast_parent",
    )
    history = load_history(reader)["forecasts"]
    earlier = history[
        [
            *FORECAST_KEYS,
            "population",
            "fold",
            "fit_through_season",
            "blend_f3a_v5_home",
            "blend_f3a_v5_away",
        ]
    ].rename(
        columns={"blend_f3a_v5_home": "blend_home", "blend_f3a_v5_away": "blend_away"}
    )
    d.assert_no_outcomes(earlier)
    if not (earlier.fit_through_season < earlier.season).all():
        raise ValueError("Earlier-fold forecasts are not out of fold")
    if sorted(set(map(int, earlier.season))) != list(SEASONS_TRAIN):
        raise ValueError("Earlier-fold forecasts must cover 2018, 2019 and 2021")
    earlier = earlier.assign(source="earlier_fold")
    if sorted(set(map(int, parent.season))) != list(SEASONS_HEADLINE):
        raise ValueError("Parent forecasts must cover 2022-2025")
    out = pd.concat([earlier, parent[earlier.columns]], ignore_index=True)
    return out[FORECAST_OUTPUT].sort_values(FORECAST_KEYS, ignore_index=True)


def team_rows(
    games: pd.DataFrame, forecasts: pd.DataFrame | None = None
) -> pd.DataFrame:
    """Schema R: two rows per FBS-vs-FBS game, with `blend_points` where a forecast exists."""
    fbs = games.loc[games.home_fbs & games.away_fbs]
    home = fbs.assign(
        team=fbs.home_team, opponent=fbs.away_team, is_home=True, side="home"
    )
    away = fbs.assign(
        team=fbs.away_team, opponent=fbs.home_team, is_home=False, side="away"
    )
    rows = pd.concat([home, away], ignore_index=True)[
        [
            "season",
            "week",
            "game_id",
            "kickoff_utc",
            "team",
            "opponent",
            "is_home",
            "side",
        ]
    ]
    rows["blend_points"] = np.nan
    if forecasts is not None:
        points = forecasts.melt(
            id_vars=["season", "game_id"],
            value_vars=["blend_home", "blend_away"],
            var_name="side",
            value_name="blend_points",
        ).assign(side=lambda f: f.side.str.removeprefix("blend_"))
        rows = rows.drop(columns="blend_points").merge(
            points, on=["season", "game_id", "side"], how="left", validate="many_to_one"
        )
        modeled = rows.season.isin(forecasts.season.unique())
        if rows.loc[modeled, "blend_points"].isna().any():
            raise ValueError("A forecast season lacks a blend for an FBS-vs-FBS game")
    return rows.drop(columns="side").sort_values(
        ["season", "week", "game_id", "is_home"],
        ascending=[True, True, True, False],
        ignore_index=True,
    )


def _byplay_ref(root: Path, season: int):
    if season in signals.SEASONS:
        return signals.silver_refs(root)[season]["byplay"]
    return ridge.silver_byplay_refs(root, (season,))[season]


def project_plays(raw: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Reduce the score at the snap to situation flags, then drop every score column."""
    diff = raw.offense_score.astype(float) - raw.defense_score.astype(float)
    size = diff.abs()
    neutral = (size <= NEUTRAL_DIFF).to_numpy()
    garbage_check = np.zeros(len(raw), dtype=bool)
    for quarter, threshold in GARBAGE_RULES:
        garbage_check |= (raw.quarter.eq(quarter) & (size >= threshold)).to_numpy()
    text = raw.play_text.fillna("").astype(str) + "\n" + raw.play_type.fillna("")
    flags = {
        name: text.str.contains(pattern, regex=True).to_numpy()
        for name, pattern in PLAY_PATTERNS.items()
    }
    out = raw.drop(columns=[*PLAY_SCORE_COLUMNS, "play_text"]).rename(
        columns={"yards_to_first": "distance"}
    )
    out = out.assign(
        garbage_check=garbage_check.astype(int),
        neutral=neutral,
        diff_clip=np.where(neutral, diff.clip(-NEUTRAL_DIFF, NEUTRAL_DIFF), np.nan),
        **flags,
    )
    out["offense"] = out.offense.map(canonical_team)
    out["defense"] = out.defense.map(canonical_team)
    out = out[PLAY_OUTPUT_COLUMNS].reset_index(drop=True)
    if survivors := [c for c in DROPPED_PLAY_COLUMNS if c in out.columns]:
        raise ValueError(f"Score columns survived the projection: {survivors}")
    report = {
        "plays": int(len(out)),
        "garbage_agreement": float(
            (out.garbage.astype(int) == out.garbage_check).mean() if len(out) else 1.0
        ),
        "missing_score_plays": int(diff.isna().sum()),
        "neutral_plays": int(out.neutral.sum()),
        **{f"{name}_plays": int(out[name].sum()) for name in PLAY_PATTERNS},
    }
    return out, report


def load_plays(root: Path, season: int) -> tuple[pd.DataFrame, dict]:
    """Situation projection of one season's mirrored byplay partition (schema P)."""
    if season not in SEASONS_ALL:
        raise ValueError(f"Season {season} is refused")
    ref = _byplay_ref(root, season)
    pin = signals._mirror_pin(ref)
    path = _verified_file(root, pin)
    signals._check_partition(path, season)
    raw = pq.read_table(path, columns=[*PLAY_COLUMNS, *PLAY_SCORE_COLUMNS]).to_pandas()
    return project_plays(raw)


def canonical_team_names(names: Iterable[object]) -> list[str | None]:
    """Canonical team names, in order (the project's `canonical_team`)."""
    return [canonical_team(n) for n in names]


# ------------------------------------------------------------------ export guard
EXTRA_FORBIDDEN_TOKENS = ("mae", "error", "residual", "loss")
OUTCOME_COLUMNS = frozenset(
    {
        "home_points",
        "away_points",
        "actual",
        "actual_home",
        "actual_away",
        "actual_margin",
        "actual_total",
        "offense_score",
        "defense_score",
        "relative_score",
        "scoring",
        "td_play",
        "ppa",
        "play_text",
        "points",
    }
)
PREDICTION_COLUMN = re.compile(r"blend|^add|^int|pred|forecast|^mu_", re.IGNORECASE)


class ExportRefusedError(ValueError):
    """An export violates the guard, the allowlists or the provenance rules."""


def _walk_keys(value, path: str = "$") -> Iterable[tuple[str, str]]:
    if isinstance(value, Mapping):
        for key, item in value.items():
            yield str(key), f"{path}.{key}"
            yield from _walk_keys(item, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            yield from _walk_keys(item, f"{path}[{i}]")


def assert_e2_guard(payload) -> None:
    """The Phase E candidate-metric guard plus `mae`, `error`, `residual`, `loss`."""
    pl.assert_no_candidate_metric_keys(payload)
    for key, path in _walk_keys(payload):
        if any(token in key.lower() for token in EXTRA_FORBIDDEN_TOKENS):
            raise ValueError(f"forbidden E2 metric key {key!r} at {path}")


def assert_no_colocation(columns: Iterable[str]) -> None:
    """No export holds a candidate prediction column beside a real outcome column."""
    names = [str(c) for c in columns]
    outcome = [c for c in names if c in OUTCOME_COLUMNS]
    prediction = [c for c in names if PREDICTION_COLUMN.search(c)]
    if outcome and prediction:
        raise ExportRefusedError(
            f"prediction columns {prediction} co-located with outcomes {outcome}"
        )


# Allowlist A (real pregame diagnostics) by stage kind; C (administrative) for all.
ALLOWLIST_C = frozenset(
    {
        "receipt.json",
        "contract.json",
        "inputs.json",
        "guard_log.json",
        "refusal_log.json",
        "ledger.json",
        "environment.json",
        "runtime.json",
        "access.json",
        "audit.json",
        "clarifications.json",
        "stage_pins.json",
        "currency.json",
        "seeds.json",
        "row_counts.json",
        "summary.json",
    }
)
ALLOWLIST_A = {
    "measurements": frozenset(
        {
            "profiles.parquet",
            "covered_share.json",
            "expected_pass.json",
            "construction_reliability.json",
            "play_shares.json",
        }
    ),
    "reliability": frozenset(
        {"construction_reliability.json", "acceptance_reliability.json"}
    ),
    "history": frozenset({"history_reproduction.json"}),
    "derangements": frozenset({"derangement_diagnostics.json"}),
    "fold-2022": frozenset(
        {
            "fold_parameters.json",
            "predictions.parquet",
            "prediction_differences.json",
            "rho_diagnostic.json",
            "mean_contribution.json",
        }
    ),
    "verify-currency": frozenset(),
    "summary": frozenset(),
}
ALLOWLIST_B = frozenset(
    {
        "replicates.json",
        "scenario_summary.json",
        "oracle.json",
        "declaration.json",
        "no_real_outcome_receipt.json",
    }
)
# stage name argument for `publish_stage`: letters and hyphens only
STAGE_ARGUMENT = {
    "measurements": "measurements",
    "reliability": "reliability",
    "history": "history",
    "derangements": "derangements",
    "fold-2022": "fold-first-headline",
    "verify-currency": "verify-currency",
    "summary": "summary",
    "synthetic": "synthetic",
}
SYNTHETIC_PREFIX = "e2-feasibility-synthetic-"
STAGE_DEPENDS = {
    "measurements": (),
    "reliability": ("measurements",),
    "history": (),
    "derangements": ("measurements",),
    "fold-2022": ("measurements", "history", "derangements"),
    "synthetic": (),
}


def stage_identity(kind: str, commit: str) -> str:
    return f"e2-feasibility-{kind}-{commit[:12]}"


def _synthetic_records(value) -> list:
    if isinstance(value, list):
        return value
    if isinstance(value, Mapping) and isinstance(value.get("records"), list):
        return value["records"]
    return [value]


def validate_export(kind: str, receipts: Mapping[str, object], identity: str) -> None:
    """Fail closed: unknown kind or name, guard, co-location, synthetic provenance."""
    if kind == "synthetic":
        if not identity.startswith(SYNTHETIC_PREFIX):
            raise ExportRefusedError(
                f"synthetic stage name must start {SYNTHETIC_PREFIX!r}"
            )
        allowed = ALLOWLIST_B | ALLOWLIST_C
    elif kind in ALLOWLIST_A:
        allowed = ALLOWLIST_A[kind] | ALLOWLIST_C
    else:
        raise ExportRefusedError(f"unknown stage kind {kind!r}")
    if unlisted := sorted(set(receipts) - allowed):
        raise ExportRefusedError(f"{kind}: children not on the allowlist: {unlisted}")
    for name, value in receipts.items():
        if isinstance(value, pd.DataFrame):
            if kind == "synthetic":
                continue
            assert_e2_guard({c: None for c in value.columns})
            assert_no_colocation(value.columns)
            if present := sorted(OUTCOME_COLUMNS & set(map(str, value.columns))):
                raise ExportRefusedError(f"{name}: outcome columns {present}")
        elif kind == "synthetic":
            if name in ALLOWLIST_B and not all(
                isinstance(r, Mapping) and r.get("synthetic") is True
                for r in _synthetic_records(value)
            ):
                raise ExportRefusedError(
                    f"{name}: every synthetic record needs synthetic: true"
                )
        else:
            assert_e2_guard(value)


# ------------------------------------------------------------------ publishing
def module_hashes(
    paths: Iterable[str], repo_root: Path = ledger.REPO_ROOT
) -> dict[str, str]:
    paths = sorted(set(paths))
    if docs := [p for p in paths if p.startswith(DOCS_ONLY_PREFIXES)]:
        raise ValueError(f"Docs-only paths are never dependencies: {docs}")
    return {
        p: benchmarks._file_sha256(repo_root / p)
        if (repo_root / p).is_file()
        else "missing"
        for p in paths
    }


def stage_metadata(
    env: Environment,
    receipt: Mapping[str, object],
    *,
    inputs: Mapping[str, str],
    upstream: Mapping[str, Mapping[str, str]],
    repo_root: Path = ledger.REPO_ROOT,
) -> dict:
    """Provenance every E2 stage records (the preflight receipt supplies the pins)."""
    return {
        "commit": receipt["commit"],
        "contract": receipt["contract"],
        "review_pin": receipt["review_pin"],
        "external_files": receipt["external_files"],
        "module_sha256": module_hashes(DEPENDENCY_MODULES, repo_root),
        "input_sha256": dict(inputs),
        "upstream": {k: dict(v) for k, v in upstream.items()},
        "clarifications": receipt["clarifications"],
    }


def _child_bytes(value) -> bytes:
    if isinstance(value, pd.DataFrame):
        buffer = io.BytesIO()
        value.to_parquet(buffer, index=False)
        return buffer.getvalue()
    return canonical_json(signals._json(value))


def publish_stage(
    env: Environment,
    kind: str,
    commit: str,
    receipts: Mapping[str, object],
    metadata: Mapping[str, object],
) -> tuple[ResearchArtifact, list[ResearchArtifact]]:
    """Publish `e2-feasibility-<kind>-<commit12>` after the export checks."""
    identity = stage_identity(kind, commit)
    validate_export(kind, receipts, identity)
    meta = dict(metadata)
    if kind == "synthetic":
        meta["synthetic"] = True
    children = [
        env.storage.write(key=f"{RUNS}/{identity}/{name}", data=_child_bytes(value))
        for name, value in sorted(receipts.items())
    ]
    stage = env.storage.publish_stage(
        stage=STAGE_ARGUMENT[kind], identity=identity, children=children, metadata=meta
    )
    return stage, children


def publish_twice_identical(
    env: Environment,
    kind: str,
    commit: str,
    build: Callable[[], Mapping[str, object]],
    metadata: Mapping[str, object],
) -> dict:
    """Publish, rebuild from scratch, publish again; both stage SHA-256 must agree."""
    first, children = publish_stage(env, kind, commit, build(), metadata)
    second, _ = publish_stage(env, kind, commit, build(), metadata)
    if first.sha256 != second.sha256:
        raise RuntimeError(f"{kind}: the rebuilt stage differs from the first")
    return {
        "stage_key": first.key,
        "stage_sha256": first.sha256,
        "receipt_sha256": {c.key.rsplit("/", 1)[-1]: c.sha256 for c in children},
    }


def access_receipt(
    env: Environment, reader: SelectiveStageReader, targets=None
) -> dict:
    """Allowlist C record that no prohibited file was opened and no target leaked."""
    log = getattr(env.storage.output, "log", [])
    touched = sorted({key.rsplit("/", 1)[-1] for _, key in log})
    refused = sorted(
        {name for _, name in reader.requests if name in PROHIBITED_CHILDREN}
    )
    opened = sorted(PROHIBITED_CHILDREN & set(touched))
    if opened:
        raise StageAccessError(f"prohibited files were opened: {opened}")
    if targets is not None:
        assert_targets_allowed(targets)
    return {
        "prohibited_file_opened": False,
        "prohibited_requests_refused": refused,
        "storage_files_touched": touched,
        "pinned_root_files": sorted(
            {FEATURE_FRAME["path"], benchmarks.GAME_POPULATION["path"]}
        ),
        "latest_target_season": None if targets is None else int(targets.season.max()),
        "target_seasons_below_first_headline": targets is None
        or bool(targets.season.lt(FIRST_HEADLINE).all()),
    }


# ------------------------------------------------------------------ currency check
def verify_currency(
    reader: SelectiveStageReader,
    stages: Mapping[str, tuple[str, str]],
    *,
    repo_root: Path = ledger.REPO_ROOT,
) -> dict:
    """Which consumed stages are stale at HEAD, and which need re-verification.

    `stages` maps kind -> (stage key, stage SHA-256). A stage is stale when any
    dependency module's hash now differs from its recorded one (or a current
    dependency was not recorded); every stage that depends on a stale one is
    flagged downstream. Docs-only paths are never dependencies.
    """
    report: dict[str, dict] = {}
    for kind in STAGE_DEPENDS:
        if kind not in stages:
            continue
        _, payload = reader.manifest(*stages[kind])
        recorded = payload["metadata"]["module_sha256"]
        current = module_hashes({*recorded, *DEPENDENCY_MODULES}, repo_root)
        changed = sorted(p for p in current if recorded.get(p) != current[p])
        report[kind] = {"stale": bool(changed), "changed_modules": changed}
    stale: set[str] = set()
    for kind in STAGE_DEPENDS:  # dependency order
        if kind not in report:
            continue
        upstream = [k for k in STAGE_DEPENDS[kind] if k in stale]
        report[kind]["stale_upstream"] = upstream
        if report[kind]["stale"] or upstream:
            stale.add(kind)
    return {"stages": report, "reverify": sorted(stale)}


# ------------------------------------------------------------------ command line
def _stub(name: str) -> Callable[[Environment], dict]:
    def handler(env: Environment) -> dict:
        raise NotImplementedError(f"e2_feasibility {name}: not implemented yet")

    return handler


COMMANDS = (
    "measurements",
    "reliability",
    "history",
    "derangements",
    "fold-2022",
    "verify-currency",
    "summary",
)
HANDLERS = {name: _stub(name) for name in COMMANDS}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in COMMANDS:
        commands.add_parser(name)
    args = parser.parse_args(argv)
    result = HANDLERS[args.command](Environment.real())
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
