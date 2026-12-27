"""Phase F rehearsal on SYNTHETIC data only, in an isolated temporary lab.

    uv run python -m scripts.research.phase_f_rehearsal --work-dir DIR

Builds synthetic frozen fits (or copies the real frozen-fit directory read-only into the
temporary lab), synthetic 2026-labelled pregame inputs and synthetic outcomes drawn from
a known generator, seeds a temporary ledger with thirteen looks, and drives
`forecast -> declare -> score -> verify` through the real machinery. It then drives the
refusals: wrong authorization, declaration drift, the default refusing outcome reader and
repeat scoring. It never reads a 2026 value from the canonical lab, never writes the
canonical lab, ledger or `conf/`; its outcome reader serves only synthetic bytes and its
hashed code files live in a temporary repository root.
"""

from __future__ import annotations

import argparse
import dataclasses
import io
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab import e2_layer, ledger
from cks_picks_cfb.ratings_lab.artifacts import (
    LocalLabStore,
    ReadOnlySource,
    ResearchStorage,
)
from scripts.research import phase_f_controls as controls
from scripts.research import phase_f_fits as fits
from scripts.research import phase_f_machinery as machinery
from scripts.research.phase_f_outcomes import OutcomeSource

PROTOCOL_ID = "phase_f_rehearsal_protocol"
PROTOCOL_BYTES = f"protocol_id: {PROTOCOL_ID}\n".encode()
REHEARSAL_COMMIT = "14" * 20
SYNTHETIC_WEEKS = tuple(range(7, 16))  # the nine identity-frame weeks
GAMES_PER_WEEK = 60
SEED = 20261220
TEAM_POOL = 30
STRUCTURE_SEASONS = (2018, 2019, 2021, 2022, 2023, 2024, 2025)


# ------------------------------------------------------------------ synthetic fit inputs
def synthetic_f3a_rows(seed: int = 3) -> pd.DataFrame:
    """Synthetic F3-A term rows for 2018-2025 (a planted correction of 3 per SD)."""
    rng = np.random.default_rng(seed)
    rows = []
    for season in STRUCTURE_SEASONS:
        for week in range(1, 26):
            for slot in range(8):
                population = "fbs_fcs" if slot == 7 else "fbs_fbs"
                r0 = rng.normal(27, 5, 2)
                for i, side in enumerate(("home", "away")):
                    w_o = 0.6 if rng.random() < 0.9 else 0.0
                    w_d = 0.6 if population == "fbs_fbs" and rng.random() < 0.9 else 0.0
                    x_o, x_d = rng.normal(0, 1, 2)
                    rows.append(
                        {
                            "season": season,
                            "week": week,
                            "game_id": season * 1000 + week * 10 + slot,
                            "population": population,
                            "role": side,
                            "r0": r0[i],
                            "actual": r0[i]
                            + 3 * w_o * x_o
                            + 3 * w_d * x_d
                            + rng.normal(0, 2),
                            "w_ppp_offense": w_o,
                            "x_ppp_offense": x_o if w_o else np.nan,
                            "w_ppp_defense": w_d,
                            "x_ppp_defense": x_d if w_d else np.nan,
                        }
                    )
    return pd.DataFrame(rows)


def synthetic_fit_sources(seed: int = SEED) -> fits.FitSources:
    """FitSources built only from synthetic arrays; anchors trivially pass."""
    rng = np.random.default_rng(seed)
    n_per = 400
    season = np.repeat(STRUCTURE_SEASONS, n_per)
    n = len(season)
    inputs = rng.normal(size=(n, 5))
    blend = rng.normal(27, 6, n)
    y = blend + inputs @ np.array([0.4, 0.2, 0.3, 0.1, 0.2]) + rng.normal(0, 9, n)
    structure = SimpleNamespace(
        arrays={"season": season, "inputs": inputs, "blend": blend}, sha256="synthetic"
    )
    evidence = pd.DataFrame(
        {
            "season": np.repeat(STRUCTURE_SEASONS, 200),
            "mu": rng.normal(0, 10, 200 * len(STRUCTURE_SEASONS)),
            "g": rng.integers(0, 12, 200 * len(STRUCTURE_SEASONS)).astype(float),
        }
    )
    evidence["margin"] = evidence.mu + rng.normal(0, 17, len(evidence))
    rows = synthetic_f3a_rows()
    return fits.FitSources(
        structure=lambda: structure,
        outcome_vector=lambda _: y,
        evidence=lambda: evidence,
        f3a_rows=lambda: rows,
        anchors=lambda _: {"synthetic": {"passed": True}},
        input_hashes=lambda: {"synthetic": "yes"},
        commit=lambda: REHEARSAL_COMMIT,
        repo_root=Path(__file__).resolve().parents[2],
    )


