"""The one-time Phase F lifecycle: lock, journal, retrieval records and result bundle.

Order of a scoring run (contract section 3.5):

    lock -> authority and scope -> preflight (markers, declaration, code, dependencies,
    self-check, ledger) -> intent -> read -> hash, schema, keys, identity -> claim the
    started marker -> ledger look -> decode points -> "comparison_starting" -> decide ->
    persist decisions and scored games -> persist sensitivity -> receipt

There is no retry and no recovery: nothing here removes, replaces or bypasses a marker.
From the first restricted read onward a failure carries only the stage, the exception
type and the source file and line, never a message or a traceback with values.

Lab layout under `ratings-lab/v1/phase-f/`:

    lock                                  process lock, released when the process dies
    retrievals/NNNNNN-intent.json         written before the read
    retrievals/NNNNNN-receipt.json        size, observed SHA-256 and status
    journal/<attempt>/NN-<stage>.json     create-once stage records
    <run_id>/started.json                 the exclusive claim (unique nonce)

Result bundle (`<run_id>/`), all that a readout may consume:

    decisions.json        every value of `machinery.decide`: population, hypotheses
                          (gain, ci95, se, p, p_holm, passes), gates (pooled MAEs),
                          probability, label, eligibility, outcome alignment
    scored_games.parquet  one row per scored FBS game in evaluation order: keys, week,
                          g, sigmas, every model's margin and total, both win
                          probabilities, final points in the declared orientation, and
                          home_team, away_team, home_id, away_id, neutral_site
    sensitivity.json      `machinery.report` (game-level and team-clustered intervals,
                          SPA, MCS)
    scoring.json          the receipt: run id, commit, look count, declaration hash,
                          spec (replicates and seed) and each file's SHA-256

A gain is the mean of `|v5_t - actual_t| - |model_t - actual_t|` over the rows of
`scored_games.parquet` in order, with blocks `season * 100 + week` and
`scoring.block_index_matrix(blocks, spec.replicates, spec.seed)`. A missing receipt
does not lose the file hashes: the "decisions_persisted" and "sensitivity_persisted"
journal records hold them too.
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import subprocess
import tempfile
import traceback
import uuid
import warnings
from collections.abc import Callable, Mapping
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path

# R2LabStore imports boto3 lazily; importing it here binds it in the closure
import boto3  # noqa: F401
import numpy as np
import pandas as pd

from cks_picks_cfb.ops.credential_scope import SCOPE_ENV_VAR, SCOPES
from cks_picks_cfb.ratings_lab import ledger
from cks_picks_cfb.ratings_lab.artifacts import (
    LocalLabStore,
    R2LabStore,
    ReadOnlySource,
    ResearchStorage,
    sha256,
)
from scripts.research import e2_feasibility as e2
from scripts.research import phase_f_binding as binding
from scripts.research import phase_f_controls as controls
from scripts.research import phase_f_fits as fits
from scripts.research import phase_f_machinery as machinery
from scripts.research import phase_f_outcomes as outcome_loader
from scripts.research import phase_f_teams_frame as teams_frame

LAKE_SCOPE = "lake-read"
LAKE_CREDENTIALS = (
    "CFB_R2_LAKE_READ_ACCOUNT_ID",
    "CFB_R2_LAKE_READ_ACCESS_KEY",
    "CFB_R2_LAKE_READ_SECRET_KEY",
)
LAKE_BUCKET_VARIABLES = tuple(
    n for n in SCOPES[LAKE_SCOPE].dotenv_names if n.endswith("_BUCKET")
)
RECEIPT_SCHEMA = "phase_f_scoring_receipt_v1"
RESULT_FILES = ("decisions.json", "scored_games.parquet", "sensitivity.json")
ROOT = machinery.PHASE_F_ROOT
#: The checkout this code runs from; failure records name the deepest frame inside it.
CODE_ROOT = Path(__file__).resolve().parents[2]

Emit = Callable[[str, str | None], None]


class AttemptError(RuntimeError):
    """A failure after a restricted read: stage, type and location only."""

    def __init__(self, stage: str, error: str, file: str, line: int):
        super().__init__(f"stage={stage} type={error} at {file}:{line}")
        self.stage, self.error, self.file, self.line = stage, error, file, line


class LockedError(machinery.PhaseFError):
    """Another Phase F process holds the lock."""


# ------------------------------------------------------------------ data access
class LakeReader:
    """Read-only lake access under the `lake-read` scope. There is no default."""

    def __init__(
        self, bucket_variable: str, environ: Mapping[str, str] | None = None
    ) -> None:
        env = os.environ if environ is None else environ
        if env.get(SCOPE_ENV_VAR) != LAKE_SCOPE:
            raise PermissionError(f"the lake reader needs {SCOPE_ENV_VAR}={LAKE_SCOPE}")
        if bucket_variable not in LAKE_BUCKET_VARIABLES:
            raise PermissionError(
                f"the bucket variable must be one of {LAKE_BUCKET_VARIABLES}"
            )
        names = (*LAKE_CREDENTIALS, bucket_variable)
        if missing := [n for n in names if not env.get(n)]:
            raise PermissionError(f"the lake reader lacks {', '.join(missing)}")
        account, access, secret = (env[n] for n in LAKE_CREDENTIALS)
        self._store = R2LabStore(
            bucket=env[bucket_variable],
            account=account,
            access=access,
            secret=secret,
        )

    def read_bytes(self, uri: str) -> bytes:
        return self._store.read(uri)


# ------------------------------------------------------------------ lab
def lab_storage(lab_root: str | Path) -> ResearchStorage:
    """A local laboratory's storage: `source/` read-only, `output/` create-once."""
    lab = Path(lab_root)
    if not (lab / "output").is_dir():
        raise machinery.PhaseFError(f"{lab} is not a laboratory: it has no output/")
    return ResearchStorage(
        ReadOnlySource(LocalLabStore(lab / "source")), LocalLabStore(lab / "output")
    )


