"""Deterministic, read-only inventory of the frozen 2026 holdout (Task 4).

Inventory only: this script never evaluates a candidate, never generates a forecast
or residual, and never reads a held-out outcome. Finals are referenced by their
pinned hash and object stamp; the schedule is read for game identity columns only
and quotes for identity and capture stamps only. Everything is read from pinned
objects (hash-verified) and repository history, so no provider is called.

Outputs (canonical, so two runs over the same pins produce identical bytes):

``export_manifest.json``
    Every pinned input of the lineage (URI, raw SHA-256, role) plus the model pins.
``inventory.json`` and ``inventory.md``
    Lineage (with the explicitly excluded manifests), the Week 0-15 coverage table,
    per-input availability timing against each week's cutoff, the lineage and
    exposure audit, and the verdict.
``SHA256SUMS``
    Hashes of the three files above.

With ``--recovery`` the inventory also validates a dated recovery file (Week 7 and
Week 14 evidence, ``docs/plans/2026-12-20/v6-path-to-confirmation.md``, R1) and writes
``evidence_<date>.json``: per input a checked proof or a rejection, and per week a
determination of verified or excluded. Without ``--recovery`` the outputs are unchanged.

Verdict states (``docs/plans/2026-12-20/v6-completion-contract.md``, Task 4): the
inventory is "complete" once the table is filled; "confirmation-eligible" needs
every football input of every week to carry proof it existed at the week's cutoff,
otherwise "confirmation blocked" names the weeks and inputs. Missing market coverage
never blocks. Whether to proceed with a reduced population (D7) is the owner's call.

Run::

    uv run python scripts/research/export_2026_holdout.py \\
        --output-dir ~/cfb_ratings_lab_v6/output/holdout-2026
"""

from __future__ import annotations

import argparse
import io
import json
import re
import subprocess
import sys
from pathlib import Path

import pandas as pd

from cks_picks_cfb.season.inputs import read_ref
from cks_picks_cfb.season.manifest import canonical, sha, utc, validate_revision

SEASON_DIR = Path("conf/season/2026")
REPOSITORY = Path(__file__).resolve().parents[2]
OUTCOMES = "finals"
EARLY_WEEK_LINES = ("market_quotes", "historical_lines")
WEEKS = tuple(range(16))
FINAL_CLOSE = "w16_v1"
LINEAGE_END = (16, 1)
MANIFEST = re.compile(r"w(\d+)_v(\d+)")
EXCLUDED = {
    "w16_epa_v1": "descriptive cfbfastR EPA revision; predictions, ratings and grades identical to w16_v1",
    "w16_epa_v2": "descriptive cfbfastR EPA revision; predictions, ratings and grades identical to w16_v1",
}
#: The only columns ever read from a pinned table. No score, rating or label column.
SCHEDULE_COLUMNS = (
    "game_id",
    "season",
    "season_type",
    "week",
    "home_classification",
    "away_classification",
    "kickoff_utc",
)
QUOTE_COLUMNS = ("game_id", "quote_id", "captured_at", "__captured_at")


class PinError(RuntimeError):
    """A pinned input does not resolve; the inventory stops and keeps the evidence."""

    def __init__(self, manifest: str, name: str, uri: str, reason: str) -> None:
        super().__init__(f"{manifest}:{name} ({uri}): {reason}")
        self.evidence = {
            "manifest": manifest,
            "input": name,
            "uri": uri,
            "reason": reason,
        }


# --------------------------------------------------------------------------- lineage


def select_lineage(names) -> tuple[list[str], dict[str, str]]:
    """Manifests of the V5 record through ``w16_v1``, and the excluded ones with why.

    An unrecognized name raises rather than silently joining or leaving the record.
    """
    included, excluded = [], {}
    for name in names:
        if name in EXCLUDED:
            excluded[name] = EXCLUDED[name]
            continue
        match = MANIFEST.fullmatch(name)
        if not match:
            raise ValueError(f"manifest is neither in the lineage nor excluded: {name}")
        if tuple(map(int, match.groups())) > LINEAGE_END:
            raise ValueError(f"manifest is past the final close {FINAL_CLOSE}: {name}")
        included.append(name)
    if FINAL_CLOSE not in included:
        raise ValueError(f"final close manifest {FINAL_CLOSE} is missing")
    return sorted(
        included, key=lambda n: tuple(map(int, MANIFEST.fullmatch(n).groups()))
    ), dict(sorted(excluded.items()))


def last_week(revision: dict) -> int:
    return max(int(week) for week in revision["pre_week_cutoffs"])


def week_sources(revisions: dict[str, dict]) -> dict[int, dict]:
    """Per forecast week, the manifest whose newest declared cutoff is that week.

    Where several revisions share the week, the last one is the record. A week with
    no such manifest (Weeks 0-6) is only pinned retrospectively, by the earliest
    manifest that declares its cutoff; those rows are marked ``retrospective``.
    """
    ordered = sorted(
        revisions, key=lambda n: tuple(map(int, MANIFEST.fullmatch(n).groups()))
    )
    sources = {}
    for week in WEEKS:
        own = [n for n in ordered if last_week(revisions[n]) == week]
        if own:
            sources[week] = {"manifest": own[-1], "retrospective": False}
            continue
        later = [n for n in ordered if str(week) in revisions[n]["pre_week_cutoffs"]]
        if not later:
            raise ValueError(f"no manifest declares a Week {week} cutoff")
        sources[week] = {"manifest": later[0], "retrospective": True}
    return sources


# ---------------------------------------------------------------------------- guards