# ------------------------------------------------------------------ synthetic 2026
def synthetic_team_rows(weeks=SYNTHETIC_WEEKS, seed: int = SEED) -> pd.DataFrame:
    """Pregame rows labelled 2026 that are entirely synthetic."""
    rng = np.random.default_rng(seed + 1)
    rows = []
    gid = 900_000
    for week in weeks:
        for k in range(GAMES_PER_WEEK):
            gid += 1
            truth_h, truth_a = rng.normal(28, 7, 2)
            noise = rng.normal(0, 3, 2)
            g = float(rng.integers(0, 10))
            population = "fbs_fcs" if k == GAMES_PER_WEEK - 1 else "fbs_fbs"
            for i, is_home in enumerate((True, False)):
                truth = (truth_h, truth_a)[i]
                inputs = dict(zip(e2_layer.INPUTS, rng.normal(size=5), strict=True))
                rows.append(
                    {
                        "season": 2026,
                        "week": week,
                        "game_id": gid,
                        "team": f"T{(gid * 7 + 11 * i) % TEAM_POOL}",
                        "is_home": is_home,
                        "population": population,
                        "v5": truth + noise[i],
                        "f3a": truth - noise[i],
                        "p_a": truth - 0.5 * noise[i],
                        "g": g,
                        "v5_sigma": 17.9,
                        "truth": truth,
                        **inputs,
                    }
                )
    return pd.DataFrame(rows)


def synthetic_spec(weeks=SYNTHETIC_WEEKS) -> machinery.PhaseFSpec:
    return machinery.PhaseFSpec(
        verified_weeks=weeks,
        early_week_max=None,
        games_per_week=(GAMES_PER_WEEK,) * len(weeks),
    )


def synthetic_outcomes(rows: pd.DataFrame, seed: int = SEED) -> pd.DataFrame:
    rng = np.random.default_rng(seed + 2)
    pts = np.round(rows.truth.to_numpy() + rng.normal(0, 8, len(rows)))
    both = rows.assign(points=pts)
    home = both.loc[both.is_home].reset_index(drop=True)
    away = both.loc[~both.is_home].reset_index(drop=True)
    return pd.DataFrame(
        {
            "season": home.season,
            "week": home.week,
            "game_id": home.game_id,
            "home_points": home.points,
            "away_points": away.points,
        }
    )


def synthetic_games(rows: pd.DataFrame) -> pd.DataFrame:
    """One identity row per game from the pregame rows; team ids are 1000 + pool index."""
    home = rows.loc[rows.is_home].reset_index(drop=True)
    away = rows.loc[~rows.is_home].reset_index(drop=True)
    return pd.DataFrame(
        {
            "game_id": home.game_id,
            "week": home.week,
            "home_id": home.team.str[1:].astype(int) + 1000,
            "away_id": away.team.str[1:].astype(int) + 1000,
            "home_team": home.team,
            "away_team": away.team,
            "neutral_site": False,
        }
    )


def _parquet(frame: pd.DataFrame) -> bytes:
    buffer = io.BytesIO()
    frame.to_parquet(buffer, index=False)
    return buffer.getvalue()


class SyntheticPins:
    """A pin reader serving synthetic bytes by uri (`read_bytes`) or as a callable."""

    def __init__(self, blobs: dict[str, bytes]):
        self.blobs = blobs

    def read_bytes(self, uri: str) -> bytes:
        return self.blobs[uri]

    def __call__(self, uri: str) -> bytes:
        return self.blobs[uri]


