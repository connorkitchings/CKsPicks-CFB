"""E2 look 13 rehearsal: the whole look in an isolated temporary lab on synthetic outcomes.

    uv run python -m scripts.research.e2_look13_rehearsal \\
        --lab-root LAB --work-dir DIR rehearse [--scenario ID] [--replicate N]

The rehearsal builds the REAL pregame structure (pinned content SHA-256), generates
SYNTHETIC outcomes with the supplement generator for a scenario whose branch is known,
seeds a temporary ledger with twelve looks mirroring the canonical ones, and runs
`preflight -> declare --authorized -> score --authorized -> report` through the real
`e2_look13` functions against fake outcome loaders. It then drives every refusal the
look 13 runner promises (fault cases). It never writes to the canonical lab, ledger,
`conf/`, or the committed declaration path (`Canonical` raises first), never calls a
real outcome or V5 loader, and records sha256 listings of the canonical ledger and
`conf/research/offseason_2027` before and after. Receipts go to `DIR/rehearsal/`;
wall-clock time goes only to `runtime.json`.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab import e2_decisions, ledger
from cks_picks_cfb.ratings_lab.artifacts import (
    LocalLabStore,
    ReadOnlySource,
    ResearchStorage,
    sha256,
)
from scripts.research import e2_feasibility as e2
from scripts.research import e2_look13 as look13
from scripts.research import e2_look13_scoring as scoring
from scripts.research import e2_supplement_worker as sw
from scripts.research import e2_synthetic as syn
from scripts.research import e2_synthetic_worker as core

PROTOCOL_ID = "e2_look13_rehearsal_protocol"
PROTOCOL_BYTES = f"protocol_id: {PROTOCOL_ID}\n".encode()
REHEARSAL_COMMIT = "13" * 20
V5_SEED = 20261220
DEFAULT_SCENARIO = "int0-add0-D1-gaussian-eq"  # null: neither effect is injected
DEFAULT_INTENDED = {"S_int": False, "S_add": False}
COMPARED = (
    "status",
    "disposition",
    "additive_label",
    "record",
    "S_int",
    "S_add",
    "U",
    "classes",
    "comparisons",
    "holm",
)
CONF_DIR_IN_REPO = "conf/research/offseason_2027"
LEDGER_FILE = re.compile(r"\d{6}\.json")


# ------------------------------------------------------------------ isolation guard
class CanonicalWriteRefusedError(PermissionError):
    """A rehearsal write targeted the canonical lab, ledger, conf/ or declaration."""


@dataclass(frozen=True)
class Canonical:
    """Locations the rehearsal must never write (resolved, symlinks followed).

    `allowed` (the receipt work directory) is exempt even when it sits inside the
    canonical lab, as the default `work/e2-look13` does.
    """

    protected: tuple[Path, ...]
    allowed: tuple[Path, ...] = ()

    @classmethod
    def of(
        cls,
        lab_root: Path | None,
        conf_dir: Path,
        allowed: tuple[Path, ...] = (),
    ) -> Canonical:
        candidates = [lab_root, Path.home() / "cfb_ratings_lab_v6", conf_dir]
        candidates.append(look13.CONFIG)
        if os.environ.get("CFB_LAB_LOCAL_ROOT"):
            candidates.append(Path(os.environ["CFB_LAB_LOCAL_ROOT"]).expanduser())
        protected = tuple(dict.fromkeys(Path(c).resolve() for c in candidates if c))
        return cls(protected, tuple(Path(a).resolve() for a in allowed))

    def refuse(self, path: Path) -> Path:
        """The resolved `path`, or a raise before anything is written."""
        resolved = Path(path).resolve()
        if any(a == resolved or a in resolved.parents for a in self.allowed):
            return resolved
        for protected in self.protected:
            if resolved == protected or protected in resolved.parents:
                raise CanonicalWriteRefusedError(
                    f"{resolved} is canonical ({protected}); the rehearsal never writes there"
                )
        return resolved


class RehearsalStore(LocalLabStore):
    """The isolated lab's output store; refuses any canonical write."""

    def __init__(self, root: Path, canonical: Canonical):
        canonical.refuse(root)
        super().__init__(root)
        self.canonical = canonical

    def create_once(self, key: str, data: bytes) -> str:
        self.canonical.refuse(self._path(key))
        return super().create_once(key, data)