def cutoff_findings(revision: dict, reader=None) -> dict:
    """Findings about when a manifest and its quotes were stamped (never raises)."""
    captured = utc(revision["captured_at"])
    last = max(utc(value) for value in revision["pre_week_cutoffs"].values())
    findings = {"captured_after_newest_cutoff": bool(captured > last)}
    if reader is not None and "market_quotes" in revision["inputs"]:
        raw = read_ref(reader, revision["inputs"]["market_quotes"])
        stamps = pd.read_parquet(io.BytesIO(raw), columns=["captured_at"])
        findings["quotes_stamped_after_capture"] = int(
            stamps.captured_at.map(utc).gt(captured).sum()
        )
    return findings


def _entry(name: str, ref: dict, role: str) -> dict:
    return {"name": name, "role": role, "sha256": ref["sha256"], "uri": ref["uri"]}


def role_of(name: str) -> str:
    if name == OUTCOMES:
        return "outcomes"
    return "early_week_lines" if name in EARLY_WEEK_LINES else "pre_kickoff_input"


def manifest_section(name: str, raw: bytes, reader=None) -> dict:
    revision = json.loads(raw)
    validate_revision(revision)
    inputs = [_entry(key, ref, role_of(key)) for key, ref in revision["inputs"].items()]
    if "score_reconciliation_exceptions" in revision:
        inputs.append(
            _entry(
                "score_reconciliation_exceptions",
                revision["score_reconciliation_exceptions"],
                "pre_kickoff_input",
            )
        )
    return {
        "captured_at": revision["captured_at"],
        "guards": cutoff_findings(revision, reader),
        "inputs": sorted(inputs, key=lambda item: item["name"]),
        "manifest": name,
        "manifest_sha256": sha(raw),
        "pre_week_cutoffs": revision["pre_week_cutoffs"],
        "revision_id": revision["revision_id"],
    }


def build_export(
    manifests: dict[str, bytes],
    model_raw: bytes,
    near_kickoff: list[dict] = (),
    reader=None,
) -> dict:
    model = json.loads(model_raw)
    included, excluded = select_lineage(manifests)
    sections = [manifest_section(n, manifests[n], reader) for n in included]
    pinned = {item["uri"] for s in sections for item in s["inputs"]}
    for capture in near_kickoff:
        if capture["uri"] in pinned:
            raise ValueError(
                f"near-kickoff capture is a pinned input: {capture['uri']}"
            )
    return {
        "analysis_only": {
            "near_kickoff_captures": sorted(near_kickoff, key=lambda c: c["capture_id"])
        },
        "excluded_manifests": excluded,
        "manifests": sections,
        "model": {
            "inputs": [
                _entry(k, v, "model_input") for k, v in sorted(model["inputs"].items())
            ],
            "manifest_sha256": sha(model_raw),
            "model_id": model["model_id"],
        },
        "schema_version": "holdout_export_v2",
    }


# ------------------------------------------------------------------- pinned reading


class PinnedReader:
    """Hash-verified, cached reads of pinned objects plus their object stamps.

    Outcome objects are never fetched: ``stamp`` (metadata only) is all that is read.
    """

    def __init__(self, reader) -> None:
        self.reader = reader
        self._bytes: dict[str, bytes] = {}
        self._stamps: dict[str, str | None] = {}

    def verified(self, manifest: str, name: str, ref: dict) -> bytes:
        uri = ref["uri"]
        try:
            if uri not in self._bytes:
                self._bytes[uri] = read_ref(self.reader, ref)
            return self._bytes[uri]
        except Exception as error:  # a missing object or a changed hash both stop
            raise PinError(manifest, name, uri, f"{type(error).__name__}: {error}")

    def stamp(self, manifest: str, name: str, ref: dict) -> str | None:
        """The object's last-modified time (UTC ISO), or None when it records none."""
        uri = ref["uri"]
        if uri not in self._stamps:
            try:
                modified = self.reader.object_metadata(uri).get("last_modified")
            except Exception as error:
                raise PinError(manifest, name, uri, f"{type(error).__name__}: {error}")
            self._stamps[uri] = utc(modified).isoformat() if modified else None
        return self._stamps[uri]

    def columns(self, manifest: str, name: str, ref: dict, wanted) -> pd.DataFrame:
        raw = self.verified(manifest, name, ref)
        present = [c for c in wanted if c in _schema_names(raw)]
        return pd.read_parquet(io.BytesIO(raw), columns=present)


def _schema_names(raw: bytes) -> list[str]:
    import pyarrow.parquet as pq

    return pq.ParquetFile(io.BytesIO(raw)).schema_arrow.names