def write_identity_inputs(
    root: Path,
    rows: pd.DataFrame,
    *,
    pin_names: dict[str, str] | None = None,
    input_names: dict[str, str] | None = None,
) -> machinery.IdentitySource:
    """Synthetic inputs run (manifest, `inputs_weekNN.parquet`), nine schedule pins and
    their revision manifests, so the real frame builder runs on synthetic bytes.

    `pin_names` / `input_names` respell a synthetic team in the schedule pins / in the
    inputs files only, to exercise the alias table."""
    pin_names, input_names = pin_names or {}, input_names or {}
    inputs_dir, revisions = root / "inputs", root / "revisions"
    inputs_dir.mkdir()
    revisions.mkdir()
    games = synthetic_games(rows)
    blobs, files, pins = {}, {}, {}
    for week in sorted(games.week.unique()):
        week_games = games[games.week == week]
        sides = [
            {
                "game_id": g.game_id,
                "week": week,
                "is_home": is_home,
                "team": input_names.get(mine, mine),
                "opponent": input_names.get(other, other),
            }
            for g in week_games.itertuples()
            for is_home, mine, other in (
                (True, g.home_team, g.away_team),
                (False, g.away_team, g.home_team),
            )
        ]
        name = f"inputs_week{week:02d}.parquet"
        raw = _parquet(pd.DataFrame(sides))
        (inputs_dir / name).write_bytes(raw)
        files[name] = machinery.sha256(raw)
        uri = f"lake/silver/dataset=games/synthetic/week{week:02d}.parquet"
        pin = _parquet(
            week_games.assign(
                week=week,
                home_team=week_games.home_team.replace(pin_names),
                away_team=week_games.away_team.replace(pin_names),
            )
        )
        blobs[uri] = pin
        (revisions / f"revision_manifest_w{week}.json").write_text(
            json.dumps(
                {"inputs": {"schedule": {"uri": uri, "sha256": machinery.sha256(pin)}}}
            )
        )
        pins[str(week)] = {"manifest": f"w{week}", "pins_read": [uri]}
    manifest = {"files": files, "pins": pins, "total_games": len(games)}
    (inputs_dir / "manifest.json").write_bytes(controls.canonical_bytes(manifest))
    return machinery.IdentitySource(
        inputs_dir, root, reader=SyntheticPins(blobs), revision_dir=revisions
    )


def synthetic_schedule(rows: pd.DataFrame, swapped=(), edit=None) -> bytes:
    """The final-close schedule's identity columns: the declared orientation except for
    `swapped` game ids, plus one game outside the declared population; `edit` may
    rewrite the identity frame (drop, duplicate or corrupt rows) before it is encoded."""
    games = synthetic_games(rows)
    flip = games.game_id.isin(list(swapped))
    schedule = pd.DataFrame(
        {
            "game_id": games.game_id,
            "season": 2026,
            "home_id": games.home_id.where(~flip, games.away_id),
            "away_id": games.away_id.where(~flip, games.home_id),
            "neutral_site": games.neutral_site,
        }
    )
    extra = pd.DataFrame(
        [
            {
                "game_id": 1,
                "season": 2026,
                "home_id": 1,
                "away_id": 2,
                "neutral_site": True,
            }
        ]
    )
    schedule = pd.concat([schedule, extra], ignore_index=True)
    return _parquet(edit(schedule) if edit else schedule)


def synthetic_comparator_releases(rows: pd.DataFrame) -> list[dict]:
    """Per-game comparator releases that pass the served-parity gate (all tier 1)."""
    return [
        {
            "game_id": int(g),
            "comparator_release": "synthetic-release",
            "tier": "tier1_direct_production_rows",
        }
        for g in sorted(rows.game_id.unique())
    ]


# ------------------------------------------------------------------ isolated lab
def temporary_storage(root: Path) -> ResearchStorage:
    return ResearchStorage(
        ReadOnlySource(LocalLabStore(root / "source")), LocalLabStore(root / "output")
    )


def seed_ledger(storage: ResearchStorage, looks: int = 13) -> None:
    for i in range(1, looks + 1):
        ledger.append(
            storage,
            ledger.LedgerEntry(
                run_id=f"rehearsal-{i:02d}",
                commit=REHEARSAL_COMMIT,
                protocol_hash=machinery.sha256(PROTOCOL_BYTES),
                family=f"rehearsal_family_{i}",
                arm="rehearsal",
                look_count=i,
                protocol_id=PROTOCOL_ID,
            ),
            protocol_reader=lambda _c: PROTOCOL_BYTES,
        )