def lab_sources(
    repo_root: str | Path,
    lab_root: str | Path,
    forecast_dir: str | Path,
    inputs_dir: str | Path,
    registration: machinery.Registration = machinery.REGISTERED,
) -> machinery.DeclarationSources:
    """The local lab's storage, with each frozen-fit directory found by its registered
    manifest hash, so no prefix is ever typed."""
    storage = lab_storage(lab_root)
    root = storage.output.root
    prefixes = []
    for key, name in (
        ("frozen_fits_manifest_sha256", fits.MANIFEST),
        ("control_fits_manifest_sha256", controls.MANIFEST),
    ):
        found = [
            p.parent.relative_to(root).as_posix()
            for p in (root / fits.FITS_ROOT).glob(f"*/{name}")
            if sha256(p.read_bytes()) == registration.input_sha256[key]
        ]
        if len(found) != 1:
            raise machinery.PhaseFError(
                f"{len(found)} frozen-fit directories match the registered {key}"
            )
        prefixes.append(found[0])
    return machinery.DeclarationSources(
        Path(repo_root), storage, *prefixes, Path(forecast_dir), Path(inputs_dir)
    )


@contextmanager
def _locked(storage: ResearchStorage):
    path = storage.output.root / ROOT / "lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise LockedError("another Phase F process holds the lock") from None
        yield


def _require_no_marker(storage: ResearchStorage) -> None:
    base = storage.output.root / ROOT
    if any(base.glob("*/started.json")) or any(base.glob("*/scoring.json")):
        raise machinery.RepeatEvaluationError(
            "Phase F already started or completed its one scoring"
        )


def _plain(value):
    if isinstance(value, (np.generic, np.ndarray)):
        return value.tolist()
    raise TypeError(f"{type(value).__name__} is not JSON serialisable")


def _json(value) -> bytes:
    # NaN is allowed: a computed result is final and must not be lost to its encoding
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), default=_plain
    ).encode()


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _git(repo_root: Path, *args: str) -> bytes:
    return subprocess.run(
        ["git", *args], cwd=repo_root, check=True, capture_output=True
    ).stdout