def tree_listing(root: Path) -> dict[str, str]:
    """Relative path -> SHA-256 of every file under `root`."""
    if not root.exists():
        return {}
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def listing_sha256(root: Path) -> str:
    return hashlib.sha256(syn.canonical_bytes(tree_listing(root))).hexdigest()


def canonical_snapshot(ledger_dir: Path | None, conf_dir: Path) -> dict:
    """Ledger entry count and listing hashes of the canonical ledger and conf/."""
    files = tree_listing(ledger_dir) if ledger_dir else {}
    return {
        "ledger_looks": sum(1 for name in files if LEDGER_FILE.fullmatch(name)),
        "ledger_listing_sha256": listing_sha256(ledger_dir) if ledger_dir else None,
        "conf_listing_sha256": listing_sha256(conf_dir),
    }


# ------------------------------------------------------------------ synthetic data
def synthetic_outcomes(
    structure, calibration: Mapping, scenario: sw.SupplementScenario, replicate: int
) -> np.ndarray:
    """Outcome vector for every structure row, drawn as `simulate_supplement` draws it."""
    signals = sw.signal_table(structure, calibration)
    seed = core.seed_of(core.SEED_BASE, "supplement|" + scenario.id, replicate)
    sigma = calibration["settings"][scenario.setting]["sigma"]
    c_add = signals.coefficients["additive"][f"{scenario.additive:g}"]
    c_int = signals.coefficients["interaction"][scenario.pattern][
        f"{scenario.interaction:g}"
    ]
    mean = (
        structure.arrays["blend"]
        + c_add * signals.add_basis
        + c_int * signals.int_bases[scenario.pattern]
    )
    rng = np.random.default_rng(seed)
    return mean + core.draw_noise(
        rng, structure.geometry, sigma, scenario.dependence, scenario.error
    )