CONTROLS_PREFIX = "ratings-lab/v1/frozen-fits/phase-f-controls-rehearsal"


def freeze_synthetic_controls(storage: ResearchStorage) -> str:
    """A synthetic control-fit directory (`p_a` and the blend control record only)."""
    _, p_a = controls.fit_p_a(synthetic_f3a_rows())
    files = {
        "p_a.json": controls.canonical_bytes(p_a),
        "blend_pa_v5.json": controls.canonical_bytes(
            controls.blend_pa_v5_record(machinery.sha256(controls.canonical_bytes(p_a)))
        ),
    }
    manifest = {
        "schema": controls.SCHEMA,
        "files": {n: machinery.sha256(b) for n, b in files.items()},
    }
    for name, data in {
        **files,
        "manifest.json": controls.canonical_bytes(manifest),
    }.items():
        storage.write(key=f"{CONTROLS_PREFIX}/{name}", data=data)
    return CONTROLS_PREFIX


SYNTHETIC_CLAUSE = "synthetic comparator clause"


def write_protocol_scaffold(repo: Path, clause: str = SYNTHETIC_CLAUSE) -> None:
    """Synthetic Markdown protocol and yaml mirror that bind the same clause text."""
    markdown, mirror = (
        repo / machinery.PROTOCOL_MD_PATH,
        repo / machinery.PROTOCOL_YAML_PATH,
    )
    for path in (markdown, mirror):
        path.parent.mkdir(parents=True, exist_ok=True)
    markdown.write_text(f"{machinery.CLAUSE_START}\n{clause}\n{machinery.CLAUSE_END}\n")
    digest = machinery.sha256(
        machinery.comparator_clause_text(markdown.read_text()).encode()
    )
    mirror.write_text(f"phase_f_comparator:\n  clause_sha256: {digest}\n")


def write_scaffold(
    root: Path, team, games, inputs_manifest: bytes
) -> tuple[Path, Path]:
    """A temporary repository root holding the hashed code files and a forecast directory
    with its manifest, so that nothing in the real repository is hashed or read."""
    repo, forecasts = root / "repo", root / "forecasts"
    for rel in (
        machinery.MACHINERY_PATH,
        machinery.OUTCOME_LOADER_PATH,
    ):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(f"synthetic {rel}\n")
    write_protocol_scaffold(repo)
    forecasts.mkdir()
    manifest = {
        "files": machinery.forecast_file_hashes(team, games),
        "forecast_sha256": machinery.forecast_sha256(team, games),
        "inputs_manifest_sha256": machinery.sha256(inputs_manifest),
    }
    (forecasts / "manifest.json").write_bytes(controls.canonical_bytes(manifest))
    return repo, forecasts


def make_environment(
    storage: ResearchStorage,
    prefix: str,
    outcomes: pd.DataFrame,
    schedule: bytes,
    repo_root: Path,
    forecast_dir: Path,
    identity: machinery.IdentitySource,
) -> machinery.PhaseFEnvironment:
    """An environment whose outcome reader serves only the synthetic finals and
    final-close schedule bytes."""
    finals = _parquet(outcomes[["season", "game_id", "home_points", "away_points"]])
    blobs = {"synthetic://finals": finals, "synthetic://schedule": schedule}
    return machinery.PhaseFEnvironment(
        storage=storage,
        commit=lambda: REHEARSAL_COMMIT,
        protocol_reader=lambda _c: PROTOCOL_BYTES,
        protocol_id=lambda: PROTOCOL_ID,
        frozen_prefix=prefix,
        controls_prefix=CONTROLS_PREFIX,
        outcome_source=OutcomeSource(
            "synthetic_manifest",
            "synthetic://finals",
            machinery.sha256(finals),
            "synthetic://schedule",
            machinery.sha256(schedule),
        ),
        outcome_reader=SyntheticPins(blobs),
        repo_root=repo_root,
        forecast_dir=forecast_dir,
        identity=identity,
        # one fbs_fcs game a week is not scored
        registration=machinery.Registration(
            SYNTHETIC_WEEKS, (GAMES_PER_WEEK - 1,) * len(SYNTHETIC_WEEKS)
        ),
    )