class _Journal:
    """Create-once stage records of one attempt, and its numbered retrieval records."""

    def __init__(self, storage: ResearchStorage, emit: Emit):
        self.storage, self.emit = storage, emit
        self.attempt = uuid.uuid4().hex
        self.stage = "preflight"
        self.restricted = False  # true once a restricted read has been announced
        self.warnings: list[dict] = []
        self._records = 0

    def write(self, key: str, data: bytes) -> str:
        return self.storage.write(key=f"{ROOT}/{key}", data=data).sha256

    def record(self, name: str, **fields) -> None:
        self._records += 1
        self.write(
            f"journal/{self.attempt}/{self._records:02d}-{name}.json",
            _json(
                {
                    "stage": name,
                    "attempt": self.attempt,
                    "recorded_at": _now(),
                    "warnings": self.warnings,
                    **fields,
                }
            ),
        )

    def done(self, name: str, digest: str | None = None, **fields) -> None:
        self.record(name, **({"sha256": digest} if digest else {}), **fields)
        self.emit(name, digest)

    def retrieve(self, reader, uri: str, expected_sha256: str | None) -> bytes:
        """One recorded retrieval: the intent before the read, the receipt after it."""
        self.stage = "retrieval"
        directory = self.storage.output.root / ROOT / "retrievals"
        number = len(list(directory.glob("*-intent.json"))) + 1
        name = f"retrievals/{number:06d}"
        self.write(
            f"{name}-intent.json",
            _json(
                {
                    "number": number,
                    "attempt": self.attempt,
                    "uri": uri,
                    "expected_sha256": expected_sha256,
                    "recorded_at": _now(),
                }
            ),
        )
        self.restricted = True
        receipt = {"number": number, "attempt": self.attempt, "uri": uri}
        try:
            raw = reader.read_bytes(uri)
        except BaseException as error:
            receipt |= {"status": "read_error", "error": type(error).__name__}
            self.write(f"{name}-receipt.json", _json(receipt))
            raise
        observed = sha256(raw)
        matches = expected_sha256 is None or observed == expected_sha256
        receipt |= {
            "status": "ok" if matches else "hash_mismatch",
            "size": len(raw),
            "observed_sha256": observed,
            "recorded_at": _now(),
        }
        self.write(f"{name}-receipt.json", _json(receipt))
        self.emit("retrieval", observed)
        return raw


class _Recorder:
    """A pin reader that records every retrieval through the journal."""

    def __init__(self, journal: _Journal, reader, expected: Mapping[str, str]):
        self.journal, self.reader, self.expected = journal, reader, expected

    def read_bytes(self, uri: str) -> bytes:
        return self.journal.retrieve(self.reader, uri, self.expected.get(uri))


def _repo_frame(frames) -> dict:
    """The deepest traceback frame inside the checkout: file and line only."""
    for frame in reversed(frames):
        if relative := binding._repo_path(frame.filename, CODE_ROOT):
            return {"repo_file": relative, "repo_line": frame.lineno}
    return {}


@contextmanager
def _value_free(journal: _Journal):
    """Collect warnings by category and location and silence logging; after a
    restricted read, turn any failure into `AttemptError`."""

    def collect(message, category, filename, lineno, file=None, line=None):
        journal.warnings.append(
            {"category": category.__name__, "file": filename, "line": lineno}
        )

    disabled = logging.root.manager.disable
    with warnings.catch_warnings():
        warnings.simplefilter("always")
        warnings.showwarning = collect
        # a library log line could print a value
        logging.disable(logging.CRITICAL)
        try:
            yield
        except BaseException as error:
            if not journal.restricted:
                raise
            failure = AttemptError(journal.stage, "unknown", "unknown", 0)
            try:
                # nothing here, an interrupt included, may let `error` be shown
                with suppress(BaseException):
                    frames = traceback.extract_tb(error.__traceback__)
                    failure = AttemptError(
                        journal.stage,
                        type(error).__name__,
                        frames[-1].filename,
                        frames[-1].lineno,
                    )
                    journal.record(
                        "failed",
                        failed_stage=failure.stage,
                        error=failure.error,
                        file=failure.file,
                        line=failure.line,
                        **_repo_frame(frames),
                    )
            finally:
                raise failure from None
        finally:
            logging.disable(disabled)