def git_blob_times(path: str = "conf/season/2026/score_reconciliation_exceptions.json"):
    """Earliest commit time per content hash of a repository file (history only)."""
    log = subprocess.run(
        ["git", "log", "--reverse", "--format=%H %cI", "--", path],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split("\n")
    times: dict[str, str] = {}
    for line in filter(None, log):
        commit, committed = line.split()
        blob = subprocess.run(
            ["git", "show", f"{commit}:{path}"],
            cwd=REPOSITORY,
            capture_output=True,
            check=True,
        ).stdout
        times.setdefault(sha(blob), utc(committed).isoformat())
    return times


# ---------------------------------------------------------------------------- timing


def timing_row(week, manifest, name, role, stamp, basis, cutoff) -> dict:
    """One input's availability against a week's cutoff. Unproven is never a pass."""
    if stamp is None:
        state, reason = "unverified", "no availability record"
    elif utc(stamp) > utc(cutoff):
        state, reason = "unverified", "stamped after the cutoff"
    else:
        state, reason = "verified", ""
    return {
        "basis": basis,
        "cutoff": cutoff,
        "input": name,
        "manifest": manifest,
        "reason": reason,
        "role": role,
        "stamp": stamp,
        "state": state,
        "week": week,
    }


def football_timing(pins, git_times, week, source, revision, model) -> list[dict]:
    """Timing rows for every football input a week's forecast depends on."""
    cutoff = revision["pre_week_cutoffs"][str(week)]
    name = source["manifest"]
    rows = [
        timing_row(
            week,
            name,
            "revision_manifest",
            "manifest",
            revision["captured_at"],
            "manifest captured_at",
            cutoff,
        )
    ]
    pinned = [
        (key, ref)
        for key, ref in revision["inputs"].items()
        if key not in EARLY_WEEK_LINES
    ] + [(f"model:{key}", ref) for key, ref in model["inputs"].items()]
    for key, ref in sorted(pinned):
        role = "outcomes" if key == OUTCOMES else "football_input"
        if role == "outcomes":
            continue  # outcomes are labels, not forecast-time inputs
        rows.append(
            timing_row(
                week,
                name,
                key,
                role,
                pins.stamp(name, key, ref),
                "object last-modified",
                cutoff,
            )
        )
    exceptions = revision.get("score_reconciliation_exceptions")
    if exceptions:
        rows.append(
            timing_row(
                week,
                name,
                "score_reconciliation_exceptions",
                "football_input",
                git_times.get(exceptions["sha256"]),
                "git commit time (author-asserted)",
                cutoff,
            )
        )
    return rows


# -------------------------------------------------------------------------- quotes


def quote_stamp(frame: pd.DataFrame) -> pd.Series:
    stamps = pd.to_datetime(frame["captured_at"], utc=True, format="mixed")
    if "__captured_at" in frame:
        lake = pd.to_datetime(frame["__captured_at"], utc=True, format="mixed")
        stamps = stamps.where(stamps >= lake, lake)
    return stamps


def quote_coverage(games: pd.DataFrame, quotes: pd.DataFrame, cutoff: str) -> dict:
    """Games with at least one quote stamped by the cutoff and before kickoff.

    A quote stamped after the cutoff is never relabelled; the game stays missing.
    """
    limit = utc(cutoff)
    ids = set(games.game_id)
    week_quotes = quotes[quotes.game_id.isin(ids)].drop_duplicates(
        ["game_id", "quote_id"]
    )
    if week_quotes.empty:
        eligible = week_quotes
    else:
        kickoffs = pd.to_datetime(
            games.set_index("game_id").kickoff_utc, utc=True, format="mixed"
        )
        deadline = (
            week_quotes.game_id.map(kickoffs)
            .pipe(pd.to_datetime, utc=True)
            .clip(upper=limit)
            .fillna(limit)
        )
        eligible = week_quotes[quote_stamp(week_quotes) <= deadline]
    lined = set(eligible.game_id)
    fbs = games.home_classification.eq("fbs") & games.away_classification.eq("fbs")
    return {
        "eligible_quote_ids_sha256": sha(
            canonical(sorted(eligible.quote_id.astype(str)))
        ),
        "fbs_vs_fbs": {
            "lined": int(games[fbs].game_id.isin(lined).sum()),
            "total": int(fbs.sum()),
        },
        "fbs_vs_fcs_or_other": {
            "lined": int(games[~fbs].game_id.isin(lined).sum()),
            "total": int((~fbs).sum()),
        },
        "late_rows_excluded": int(len(week_quotes) - len(eligible)),
    }


# ------------------------------------------------------------------------- exposure

#: Declared components, from the protocol records cited in ``sources``. This is a
#: documentary audit of fitted components, not a code or weight comparison.
FINALIST_COMPONENTS = {
    "Blend": ("v5_forecast", "f3a_ridge_r0", "f3a_ppp_correction"),
    "Stack": (
        "v5_forecast",
        "f3a_ridge_r0",
        "f3a_ppp_correction",
        "e2_additive_layer",
    ),
    "B on the blend": (
        "v5_forecast",
        "f3a_ridge_r0",
        "f3a_ppp_correction",
        "variable_scale_gaussian",
    ),
}
EXPOSED_COMPONENTS = {
    "baseline": ("v5_forecast",),
    "B1s": ("v5_forecast", "stage_intercepts"),
    "B3": ("v5_forecast", "stage_intercepts", "conference_tier_terms"),
    "P1": ("v5_forecast", "fcs_indicator"),
    "P2": ("v5_forecast", "fbs_only_bridge_refit"),
    "P3": ("v5_forecast", "fcs_indicator", "conference_tier_terms"),
    "P4": ("v5_forecast", "fbs_only_bridge_refit", "conference_tier_terms"),
}
AUDIT_SOURCES = (
    "docs/plans/2026-11-12/02-offseason-research-protocol.md (amendments 7, 9, 12 to 17)",
    "docs/plans/2026-11-14/01-v5-baseline-audit-and-analysis-framework.md (steps 4B, population-aware bridge)",
    "docs/plans/2026-12-14/f3-possession-team-score.md (R0, F3-A)",
    "docs/plans/2026-12-18/phase-d-expected-score-selection.md and phase-e-predictive-distributions.md",
    "docs/plans/2026-12-19/e2-feasibility-contract.md (additive layer)",
    "docs/plans/2026-12-20/v6-completion-contract.md (frozen candidates)",
)


def exposure_audit() -> dict:
    exposed = {c for parts in EXPOSED_COMPONENTS.values() for c in parts}
    shared = {
        finalist: sorted(set(parts) & exposed)
        for finalist, parts in FINALIST_COMPONENTS.items()
    }
    return {
        "basis": "documentary: component registry built from the cited records",
        "exposed_candidates": {k: list(v) for k, v in EXPOSED_COMPONENTS.items()},
        "finalists": {k: list(v) for k, v in FINALIST_COMPONENTS.items()},
        "finding": (
            "The only shared component is the V5 forecast: it is the comparator, the "
            "base of every exposed candidate and half of the blend, so it is exposed by "
            "construction. No term added by an exposed candidate (stage intercepts, "
            "conference tier terms, the FCS indicator, the FBS-only bridge refit) is a "
            "component of any finalist, and no 2026 residual enters any finalist fit."
        ),
        "shared_with_exposed": shared,
        "sources": list(AUDIT_SOURCES),
        "unverified_by_this_script": (
            "Component identity is taken from the records above; the script does not "
            "compare fitted coefficients or code."
        ),
    }


def comparator_disclosure() -> dict:
    return {
        "exposed_weeks": "0-15",
        "statement": (
            "Operational V5 forecasts were published weekly on the public site through "
            "the Week 15 final regular-season close, and its 2026 against-the-spread "
            "record is public (docs/status.md). The comparator is therefore exposed for "
            "every week; the 2026 holdout is not a clean test for the comparator."
        ),
        "exposed_candidates_scored": (
            "On 2026-11-15 Weeks 0-6 (329 FBS-vs-FBS games) were scored for the baseline, "
            "B1s, B3 and P1-P4 with zero offsets (protocol amendment 7). They are excluded "
            "as finalists; P3 keeps its 2027 forward test."
        ),
    }


# --------------------------------------------------------------------------- verdict

REMEDIATION = (
    "Recover independent availability evidence for the listed inputs (capture or "
    "ingestion logs, object version history, run artifacts) that proves each existed "
    "by its week's cutoff; with it, rerun this inventory against a new dated pin.",
    "Rebuild the listed inputs for the affected weeks only from raw captures stamped "
    "before each cutoff, under its own contract; no provider call is made by this task.",
    "Owner option D7, a prospective amendment for a reduced population before any 2026 "
    "outcome is accessed, using the contract's template. Not authorized and not a "
    "fallback; this task does not decide it.",
)


def verdict(timing: list[dict], coverage: list[dict]) -> dict:
    blocked: dict[int, list[str]] = {}
    for row in timing:
        if row["state"] != "verified":
            blocked.setdefault(row["week"], []).append(row["input"])
    eligible = not blocked
    return {
        "affected": {
            str(week): sorted(set(inputs)) for week, inputs in sorted(blocked.items())
        },
        "confirmation": "confirmation-eligible" if eligible else "confirmation blocked",
        "d7": "not decided; an owner decision",
        "inventory": "inventory complete"
        if len(coverage) == len(WEEKS)
        else "incomplete",
        "market_coverage": "never blocks",
        "remediation_options": [] if eligible else list(REMEDIATION),
    }


# ------------------------------------------------------------------------- recovery

#: Repository files that read the pinned score exceptions file (or the loaded
#: ``SeasonInputs.score_exceptions``), by what they do with it. A reader not listed here
#: invalidates the verification-only ruling until it is classified.
EXCEPTIONS_READERS = {
    "scripts/analysis/audit_v5_ratings.py": "audit_report",
    "scripts/ops/weekly_automation.py": "writer",
    "scripts/pipeline/build_market_revision.py": "pin_copy",
    "scripts/pipeline/build_season_revision.py": "pin_copy",
    "scripts/pipeline/refresh_score_exceptions.py": "writer",
    "scripts/research/export_2026_holdout.py": "timing_inventory",
    "scripts/research/phase_f_inputs.py": "pin_copy",
    "scripts/research/phase_f_rebuild_spike.py": "pin_integrity",
    "scripts/research/run_score_attribution_investigation.py": "research_report",
    "scripts/research/verify_2026_manifest_pins.py": "pin_integrity",
    # Season release archive: pin copy and integrity checks only, never a forecast.
    "src/cks_picks_cfb/season/archive/builder.py": "pin_copy",  # copies the pinned bytes into the bundle
    "src/cks_picks_cfb/season/archive/contracts.py": "archive_schema",  # names the key; never reads the file
    "src/cks_picks_cfb/season/archive/inventory.py": "pin_integrity",  # resolves pinned bytes by SHA-256
    "src/cks_picks_cfb/season/archive/rehearsal.py": "synthetic_rehearsal",  # docstring mention only
    "src/cks_picks_cfb/season/archive/verifier.py": "pin_integrity",  # checks the pinned array's SHA-256
    "src/cks_picks_cfb/season/inputs.py": "verification_gate",
    "src/cks_picks_cfb/season/manifest.py": "pin_integrity",
    "src/cks_picks_cfb/season/verification.py": "verification_gate",
}
#: Only these may feed a forecast. No reader of the exceptions file is one.
FORECAST_CLASSES = frozenset({"forecast_input"})
EXCEPTIONS_TOKENS = (r"score_reconciliation_exceptions", r"\.score_exceptions\b")
#: Files that only ingest a venue attribute and never feed it to a forecast or display.
VENUE_INGEST_ONLY = ("src/cks_picks_cfb/data/venues.py",)
RULINGS = {
    "verification_only_input": (
        "Owner ruling 2026-12-20 (v6-path-to-confirmation.md, decision 2): an input "
        "proven by code inspection to feed only verification gates carries no forecast "
        "information, so its commit time is not a timing gate. The ruling was made after "
        "the gap was seen and is disclosed as such. It relaxes no timing requirement on "
        "a forecast input."
    ),
    "pin_record_not_forecast_input": (
        "A revision manifest is a record of hash pins and declared cutoffs. It carries no "
        "football content: every pinned input is timed on its own, as the 2026-11-24 "
        "Week 7 resolution requires (football-input timing verified independently). "
        "Its capture stamp is provenance. Disclosed as an interpretation made after the "
        "gap was seen."
    ),
}
RECOVERY_ORDER = {"reproduction": 0, "earlier_version": 0, "ruling": 1}
#: Cutoffs must trail the previous week's last kickoff by this long (season/prepare.py).
CUTOFF_MARGIN = pd.Timedelta(hours=6)
GATE_STATES = ("verified", "verified_by_evidence")


class RepositoryGit:
    """Read-only repository history lookups (the injectable boundary for tests)."""

    def commit_time(self, commit: str) -> str:
        return utc(
            subprocess.run(
                ["git", "show", "-s", "--format=%cI", commit],
                cwd=REPOSITORY,
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
        ).isoformat()

    def blob_id(self, commit: str, path: str) -> str | None:
        done = subprocess.run(
            ["git", "rev-parse", f"{commit}:{path}"],
            cwd=REPOSITORY,
            capture_output=True,
            text=True,
        )
        return done.stdout.strip() if done.returncode == 0 else None

    def blob_bytes(self, commit: str, path: str) -> bytes | None:
        done = subprocess.run(
            ["git", "show", f"{commit}:{path}"], cwd=REPOSITORY, capture_output=True
        )
        return done.stdout if done.returncode == 0 else None


def scan_repository(patterns, root: Path = REPOSITORY) -> list[str]:
    """Python files under ``src`` and ``scripts`` that match any pattern (tests excluded)."""
    found = []
    regexes = [re.compile(p) for p in patterns]
    for base in ("src", "scripts"):
        for path in sorted((root / base).rglob("*.py")):
            text = path.read_text(errors="replace")
            if any(r.search(text) for r in regexes):
                found.append(str(path.relative_to(root)))
    return found


def _reject(reason: str) -> dict:
    return {"status": "rejected", "reason": reason}


def _accept(**detail) -> dict:
    return {"status": "verified_by_evidence", **detail}


def check_reproduction(entry, ctx) -> dict:
    """The input's bytes were reproduced from inputs and code that existed by the cutoff."""
    pinned = ctx["revision"]["inputs"][entry["input"]]
    if entry["reproduced_sha256"] != pinned["sha256"]:
        return _reject("reproduced hash differs from the pinned hash")
    limit = utc(ctx["cutoff"])
    for name in entry["derived_from"]:
        ref = ctx["revision"]["inputs"].get(name)
        if ref is None:
            return _reject(f"derivation input {name} is not pinned by the manifest")
        stamp = ctx["pins"].stamp(ctx["manifest"], name, ref)
        if stamp is None or utc(stamp) > limit:
            return _reject(f"derivation input {name} is not stamped by the cutoff")
    git, code = ctx["git"], entry["code"]
    if utc(git.commit_time(code["pre_cutoff_commit"])) > limit:
        return _reject("the pre-cutoff code commit is after the cutoff")
    for path in code["files"]:
        pinned_blob = git.blob_id(code["commit"], path)
        if pinned_blob is None or pinned_blob != git.blob_id(
            code["pre_cutoff_commit"], path
        ):
            return _reject(f"code file differs before the cutoff: {path}")
    for item in entry["git_inputs"]:
        raw = git.blob_bytes(item["commit"], item["path"])
        if raw is None or sha(raw) != item["sha256"]:
            return _reject(f"repository input does not match its hash: {item['path']}")
        if utc(git.commit_time(item["commit"])) > limit:
            return _reject(
                f"repository input committed after the cutoff: {item['path']}"
            )
    return _accept(
        derived_from=sorted(entry["derived_from"]),
        reproduced_sha256=entry["reproduced_sha256"],
    )


def _values(column: pd.Series) -> list:
    return [None if pd.isna(v) else v for v in column]


def check_earlier_version(entry, ctx) -> dict:
    """An earlier venues version, stamped by the cutoff, holds identical rows for the week."""
    revision, manifest, pins = ctx["revision"], ctx["manifest"], ctx["pins"]
    earlier = entry["earlier"]
    stamp = pins.stamp(manifest, "venues:earlier", earlier)
    if stamp is None or utc(stamp) > utc(ctx["cutoff"]):
        return _reject("the earlier version is not stamped by the cutoff")
    games = pins.columns(
        manifest,
        "venue_games",
        revision["inputs"]["venue_games"],
        ("game_id", "week", "season_type", "venue_id"),
    )
    week = games[games.season_type.eq("regular") & games.week.eq(ctx["week"])]
    ids = sorted(set(week.venue_id.dropna().astype(int)))
    later = pins.verified(manifest, "venues", revision["inputs"]["venues"])
    older = pins.verified(manifest, "venues:earlier", earlier)
    current = pd.read_parquet(io.BytesIO(later)).set_index("venue_id")
    previous = (
        pd.read_parquet(io.BytesIO(older))
        .rename(columns=entry["renamed_columns"])
        .set_index("venue_id")
    )
    missing = sorted(set(ids) - set(previous.index))
    if not ids or missing:
        return _reject(
            f"{len(missing)} venues of the week are absent from the earlier version"
        )
    skipped = set(entry["unread_columns"])
    readers = set(scan_repository(entry["unread_column_patterns"], ctx["root"]))
    if readers - set(VENUE_INGEST_ONLY):
        return _reject(f"an unread column is read outside ingestion: {sorted(readers)}")
    shared = [
        c
        for c in current.columns
        if c in previous.columns and not c.startswith("__") and c not in skipped
    ]
    differing = [
        c
        for c in shared
        if _values(current.loc[ids, c]) != _values(previous.loc[ids, c])
    ]
    if differing:
        return _reject(f"rows differ in {differing}")
    return _accept(
        compared_columns=sorted(shared),
        earlier_stamp=stamp,
        unread_columns_not_compared=sorted(skipped),
        venues_in_scope=len(ids),
    )


def check_ruling(entry, ctx) -> dict:
    ruling = entry["ruling_id"]
    if ruling not in RULINGS:
        return _reject(f"unknown ruling {ruling}")
    if ruling == "verification_only_input":
        found = scan_repository(EXCEPTIONS_TOKENS, ctx["root"])
        unclassified = sorted(set(found) - set(EXCEPTIONS_READERS))
        if unclassified:
            return _reject(
                f"unclassified readers of the exceptions file: {unclassified}"
            )
        forecast = sorted(p for p in found if EXCEPTIONS_READERS[p] in FORECAST_CLASSES)
        if forecast:
            return _reject(f"a reader feeds a forecast: {forecast}")
        return _accept(
            ruling=RULINGS[ruling],
            readers={p: EXCEPTIONS_READERS[p] for p in found},
        )
    others = [r for r in ctx["rows"] if r["input"] != "revision_manifest"]
    open_inputs = sorted(r["input"] for r in others if r["state"] not in GATE_STATES)
    if open_inputs:
        return _reject(f"other inputs of the week are unproven: {open_inputs}")
    # The information set must not depend on the cutoff the manifest declares: the
    # games already played are the same for every cutoff the prepare gate allows.
    games = ctx["pins"].columns(
        ctx["manifest"],
        "schedule",
        ctx["revision"]["inputs"]["schedule"],
        SCHEDULE_COLUMNS,
    )
    games = games[games.season_type.eq("regular")]
    kickoff = pd.to_datetime(games.kickoff_utc, utc=True, format="mixed")
    earlier_end = kickoff[games.week.lt(ctx["week"])].max() + CUTOFF_MARGIN
    first = kickoff[games.week.eq(ctx["week"])].min()
    if not earlier_end <= utc(ctx["cutoff"]) < first:
        return _reject(
            "the declared cutoff is outside the window that fixes the played games"
        )
    return _accept(
        allowed_cutoff_window={
            "from": earlier_end.isoformat(),
            "before": first.isoformat(),
        },
        declared_cutoff=ctx["cutoff"],
        ruling=RULINGS[ruling],
    )


CHECKS = {
    "reproduction": check_reproduction,
    "earlier_version": check_earlier_version,
    "ruling": check_ruling,
}


def apply_recovery(timing, recovery, revisions, week_sources_, pins, git, root):
    """Resolve unverified timing rows with checked evidence; never edits a stamp.

    Returns (rows, results): each row gains ``state`` of ``verified_by_evidence`` only
    when its entry passes; rejected entries leave the row ``unverified`` with the reason.
    """
    rows = [dict(r) for r in timing]
    results = []
    entries = sorted(
        recovery["entries"],
        key=lambda e: (
            RECOVERY_ORDER[e["method"]]
            + (e.get("ruling_id") == "pin_record_not_forecast_input"),
            e["week"],
            e["input"],
        ),
    )
    for entry in entries:
        week_rows = [r for r in rows if r["week"] == entry["week"]]
        row = next((r for r in week_rows if r["input"] == entry["input"]), None)
        if row is None or row["state"] == "verified":
            results.append({**entry, "result": _reject("no unverified row to resolve")})
            continue
        manifest = week_sources_[entry["week"]]["manifest"]
        ctx = {
            "cutoff": row["cutoff"],
            "git": git,
            "manifest": manifest,
            "pins": pins,
            "revision": revisions[manifest],
            "root": root,
            "rows": week_rows,
            "week": entry["week"],
        }
        try:
            result = CHECKS[entry["method"]](entry, ctx)
        except (KeyError, ValueError, PinError) as error:
            result = _reject(f"{type(error).__name__}: {error}")
        if result["status"] == "verified_by_evidence":
            row["state"] = "verified_by_evidence"
        results.append({**entry, "result": result})
    return rows, results


def determine_weeks(rows, coverage, results, date) -> dict:
    """Weeks 7-15 are each verified or excluded; Weeks 0-6 are not recovered here."""
    weeks, population = [], 0
    for item in coverage:
        week = item["week"]
        open_inputs = sorted(
            {
                r["input"]
                for r in rows
                if r["week"] == week and r["state"] not in GATE_STATES
            }
        )
        total = item["quotes"]["fbs_vs_fbs"]["total"]
        if week < 7:
            determination = "not recovered (out of scope)"
        elif open_inputs:
            determination = "excluded"
        else:
            determination = "verified"
            population += total
        weeks.append(
            {
                "determination": determination,
                "fbs_vs_fbs_games": total,
                "unproven_inputs": open_inputs,
                "week": week,
            }
        )
    return {
        "date": date,
        "population": {
            "fbs_vs_fbs_games": population,
            "scope": "Weeks 7-15 that pass verification; Weeks 0-6 are not recovered",
            "verified_weeks": [
                w["week"] for w in weeks if w["determination"] == "verified"
            ],
        },
        "weeks": weeks,
        "schema_version": "holdout_week_evidence_v1",
        "results": results,
    }


# ---------------------------------------------------------------------------- build


def build_inventory(
    manifests: dict[str, bytes],
    model_raw: bytes,
    reader,
    git_times: dict[str, str],
    near_kickoff: list[dict] = (),
    recovery: dict | None = None,
    git=None,
    root: Path = REPOSITORY,
) -> tuple[dict, dict]:
    """Return (export manifest, inventory). Raises ``PinError`` on any unresolved pin.

    ``recovery`` (a dated evidence file) adds checked evidence for unverified inputs and a
    per-week determination; the unverified rows and the verdict are never rewritten.
    """
    export = build_export(manifests, model_raw, near_kickoff)
    included = [s["manifest"] for s in export["manifests"]]
    revisions = {n: json.loads(manifests[n]) for n in included}
    model = json.loads(model_raw)
    pins = PinnedReader(reader)

    for name in included:  # every pin must resolve before anything is reported
        for key, ref in revisions[name]["inputs"].items():
            if key == OUTCOMES:
                pins.stamp(name, key, ref)  # existence only; labels are not read
            else:
                pins.verified(name, key, ref)
        exceptions = revisions[name].get("score_reconciliation_exceptions")
        if exceptions and exceptions["sha256"] not in git_times:
            raise PinError(
                name,
                "score_reconciliation_exceptions",
                exceptions["uri"],
                "pinned content is not in repository history",
            )
    for key, ref in model["inputs"].items():
        pins.verified("model_manifest_v1", key, ref)

    final = revisions[FINAL_CLOSE]
    schedule = pins.columns(
        FINAL_CLOSE, "schedule", final["inputs"]["schedule"], SCHEDULE_COLUMNS
    )
    schedule = schedule[schedule.season_type.eq("regular") & schedule.week.isin(WEEKS)]
    quote_frames = []
    for name in included:
        for key in EARLY_WEEK_LINES:
            if key in revisions[name]["inputs"]:
                quote_frames.append(
                    pins.columns(
                        name, key, revisions[name]["inputs"][key], QUOTE_COLUMNS
                    )
                )
    quotes = pd.concat(quote_frames, ignore_index=True)

    sources = week_sources(revisions)
    coverage, timing = [], []
    for week in WEEKS:
        source = sources[week]
        revision = revisions[source["manifest"]]
        cutoff = revision["pre_week_cutoffs"][str(week)]
        rows = football_timing(pins, git_times, week, source, revision, model)
        timing.extend(rows)
        declared = sorted(
            {
                r["pre_week_cutoffs"][str(week)]
                for r in revisions.values()
                if str(week) in r["pre_week_cutoffs"]
            }
        )
        inputs = [
            {"name": k, "sha256": v["sha256"]}
            for k, v in sorted(revision["inputs"].items())
            if k not in EARLY_WEEK_LINES and k != OUTCOMES
        ]
        unverified = sorted({r["input"] for r in rows if r["state"] != "verified"})
        coverage.append(
            {
                "cutoff": cutoff,
                "cutoff_declarations": declared,
                "football_inputs": inputs,
                "outcomes": {
                    "final_close_finals_sha256": final["inputs"][OUTCOMES]["sha256"],
                    "source_finals_sha256": revision["inputs"][OUTCOMES]["sha256"],
                    "read": "hash only, never read",
                },
                "provenance": (
                    f"retrospective: only pinned by {source['manifest']}, captured "
                    f"{revision['captured_at']}; no manifest captured by this cutoff"
                    if source["retrospective"]
                    else f"{source['manifest']} (last revision for the week)"
                ),
                "quotes": quote_coverage(
                    schedule[schedule.week == week], quotes, cutoff
                ),
                "source_manifest": source["manifest"],
                "source_manifest_sha256": export["manifests"][
                    included.index(source["manifest"])
                ]["manifest_sha256"],
                "timing": "verified" if not unverified else "unverified",
                "unverified_inputs": unverified,
                "week": week,
            }
        )
    inventory = {
        "analysis_only": export["analysis_only"],
        "comparator_disclosure": comparator_disclosure(),
        "coverage_table": coverage,
        "exposure_audit": exposure_audit(),
        "lineage": {
            "excluded": export["excluded_manifests"],
            "included": [
                {
                    "captured_at": s["captured_at"],
                    "guards": s["guards"],
                    "manifest": s["manifest"],
                    "manifest_sha256": s["manifest_sha256"],
                    "newest_cutoff_week": last_week(revisions[s["manifest"]]),
                    "revision_id": s["revision_id"],
                }
                for s in export["manifests"]
            ],
        },
        "notes": [
            "A week's source is the last non-excluded revision whose newest declared cutoff is that week; earlier revisions are listed in the lineage as superseded.",
            "Football-input timing uses the object's last-modified stamp (conservative); the repository exceptions file uses its first commit time, which is author-asserted.",
            "The pinned schedule holds FBS-vs-FBS regular-season games only, so FBS-vs-FCS games are not in the pinned inputs.",
            "A quote counts when both its capture stamps are at or before the week's cutoff and before kickoff; later quotes are never relabelled. Quote pools are the union of every lineage manifest's pinned quote objects.",
        ],
        "pin_resolution": "every pinned input of every included manifest resolved and hash-verified (outcomes: existence only)",
        "schema_version": "holdout_inventory_v1",
        "timing": timing,
        "verdict": verdict(timing, coverage),
    }
    if recovery is not None:
        rows, results = apply_recovery(
            timing, recovery, revisions, sources, pins, git or RepositoryGit(), root
        )
        inventory["recovery"] = determine_weeks(
            rows, coverage, results, recovery["date"]
        )
    return export, inventory


# ----------------------------------------------------------------------- rendering


def render_markdown(inventory: dict) -> str:
    v = inventory["verdict"]
    lines = [
        "# 2026 holdout inventory",
        "",
        f"**Verdict:** {v['inventory']}; {v['confirmation']}. D7: {v['d7']}.",
        "",
        "## Lineage",
        "",
        "| Manifest | Captured | Newest cutoff week | Captured after newest cutoff |",
        "|---|---|---|---|",
    ]
    for m in inventory["lineage"]["included"]:
        lines.append(
            f"| {m['manifest']} | {m['captured_at']} | {m['newest_cutoff_week']} | "
            f"{m['guards']['captured_after_newest_cutoff']} |"
        )
    lines += [""] + [
        f"Excluded: `{n}` ({why})"
        for n, why in inventory["lineage"]["excluded"].items()
    ]
    lines += [
        "",
        "## Week 0-15 coverage",
        "",
        "| Week | Source | Cutoff | Football inputs (sha256 prefix) | Quotes FBS-vs-FBS | Timing |",
        "|---|---|---|---|---|---|",
    ]
    for row in inventory["coverage_table"]:
        q = row["quotes"]["fbs_vs_fbs"]
        hashes = ", ".join(
            f"{i['name']} {i['sha256'][:8]}" for i in row["football_inputs"]
        )
        lines.append(
            f"| {row['week']} | {row['source_manifest']} | {row['cutoff']} | {hashes} | "
            f"{q['lined']}/{q['total']} | {row['timing']} |"
        )
    lines += ["", "## Unverified football inputs", ""]
    if not v["affected"]:
        lines.append("None.")
    for week, inputs in v["affected"].items():
        lines.append(f"- Week {week}: {', '.join(inputs)}")
    if "recovery" in inventory:
        lines += ["", "## Week determinations after recovery evidence", ""]
        lines += [
            "| Week | Determination | FBS-vs-FBS games | Unproven inputs |",
            "|---|---|---|---|",
        ]
        lines += [
            f"| {w['week']} | {w['determination']} | {w['fbs_vs_fbs_games']} | "
            f"{', '.join(w['unproven_inputs']) or 'none'} |"
            for w in inventory["recovery"]["weeks"]
        ]
        pop = inventory["recovery"]["population"]
        lines += [
            "",
            f"Population: {pop['fbs_vs_fbs_games']} FBS-vs-FBS games, weeks "
            f"{pop['verified_weeks']}.",
        ]
    lines += ["", "## Remediation options (the owner decides)", ""]
    lines += [f"- {o}" for o in v["remediation_options"]] or ["None needed."]
    lines += [
        "",
        "## Exposure audit",
        "",
        inventory["exposure_audit"]["finding"],
        "",
        inventory["comparator_disclosure"]["statement"],
        "",
    ]
    return "\n".join(lines)


def write_outputs(output_dir: Path, export: dict, inventory: dict) -> dict[str, str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    files = {}
    markdown = render_markdown(inventory)
    if "recovery" in inventory:
        evidence = (
            json.dumps(
                inventory["recovery"], sort_keys=True, indent=2, allow_nan=False
            ).encode()
            + b"\n"
        )
        name = f"evidence_{inventory['recovery']['date']}.json"
        files[name] = evidence
        inventory = {
            **inventory,
            "recovery": {
                "determinations": [
                    (w["week"], w["determination"])
                    for w in inventory["recovery"]["weeks"]
                ],
                "evidence_file": name,
                "evidence_sha256": sha(evidence),
                "population": inventory["recovery"]["population"],
            },
        }
    files |= {
        "export_manifest.json": canonical(export) + b"\n",
        "inventory.json": json.dumps(
            inventory, sort_keys=True, indent=2, allow_nan=False
        ).encode()
        + b"\n",
        "inventory.md": markdown.encode(),
    }
    for name, raw in files.items():
        (output_dir / name).write_bytes(raw)
    hashes = {name: sha(raw) for name, raw in files.items()}
    (output_dir / "SHA256SUMS").write_text(
        "".join(f"{h}  {n}\n" for n, h in sorted(hashes.items()))
    )
    return hashes


def compare_runs(first: Path, second: Path) -> dict:
    names = ["export_manifest.json", "inventory.json", "inventory.md"] + sorted(
        p.name for p in first.glob("evidence_*.json")
    )
    a = {n: sha((first / n).read_bytes()) for n in names}
    b = {n: sha((second / n).read_bytes()) for n in names}
    return {"first": a, "identical": a == b, "second": b}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--season-dir", type=Path, default=SEASON_DIR)
    parser.add_argument("--environment", default="preview")
    parser.add_argument(
        "--compare-with",
        type=Path,
        help="a previous output dir; writes reproducibility.json comparing hashes",
    )
    parser.add_argument(
        "--recovery",
        type=Path,
        help="dated recovery evidence JSON; adds checked evidence and week determinations",
    )
    parser.add_argument(
        "--near-kickoff-captures",
        type=Path,
        help="JSON list of {capture_id, uri, sha256, captured_at}; analysis only",
    )
    args = parser.parse_args(argv)
    from dotenv import load_dotenv

    from cks_picks_cfb.data.storage import get_storage

    load_dotenv()
    manifests = {
        p.stem.removeprefix("revision_manifest_"): p.read_bytes()
        for p in args.season_dir.glob("revision_manifest_w*_v*.json")
    }
    near = (
        json.loads(args.near_kickoff_captures.read_bytes())
        if args.near_kickoff_captures
        else []
    )
    try:
        export, inventory = build_inventory(
            manifests,
            (args.season_dir / "model_manifest_v1.json").read_bytes(),
            get_storage(environment=args.environment),
            git_blob_times(),
            near,
            json.loads(args.recovery.read_bytes()) if args.recovery else None,
        )
    except PinError as error:
        args.output_dir.mkdir(parents=True, exist_ok=True)
        (args.output_dir / "pin_failure.json").write_bytes(
            canonical(error.evidence) + b"\n"
        )
        print(f"STOP: pin did not resolve: {error}", file=sys.stderr)
        return 2
    hashes = write_outputs(args.output_dir, export, inventory)
    for name, digest in sorted(hashes.items()):
        print(f"{digest}  {name}")
    v = inventory["verdict"]
    print(f"{v['inventory']}; {v['confirmation']}")
    if args.compare_with:
        result = compare_runs(args.compare_with, args.output_dir)
        (args.output_dir / "reproducibility.json").write_bytes(
            canonical(result) + b"\n"
        )
        print("identical" if result["identical"] else "DIFFERENT")
        return 0 if result["identical"] else 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