def build_world(work_dir: Path, *, swapped=(), schedule_edit=None) -> dict:
    """Synthetic lab, frozen fits, forecasts, declaration and environment.

    `swapped` game ids are published in the reverse orientation (schedule ids and finals
    points both swapped), as a provider's final-close export may do."""
    storage = temporary_storage(work_dir)
    seed_ledger(storage)
    prefix = fits.freeze(synthetic_fit_sources(), storage)["prefix"]
    frozen = fits.load_frozen(storage, prefix)
    control_fits = controls.load_controls(storage, freeze_synthetic_controls(storage))
    spec = synthetic_spec()
    rows = synthetic_team_rows(spec.verified_weeks)
    team, games = machinery.forecast(spec, frozen, rows.drop(columns="truth"))
    identity = write_identity_inputs(work_dir, rows)
    inputs_manifest = (identity.inputs_dir / "manifest.json").read_bytes()
    repo_root, forecast_dir = write_scaffold(work_dir, team, games, inputs_manifest)
    outcomes = synthetic_outcomes(rows)
    flip = outcomes.game_id.isin(list(swapped))
    outcomes.loc[flip, ["home_points", "away_points"]] = outcomes.loc[
        flip, ["away_points", "home_points"]
    ].to_numpy()
    env = make_environment(
        storage,
        prefix,
        outcomes,
        synthetic_schedule(rows, swapped, schedule_edit),
        repo_root,
        forecast_dir,
        identity,
    )
    declaration = machinery.build_declaration(
        spec,
        frozen,
        control_fits,
        team,
        games,
        repo_root=repo_root,
        outcome_source=env.outcome_source,
        identity=identity,
        inputs_manifest_sha256=machinery.sha256(inputs_manifest),
        forecast_manifest_sha256=machinery.sha256(
            (forecast_dir / "manifest.json").read_bytes()
        ),
        comparator_releases=synthetic_comparator_releases(rows),
    )
    return {
        "env": env,
        "spec": spec,
        "declaration": declaration,
        "team": team,
        "games": games,
        "identity": identity,
        "frozen": frozen,
        "control_fits": control_fits,
        "rows": rows,
    }


def rehearse(work_dir: Path) -> dict:
    """The full synthetic run on synthetic frozen fits; returns the receipts."""
    w = build_world(work_dir)
    env, declaration = w["env"], w["declaration"]

    def score(environment=env, games=None, text=machinery.AUTHORIZATION_TEXT):
        return machinery.score(
            environment,
            declaration,
            w["spec"],
            w["team"],
            w["games"] if games is None else games,
            text=text,
        )

    drifted = w["games"].assign(stack_margin=w["games"].stack_margin + 0.5)
    refusing = dataclasses.replace(
        env, outcome_reader=machinery._refusing_outcome_reader
    )
    refusals = {}

    def refuse(name, call):
        try:
            call()
        except (machinery.PhaseFError, PermissionError) as error:
            refusals[name] = type(error).__name__

    refuse("wrong_authorization", lambda: score(text="go"))
    refuse("declaration_drift", lambda: score(games=drifted))
    refuse("refusing_outcome_reader", lambda: score(environment=refusing))
    looks_after_refusals = len(ledger.read_all(env.storage, PROTOCOL_ID))
    receipt = score()
    refuse("repeat_scoring", score)
    result = receipt["result"]
    return {
        "frozen_manifest_sha256": w["frozen"]["manifest_sha256"],
        "forecast_sha256": declaration["forecast_sha256"],
        "declaration_verified": True,
        "scientific_confirmation": result["scientific_confirmation"],
        "adoption_eligibility": result["adoption_eligibility"],
        "operational_status": result["operational_status"],
        "receipt": machinery.verify_receipt(env, declaration),
        "refusals": refusals,
        "ledger_looks_after_refusals": looks_after_refusals,
        "ledger_looks_in_temporary_lab": len(ledger.read_all(env.storage, PROTOCOL_ID)),
        "synthetic_only": True,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--work-dir")
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory() as tmp:
        result = rehearse(Path(args.work_dir or tmp))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