# ------------------------------------------------------------------ declaration (E)
def declare(
    sources: machinery.DeclarationSources,
    reader: teams_frame.PinReader,
    output: str | Path,
    *,
    authorization: str,
    registration: machinery.Registration = machinery.REGISTERED,
    emit: Emit = lambda stage, digest: None,
) -> str:
    """Build the declaration with every pin read recorded and write it create-once;
    returns the file's SHA-256."""
    if authorization != machinery.DECLARE_AUTHORIZATION_TEXT:
        raise machinery.AuthorizationError(
            f'declaring needs the exact text "{machinery.DECLARE_AUTHORIZATION_TEXT}"'
        )
    output = Path(output)
    with _locked(sources.storage):
        _require_no_marker(sources.storage)
        if output.exists() or not os.access(output.parent, os.W_OK):
            raise machinery.DeclarationError(f"{output} cannot be created")
        pins = teams_frame.schedule_pin_refs(
            json.loads((Path(sources.inputs_dir) / "manifest.json").read_bytes()),
            Path(sources.repo_root) / teams_frame.REVISION_DIR_PATH,
        )
        journal = _Journal(sources.storage, emit)
        recorder = _Recorder(
            journal, reader, {p["uri"]: p["sha256"] for p in pins.values()}
        )
        with _value_free(journal):
            declaration = machinery.build_declaration(
                sources,
                recorder,
                authorization=authorization,
                registration=registration,
            )
            journal.stage = "declaration_write"
            raw = machinery.declaration_bytes(declaration)
            with output.open("xb") as handle:
                handle.write(raw)
            journal.done("declaration_written", sha256(raw))
    return sha256(raw)


# ------------------------------------------------------------------ scoring (F)
def _require_ledger_ready(
    storage: ResearchStorage,
    declaration: Mapping,
    registration: machinery.Registration,
) -> None:
    """The ledger chain is still the declared one and its directory takes a new file."""
    declared = declaration["ledger"]
    protocol_id = declared["protocol_id"]
    if machinery._ledger(storage, protocol_id, registration) != declared:
        raise machinery.DeclarationError("the ledger differs from the declaration")
    directory = storage.output.root / Path(ledger._key(protocol_id, 1)).parent
    with tempfile.TemporaryFile(dir=directory):
        pass


def score(
    declaration_path: str | Path,
    sources: machinery.DeclarationSources,
    reader: teams_frame.PinReader,
    *,
    authorization: str,
    registration: machinery.Registration = machinery.REGISTERED,
    emit: Emit = lambda stage, digest: None,
) -> dict:
    """Score once. Returns the run id and the receipt's SHA-256, never a result."""
    if authorization != machinery.AUTHORIZATION_TEXT:
        raise machinery.AuthorizationError(
            f'score needs the exact text "{machinery.AUTHORIZATION_TEXT}"'
        )
    with _locked(sources.storage):
        _require_no_marker(sources.storage)
        declaration, _, games = machinery.verify_declaration(
            declaration_path, sources, registration=registration
        )
        root = Path(sources.repo_root)
        commit = _git(root, "rev-parse", "HEAD").decode().strip()
        protocol = _git(root, "show", f"{commit}:{machinery.PROTOCOL_YAML_PATH}")
        journal = _Journal(sources.storage, emit)
        with _value_free(journal):
            receipt_sha = _attempt(
                journal,
                declaration,
                sha256(Path(declaration_path).read_bytes()),
                games,
                reader,
                registration,
                commit,
                protocol,
            )
    return {"run_id": machinery.run_id(declaration), "receipt_sha256": receipt_sha}