def outcome_frames(structure, y: np.ndarray) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(training, headline) game frames of the synthetic outcomes, keyed like the real ones."""
    a = structure.arrays
    rows = pd.DataFrame({k: a[k] for k in ("season", "game_id", "is_home")})
    rows["points"] = y
    home = rows[rows.is_home].set_index(["season", "game_id"]).points
    away = rows[~rows.is_home].set_index(["season", "game_id"]).points
    games = pd.DataFrame({"home_points": home, "away_points": away}).reset_index()
    early = games.season < core.SEASONS_HEADLINE[0]
    return games[early].reset_index(drop=True), games[~early].reset_index(drop=True)


def structure_derived_headline_keys(structure) -> pd.DataFrame:
    """Headline `(season, game_id)` keys read off the structure: the rehearsal lab holds
    no pinned feature frame, so the real `look13.headline_game_keys` cannot run here."""
    table = structure.table
    keys = table.loc[table.season.isin(e2.SEASONS_HEADLINE), ["season", "game_id"]]
    return keys.drop_duplicates().sort_values(["season", "game_id"], ignore_index=True)


def synthetic_v5(structure) -> pd.DataFrame:
    """Synthetic V5 margin and total predictions for the headline games."""
    rng = np.random.default_rng(V5_SEED)
    team = structure.blend_eval + rng.normal(0, 1, len(structure.blend_eval))
    table = structure.table[["season", "game_id", "is_home"]].assign(team=team)
    wide = table.pivot(index=["season", "game_id"], columns="is_home", values="team")
    parts = [
        values.rename("prediction").reset_index().assign(target=target)
        for target, values in (
            ("margin", wide[True] - wide[False]),
            ("total", wide[True] + wide[False]),
        )
    ]
    return pd.concat(parts, ignore_index=True)


def _json_round_trip(value):
    return json.loads(syn.canonical_bytes(syn.plain(sw._clean(value))))


# ------------------------------------------------------------------ spec
@dataclass(frozen=True)
class RehearsalSpec:
    """Everything the rehearsal reads from outside: all injected, none global."""

    work_dir: Path
    structure: object
    calibration: Mapping
    supplement_work_dir: Path
    scenario: sw.SupplementScenario
    replicate: int
    intended: Mapping[str, bool]
    seed_entries: tuple[Mapping, ...]
    canonical: Canonical
    canonical_ledger_dir: Path | None
    conf_dir: Path
    repo_root: Path = ledger.REPO_ROOT
    module_paths: tuple[str, ...] = look13.MODULES
    pin_overrides: Mapping[str, str] = field(default_factory=dict)

    @property
    def rehearsal_dir(self) -> Path:
        return self.work_dir / "rehearsal"


def real_spec(
    lab_root: str | Path,
    work_dir: str | Path | None = None,
    *,
    scenario: str = DEFAULT_SCENARIO,
    replicate: int = 1,
    intended: Mapping[str, bool] | None = None,
) -> RehearsalSpec:
    """Production wiring: real structure and canonical ledger, read only."""
    lab = Path(lab_root).expanduser()
    work = Path(work_dir) if work_dir else lab / "work" / "e2-look13"
    base = e2.Environment.real(lab)
    structure, _ = syn.build_structure(base)
    supplement = lab / "work" / "e2-synthetic-supplement"
    calibration = json.loads((supplement / "calibration.json").read_text())
    pid = base.protocol_id()
    ledger_dir = lab / "output" / ledger.ROOT / "ledger" / pid
    conf_dir = ledger.REPO_ROOT / CONF_DIR_IN_REPO
    return RehearsalSpec(
        work_dir=work,
        structure=structure,
        calibration=calibration,
        supplement_work_dir=supplement,
        scenario=sw.SupplementScenario.parse(scenario),
        replicate=replicate,
        intended=dict(intended or DEFAULT_INTENDED),
        seed_entries=tuple(ledger.read_all(base.storage, pid)),
        canonical=Canonical.of(lab, conf_dir, allowed=(work,)),
        canonical_ledger_dir=ledger_dir,
        conf_dir=conf_dir,
    )


# ------------------------------------------------------------------ the isolated lab
class Lab:
    """One temporary lab with a seeded ledger, toy stages and a wired `LookEnvironment`."""

    def __init__(self, spec: RehearsalSpec, tag: str, *, seed_looks: int = 12):
        self.spec = spec
        self.root = spec.rehearsal_dir / "lab" / tag
        spec.canonical.refuse(self.root)
        if self.root.exists():
            shutil.rmtree(self.root)
        (self.root / "source").mkdir(parents=True)
        self.output_dir = self.root / "output"
        self.store = RehearsalStore(self.output_dir, spec.canonical)
        self.storage = e2.recording_storage(
            ResearchStorage(
                source=ReadOnlySource(LocalLabStore(self.root / "source")),
                output=self.store,
            )
        )
        self.calls: list[tuple[str, int]] = []
        self.v5_shift = 0.0
        self.head = {
            path: (spec.repo_root / path).read_bytes() for path in spec.module_paths
        }
        self.config_path = spec.canonical.refuse(
            self.root / "repo" / look13.CONFIG_IN_REPO
        )
        y = synthetic_outcomes(
            spec.structure, spec.calibration, spec.scenario, spec.replicate
        )
        self.y = y
        self.training, self.headline = outcome_frames(spec.structure, y)
        self.v5 = synthetic_v5(spec.structure)
        self.seed_ledger(seed_looks)
        self.pins = self.publish_stages()
        self.env = self._environment()

    # ---- ledger
    def looks(self) -> list[dict]:
        return ledger.read_all(self.storage, PROTOCOL_ID)

    def append_look(self, entry: Mapping, look_count: int) -> None:
        ledger.append(
            self.storage,
            ledger.LedgerEntry(
                run_id=entry["run_id"],
                commit=entry["commit"],
                protocol_hash=sha256(PROTOCOL_BYTES),
                family=entry["family"],
                arm=entry["arm"],
                look_count=look_count,
                protocol_id=PROTOCOL_ID,
                metadata=entry.get("metadata"),
            ),
            protocol_reader=lambda _c: PROTOCOL_BYTES,
        )

    def seed_ledger(self, count: int) -> None:
        entries = list(self.spec.seed_entries)
        if len(entries) < count:
            raise ValueError(f"need {count} seed looks, have {len(entries)}")
        for look, entry in enumerate(entries[:count], start=1):
            self.append_look(entry, look)

    # ---- stages
    def publish_stages(
        self, *, only: str | None = None, stale: str | None = None, variant: str = ""
    ) -> dict[str, tuple[str, str]]:
        """16 toy manifests whose recorded module hashes are current (or one stale)."""
        pins = {}
        for label in look13.EXPECTED_LABELS:
            if only is not None and label != only:
                continue
            modules = e2.module_hashes(e2.DEPENDENCY_MODULES, self.spec.repo_root)
            if label == stale:
                modules = {**modules, "scripts/research/changed.py": "0" * 64}
            identity = f"{label}{variant}"
            child = self.storage.write(key=f"{e2.RUNS}/{identity}/x.json", data=b"{}")
            ref = self.storage.publish_stage(
                stage="toy",
                identity=identity,
                children=[child],
                metadata={"module_sha256": modules},
            )
            pins[label] = (ref.key, ref.sha256)
        return pins

    # ---- environment
    def git_show(self, spec_text: str) -> bytes:
        ref, path = spec_text.split(":", 1)
        if ref == "HEAD":
            if path not in self.head:
                raise FileNotFoundError(path)
            return self.head[path]
        return subprocess.run(
            ["git", "show", spec_text],
            cwd=self.spec.repo_root,
            check=True,
            capture_output=True,
        ).stdout

    def _environment(self) -> look13.LookEnvironment:
        def unavailable(*_a, **_k):
            raise AssertionError("a real data loader was reached in the rehearsal")

        def spy(name: str, produce: Callable[[], pd.DataFrame]):
            def load(*args):
                self.calls.append((name, len(self.looks())))
                if len(args) > 1:  # headline and V5 loaders take the ledger entry
                    look13._require_registered(args[1])
                return produce()

            return load

        def v5() -> pd.DataFrame:
            frame = self.v5.copy()
            frame["prediction"] += self.v5_shift
            return frame

        base = e2.Environment(
            storage=self.storage,
            lab_root=self.root,
            commit=lambda: REHEARSAL_COMMIT,
            git_show=self.git_show,
            read_repo_file=lambda p: (self.spec.repo_root / p).read_bytes(),
            protocol_id=lambda: PROTOCOL_ID,
            schedule_loader=unavailable,
            target_loader=unavailable,
            forecast_loader=unavailable,
            play_loader=unavailable,
        )
        pre = {
            "commit": REHEARSAL_COMMIT,
            "contract": {"sha256": e2.CONTRACT_SHA256},
            "review_pin": {"sha256": e2.REVIEW_SHA256},
        }
        return look13.LookEnvironment(
            base=base,
            config_path=self.config_path,
            work_dir=self.root / "work",
            supplement_work_dir=self.spec.supplement_work_dir,
            repo_root=self.spec.repo_root,
            module_paths=self.spec.module_paths,
            protocol_reader=lambda _c: PROTOCOL_BYTES,
            base_preflight=lambda _base: pre,
            structure_builder=lambda _base: (self.spec.structure, {}),
            training_loader=spy("training", lambda: self.training),
            headline_loader=spy("headline", lambda: self.headline),
            v5_loader=spy("v5", v5),
            headline_keys_loader=lambda _root: structure_derived_headline_keys(
                self.spec.structure
            ),
        )

    @contextlib.contextmanager
    def patched(self) -> Iterator[None]:
        """The rehearsal-only swaps in `e2_look13`: toy stage pins, power, pins."""
        swaps = {
            "EXPECTED_STAGES": self.pins,
            "power_disclosure": lambda _reader: {"synthetic": True},
            **self.spec.pin_overrides,
        }
        saved = {name: getattr(look13, name) for name in swaps}
        for name, value in swaps.items():
            setattr(look13, name, value)
        try:
            yield
        finally:
            for name, value in saved.items():
                setattr(look13, name, value)

    # ---- the pipeline steps
    def commit_config(self) -> None:
        self.head[look13.CONFIG_IN_REPO] = self.config_path.read_bytes()

    def declared(self) -> None:
        with self.patched():
            look13.preflight(self.env)
            look13.declare(self.env, authorized=True)
        self.commit_config()


# ------------------------------------------------------------------ fault cases
def _case(
    name: str,
    action: Callable[[], object],
    error: type[BaseException],
    pattern: str,
    *,
    lab: Lab | None = None,
    ledger_looks: int | None = None,
    loader_calls: int | None = 0,
) -> dict:
    """Run `action`; it must raise `error` matching `pattern` and leave the lab intact."""
    raised, matched = None, False
    try:
        action()
    except error as exc:
        raised, matched = type(exc).__name__, re.search(pattern, str(exc)) is not None
    except Exception as exc:  # a different failure is a failed case, not a crash
        raised = type(exc).__name__
    passed = matched
    out = {"case": name, "raised": raised, "pattern_matched": matched}
    if lab is not None and ledger_looks is not None:
        out["ledger_looks"] = len(lab.looks())
        passed = passed and out["ledger_looks"] == ledger_looks
    if lab is not None and loader_calls is not None:
        out["loader_calls"] = len(lab.calls)
        passed = passed and out["loader_calls"] == loader_calls
    return {**out, "passed": bool(passed)}


def guard_cases(spec: RehearsalSpec) -> list[dict]:
    canonical = spec.canonical
    lab_output = canonical.protected[0] / "output" / ledger.ROOT / "ledger"
    refused = [
        ("the_committed_declaration_path", lambda: canonical.refuse(look13.CONFIG)),
        ("conf", lambda: canonical.refuse(spec.conf_dir / "protocol.yaml")),
        (
            "a_canonical_ledger_store",
            lambda: RehearsalStore(lab_output, canonical),
        ),
    ]
    return [
        _case(
            f"canonical_write_guard_refuses_{name}",
            action,
            CanonicalWriteRefusedError,
            "canonical",
        )
        for name, action in refused
    ]


def integrity_cases(spec: RehearsalSpec, lab: Lab) -> list[dict]:
    """Every invalid integrity item yields no disposition; one runs end to end."""
    structure, y = spec.structure, lab.y
    with np.errstate(all="ignore"):
        preds, _ = sw.expanding_predictions(structure, y)
        table = structure.table.assign(actual=y[structure.headline])
        cases = []
        for item in sorted(e2_decisions.INVALID_ITEMS):
            ev = e2_decisions.evaluate(
                table,
                {arm: preds[arm] for arm in ("blend", "add", "int")},
                {"int_plc": preds["int_plc"], "add_plc": preds["add_plc"]},
                index=structure.index,
                integrity={item},
            )
            cases.append(
                {
                    "case": f"integrity_{item}_gives_no_disposition",
                    "status": ev.status,
                    "disposition": ev.interaction_disposition,
                    "passed": ev.status == "invalid_evaluation"
                    and ev.interaction_disposition is None,
                }
            )
    result = scoring.compute_look(
        structure, y, np.zeros(len(structure.table)), integrity={"blend_rows"}
    )
    decision = result["decision"]
    cases.append(
        {
            "case": "integrity_end_to_end_gives_no_disposition",
            "status": decision["status"],
            "disposition": decision["disposition"],
            "passed": decision["status"] == "invalid_evaluation"
            and decision["disposition"] is None,
        }
    )
    return cases


def stage_cases(spec: RehearsalSpec) -> list[dict]:
    lab = Lab(spec, "stages")
    stale_labels = (
        "history",
        "synthetic-benchmark",
        "supplement-study",
        "measurements",
    )
    cases = []
    with lab.patched():
        env, pins = lab.env, dict(lab.pins)
        verified = look13.verify_stages(env, pins)
        cases.append(
            {
                "case": "verify_stages_accepts_the_toy_set",
                "passed": list(verified) == list(look13.EXPECTED_LABELS),
            }
        )
        missing = {k: v for k, v in pins.items() if k != "supplement-study"}
        cases.append(
            _case(
                "verify_stages_refuses_a_missing_stage",
                lambda: look13.verify_stages(env, missing),
                look13.StageVerificationError,
                "missing.*supplement-study",
            )
        )
        cases.append(
            _case(
                "verify_stages_refuses_an_extra_stage",
                lambda: look13.verify_stages(
                    env, {**pins, "unexpected": pins["history"]}
                ),
                look13.StageVerificationError,
                "extra.*unexpected",
            )
        )

        original = e2.verify_currency

        def dropping(reader, stages, **kwargs):
            report = original(reader, stages, **kwargs)
            report["stages"].pop("history", None)
            return report

        e2.verify_currency = dropping
        try:
            cases.append(
                _case(
                    "verify_stages_refuses_a_silently_skipped_stage",
                    lambda: look13.verify_stages(env, pins),
                    look13.StageVerificationError,
                    "history.*skipped",
                )
            )
        finally:
            e2.verify_currency = original
        for label in stale_labels:
            variant = lab.publish_stages(only=label, stale=label, variant="-stale")
            cases.append(
                _case(
                    f"verify_stages_refuses_a_stale_{label}_stage",
                    lambda variant=variant: look13.verify_stages(
                        env, {**pins, **variant}
                    ),
                    look13.StageVerificationError,
                    "stale",
                )
            )
        key, _ = pins["receipts-summary"]
        cases.append(
            _case(
                "verify_stages_refuses_a_pin_mismatch",
                lambda: look13.verify_stages(
                    env, {**pins, "receipts-summary": (key, "0" * 64)}
                ),
                e2.StageAccessError,
                "",
            )
        )
    return cases


def refusal_cases(spec: RehearsalSpec) -> list[dict]:
    """Refusals that never reach an outcome loader; each in its own fresh lab."""
    cases = []

    lab = Lab(spec, "no-authorization")
    lab.declared()
    with lab.patched():
        cases.append(
            _case(
                "score_without_authorization_is_refused",
                lambda: look13.score(lab.env),
                PermissionError,
                "--authorized",
                lab=lab,
                ledger_looks=12,
            )
        )

    lab = Lab(spec, "no-declaration")
    with lab.patched():
        look13.preflight(lab.env)
        cases.append(
            _case(
                "score_without_a_declaration_is_refused",
                lambda: look13.score(lab.env, authorized=True),
                look13.DeclarationError,
                "not written",
                lab=lab,
                ledger_looks=12,
            )
        )
        look13.declare(lab.env, authorized=True)  # written, never committed
        for path in spec.module_paths:
            lab.head[path] = (spec.repo_root / path).read_bytes()
        cases.append(
            _case(
                "score_without_a_committed_declaration_is_refused",
                lambda: look13.score(lab.env, authorized=True),
                look13.DeclarationError,
                "not committed",
                lab=lab,
                ledger_looks=12,
            )
        )

    lab = Lab(spec, "ledger-13")
    lab.declared()
    lab.append_look(
        {
            "run_id": "rehearsal-filler",
            "commit": REHEARSAL_COMMIT,
            "family": "other-13",
            "arm": "arm",
        },
        13,
    )
    with lab.patched():
        cases.append(
            _case(
                "score_with_a_thirteenth_look_already_present_is_refused",
                lambda: look13.score(lab.env, authorized=True),
                ValueError,
                "Expected 12",
                lab=lab,
                ledger_looks=13,
            )
        )

    lab = Lab(spec, "ledger-11", seed_looks=11)
    with lab.patched():
        cases.append(
            _case(
                "preflight_with_eleven_looks_is_refused",
                lambda: look13.preflight(lab.env),
                e2.PreflightError,
                "exactly 12",
                lab=lab,
                ledger_looks=11,
            )
        )

    module = spec.module_paths[0]
    lab = Lab(spec, "drift-module")
    lab.declared()
    lab.head[module] = b"# an older committed version\n"
    with lab.patched():
        cases.append(
            _case(
                "declaration_drift_in_a_module_is_refused",
                lambda: look13.score(lab.env, authorized=True),
                look13.DeclarationError,
                re.escape(module),
                lab=lab,
                ledger_looks=12,
            )
        )

    lab = Lab(spec, "drift-config")
    lab.declared()
    spec.canonical.refuse(lab.config_path)
    lab.config_path.write_text(lab.config_path.read_text() + "\n")
    with lab.patched():
        cases.append(
            _case(
                "declaration_edited_after_commit_is_refused",
                lambda: look13.score(lab.env, authorized=True),
                look13.DeclarationError,
                "not committed",
                lab=lab,
                ledger_looks=12,
            )
        )

    lab = Lab(spec, "drift-constants")
    lab.declared()
    config = json.loads(lab.config_path.read_text())
    config["constants"]["delta"] = 0.05
    lab.config_path.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n")
    lab.commit_config()
    with lab.patched():
        cases.append(
            _case(
                "declaration_with_edited_constants_is_refused",
                lambda: look13.score(lab.env, authorized=True),
                look13.DeclarationError,
                "differs",
                lab=lab,
                ledger_looks=12,
            )
        )

    lab = Lab(spec, "loaders")
    lab.declared()
    registered_before = {
        "family": look13.FAMILY,
        "arm": look13.ARM,
        "look_count": look13.EXPECTED_LOOK,
    }
    for name, loader, args in (
        ("real_headline_loader", look13.load_headline_targets, (lab.root, None)),
        ("real_v5_loader", look13.load_v5_team_points, (lab.root, {})),
        (
            "real_headline_loader_with_an_earlier_look",
            look13.load_headline_targets,
            (lab.root, {**registered_before, "look_count": 12}),
        ),
        (
            "rehearsal_headline_loader",
            lab.env.headline_loader,
            (lab.root, {"family": "other"}),
        ),
    ):
        cases.append(
            _case(
                f"{name}_without_the_registered_look_is_refused",
                lambda loader=loader, args=args: loader(*args),
                PermissionError,
                "registered look 13",
                lab=lab,
                ledger_looks=12,
                loader_calls=None,
            )
        )
    return cases


# ------------------------------------------------------------------ the rehearsal
def _pipeline_record(lab: Lab, prefix: str) -> dict:
    """The decision-relevant fields of the registered scoring outputs."""
    read = lambda name: json.loads(lab.storage.output.read(f"{prefix}{name}"))  # noqa: E731
    return {**read("evaluation.json"), **read("decision.json")}


def _supplement_record(spec: RehearsalSpec) -> dict:
    record, _ = sw.simulate_supplement(
        spec.structure,
        spec.calibration,
        sw.signal_table(spec.structure, spec.calibration),
        spec.scenario,
        spec.replicate,
        oracle_draws=2,
        procedures=("E",),
    )
    return record["E"]


def _main_run(spec: RehearsalSpec) -> tuple[dict, list[dict]]:
    lab = Lab(spec, "main")
    with lab.patched():
        look13.preflight(lab.env)
        look13.declare(lab.env, authorized=True)
        lab.commit_config()
        scored = look13.score(lab.env, authorized=True)
        reported = look13.report(lab.env)
        looks = lab.looks()
        prefix = looks[-1]["metadata"]["output_prefix"]
        pipeline = _pipeline_record(lab, prefix)
        decision = scored["decision"]
        supplement = _supplement_record(spec)
        compared = {k: _json_round_trip(supplement.get(k)) for k in COMPARED}
        realized = {k: _json_round_trip(pipeline.get(k)) for k in COMPARED}
        mismatched = sorted(k for k in COMPARED if compared[k] != realized[k])
        calls = [list(c) for c in lab.calls]
        run = {
            "scenario": spec.scenario.id,
            "replicate": spec.replicate,
            "intended": dict(spec.intended),
            "realized": {k: decision[k] for k in spec.intended},
            "disposition": decision["disposition"],
            "additive_label": decision["additive_label"],
            "branch_matches_intended": all(
                decision[k] == v for k, v in spec.intended.items()
            ),
            "pipeline_matches_supplement": not mismatched,
            "mismatched_fields": mismatched,
            "compared_fields": list(COMPARED),
            "report_reproduced": bool(reported["reproduced"])
            and reported["output_sha256"] == scored["output_sha256"],
            "output_sha256": scored["output_sha256"],
            "loader_calls": calls,
            "loaders_after_registration": bool(calls)
            and all(n == 13 for _, n in calls),
            "rehearsal_ledger_looks": len(looks),
            "first_fold_trains_on_every_training_row": _first_fold_ok(lab, prefix),
        }
    cases = []
    # report must refuse a changed input, then a tampered stored output (in that order)
    with lab.patched():
        lab.v5_shift = 0.5
        cases.append(
            _case(
                "report_after_a_changed_input_is_refused",
                lambda: look13.report(lab.env),
                ValueError,
                "does not reproduce",
                lab=lab,
                ledger_looks=13,
                loader_calls=None,
            )
        )
        lab.v5_shift = 0.0
        cases.append(
            _case(
                "second_scoring_is_refused",
                lambda: look13.score(lab.env, authorized=True),
                ValueError,
                "second scoring",
                lab=lab,
                ledger_looks=13,
                loader_calls=None,
            )
        )
        target = spec.canonical.refuse(lab.output_dir / prefix / "decision.json")
        target.write_bytes(b"{}")
        cases.append(
            _case(
                "report_after_tampering_with_an_output_is_refused",
                lambda: look13.report(lab.env),
                ValueError,
                "",
                lab=lab,
                ledger_looks=13,
                loader_calls=None,
            )
        )
    cases.extend(integrity_cases(spec, lab))
    return run, cases


def _first_fold_ok(lab: Lab, prefix: str) -> bool:
    folds = json.loads(lab.storage.output.read(f"{prefix}folds.json"))
    training_rows = int(lab.spec.structure.train.sum())
    return folds[0]["season"] == core.SEASONS_HEADLINE[0] and (
        folds[0]["n_train"] == training_rows
    )


def rehearse(spec: RehearsalSpec) -> dict:
    """The full rehearsal; writes receipts under `spec.work_dir/rehearsal`; returns them."""
    started = time.perf_counter()
    canonical = spec.canonical
    before = canonical_snapshot(spec.canonical_ledger_dir, spec.conf_dir)
    canonical.refuse(spec.rehearsal_dir / "lab")
    canonical.refuse(spec.rehearsal_dir / "receipt.json")
    run, cases = _main_run(spec)
    cases = [*guard_cases(spec), *refusal_cases(spec), *cases, *stage_cases(spec)]
    after = canonical_snapshot(spec.canonical_ledger_dir, spec.conf_dir)
    unchanged = before == after
    all_passed = all(c["passed"] for c in cases)
    ok = bool(
        all_passed
        and unchanged
        and run["branch_matches_intended"]
        and run["pipeline_matches_supplement"]
        and run["report_reproduced"]
        and run["loaders_after_registration"]
        and run["first_fold_trains_on_every_training_row"]
        and run["rehearsal_ledger_looks"] == look13.EXPECTED_LOOK
    )
    receipt = {
        "rehearsal": True,
        "synthetic": True,
        "structure_content_sha256": spec.structure.sha256,
        "structure_rows": int(spec.structure.n_rows),
        "run": run,
        "canonical": {
            "before": before,
            "after": after,
            "unchanged": unchanged,
            "ledger_still_twelve_looks": (
                after["ledger_looks"] == look13.LOOKS_BEFORE
                if spec.canonical_ledger_dir
                else None
            ),
        },
        "cases": cases,
        "all_cases_passed": all_passed,
        "ok": ok,
    }
    spec.rehearsal_dir.mkdir(parents=True, exist_ok=True)
    (spec.rehearsal_dir / "receipt.json").write_bytes(
        syn.canonical_bytes(syn.plain(receipt))
    )
    (spec.rehearsal_dir / "runtime.json").write_bytes(
        syn.canonical_bytes({"wall_seconds": time.perf_counter() - started})
    )
    return receipt


# ------------------------------------------------------------------ command line
def _flag(text: str) -> bool:
    if text.lower() not in ("true", "false"):
        raise argparse.ArgumentTypeError("expected true or false")
    return text.lower() == "true"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--lab-root", default=os.environ.get("CFB_LAB_LOCAL_ROOT"))
    parser.add_argument("--work-dir")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser(
        "rehearse", help="the end-to-end rehearsal and fault cases"
    )
    run.add_argument("--scenario", default=DEFAULT_SCENARIO)
    run.add_argument("--replicate", type=int, default=1)
    run.add_argument("--intended-s-int", type=_flag, default=DEFAULT_INTENDED["S_int"])
    run.add_argument("--intended-s-add", type=_flag, default=DEFAULT_INTENDED["S_add"])
    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.lab_root:
        parser.error("--lab-root is required (or set CFB_LAB_LOCAL_ROOT)")
    os.environ["CFB_LAB_LOCAL_ROOT"] = args.lab_root
    spec = real_spec(
        args.lab_root,
        args.work_dir,
        scenario=args.scenario,
        replicate=args.replicate,
        intended={"S_int": args.intended_s_int, "S_add": args.intended_s_add},
    )
    receipt = rehearse(spec)
    print(
        json.dumps(
            syn.plain(
                {k: receipt[k] for k in ("ok", "all_cases_passed", "run", "canonical")}
            ),
            indent=2,
        )
    )
    raise SystemExit(0 if receipt["ok"] else 1)


if __name__ == "__main__":
    main()