def _attempt(
    journal: _Journal,
    declaration: Mapping,
    declaration_sha: str,
    games: pd.DataFrame,
    reader,
    registration: machinery.Registration,
    commit: str,
    protocol: bytes,
) -> str:
    """Everything from the first write to the receipt; see the module docstring."""
    storage, spec = journal.storage, registration.spec
    rid = machinery.run_id(declaration)
    look = registration.prior_looks + 1
    source = outcome_loader.OutcomeSource.from_dict(declaration["outcome_source"])
    declared = machinery.declared_teams(declaration)
    game_ids = games.game_id.tolist()
    journal.done("preflight_passed", declaration_sha, commit=commit)  # lab is writable

    finals = journal.retrieve(reader, source.finals_uri, source.finals_sha256)
    outcome_loader.verify_bytes(finals, source.finals_sha256, "finals")
    schedule_raw = journal.retrieve(reader, source.schedule_uri, source.schedule_sha256)
    outcome_loader.verify_bytes(schedule_raw, source.schedule_sha256, "schedule")

    journal.stage = "input_checks"
    outcome_loader.check_finals_schema(finals)
    outcome_loader.check_schedule_schema(schedule_raw)
    outcome_loader.preflight_keys(spec, finals, game_ids)
    schedule = outcome_loader.load_schedule_identity(schedule_raw)
    # identity alignment without points: zeros stand in for every score
    outcome_loader.align_outcomes(
        pd.DataFrame({"game_id": game_ids, "home_points": 0, "away_points": 0}),
        schedule,
        declared,
    )
    # a ledger problem found at append time would spend the attempt for nothing
    _require_ledger_ready(storage, declaration, registration)
    journal.done("inputs_verified")

    journal.stage = "marker_claim"
    try:
        marker = journal.write(
            f"{rid}/started.json",
            _json(
                {
                    "run_id": rid,
                    "commit": commit,
                    "declaration_sha256": declaration_sha,
                    "attempt": journal.attempt,
                    # unique bytes: a second writer always conflicts
                    "nonce": uuid.uuid4().hex,
                }
            ),
        )
    except ValueError as error:
        raise machinery.RepeatEvaluationError(f"{rid} is already claimed") from error
    journal.done("marker_claimed", marker)

    journal.stage = "ledger_append"
    entry = ledger.append(
        storage,
        ledger.LedgerEntry(
            run_id=rid,
            commit=commit,
            protocol_hash=sha256(protocol),
            family=machinery.FAMILY,
            arm=machinery.ARM,
            look_count=look,
            protocol_id=declaration["ledger"]["protocol_id"],
            metadata={"declaration_sha256": declaration_sha},
        ),
        protocol_reader=lambda _commit: protocol,
    )
    journal.done("ledger_appended", entry.sha256)

    journal.stage = "decode"
    aligned = outcome_loader.align_outcomes(
        outcome_loader.load_outcomes(spec, finals, game_ids), schedule, declared
    )
    journal.done("outcomes_decoded")

    journal.stage = "comparison"
    journal.done("comparison_starting")
    decisions, sample = machinery.decide(
        spec,
        games,
        aligned.points.assign(season=spec.season),
        declaration,
        aligned.swapped_game_ids,
        registration=registration,
    )

    journal.stage = "persist_decisions"
    files = {}
    files["decisions.json"] = journal.write(f"{rid}/decisions.json", _json(decisions))
    scored = sample.frame.merge(
        declared[["game_id", "home_id", "away_id", "neutral_site"]],
        on="game_id",
        how="left",
        validate="1:1",
    )
    files["scored_games.parquet"] = journal.write(
        f"{rid}/scored_games.parquet", e2.parquet_bytes(scored)
    )
    journal.done("decisions_persisted", files=files)

    journal.stage = "sensitivity"
    files["sensitivity.json"] = journal.write(
        f"{rid}/sensitivity.json", _json(machinery.report(sample))
    )
    journal.done("sensitivity_persisted", files["sensitivity.json"])

    journal.stage = "receipt"
    receipt = journal.write(
        f"{rid}/scoring.json",
        _json(
            {
                "schema": RECEIPT_SCHEMA,
                "run_id": rid,
                "commit": commit,
                "look_count": look,
                "declaration_sha256": declaration_sha,
                "spec": spec.to_dict(),
                "files": files,
            }
        ),
    )
    journal.done("receipt_persisted", receipt)
    return receipt


def verify_receipt(storage: ResearchStorage, run_id: str) -> dict:
    """The receipt of a completed run, once every result file matches it; reads only
    the lab."""
    base = f"{ROOT}/{run_id}"
    receipt = json.loads(storage.output.read(f"{base}/scoring.json"))
    if receipt.get("schema") != RECEIPT_SCHEMA or set(receipt["files"]) != set(
        RESULT_FILES
    ):
        raise machinery.PhaseFError("unknown or incomplete scoring receipt")
    for name, digest in receipt["files"].items():
        if sha256(storage.output.read(f"{base}/{name}")) != digest:
            raise machinery.PhaseFError(f"stored {name} does not match its receipt")
    return receipt
