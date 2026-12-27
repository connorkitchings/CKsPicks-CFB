# Data-First Research Commands

New executable commands for the data-first football forecasting program live
in this directory.

- Put reusable measurements, ratings, forecasting, and evaluation logic in
  `src/cks_picks_cfb/`.
- Put executable research orchestration in `scripts/research/`.
- Keep supported production workflows in `scripts/pipeline/`.

Production modules and commands must not import from `scripts/research/`.
Research commands may call reusable library code through explicit
interfaces, but they cannot publish, freeze, close, migrate, deploy, or otherwise
activate production state.

Existing rating and successor scripts remain at their current paths as named
benchmark compatibility entry points. New program commands must use the
`artifacts/research/data-first-football-v1/` artifact namespace and the
`conf/research/data_first_football_v1/` configuration root.

## Tests that read a real laboratory

Tests skip anything that needs a real ratings laboratory unless both `CKS_REAL_LAB_TESTS=1` and `CFB_LAB_LOCAL_ROOT` are set; a path alone does nothing and there is no default path. An authorized run:

```zsh
uv run python scripts/ops/run_scoped.py --scope offline -- \
  env CKS_REAL_LAB_TESTS=1 CFB_LAB_LOCAL_ROOT=<lab-root> uv run pytest <chosen test files>
```

## Probabilistic probes

`CFB_LAB_LOCAL_ROOT=<lab-root> uv run python scripts/research/run_probabilistic_probes.py` runs read-only win-probability and score-distribution probes (P1 to P4, P6) on the Operational V5 replay and writes a JSON report under `<lab-root>/output/probabilistic-probes-2026-11-29/`. `--check` verifies the input hash and reproduces margin MAE 13.34; `--p5` (through `scripts/ops/with_preview_env.sh`) reads the Preview lake read-only. See the [probabilistic modeling research](../../docs/research/probabilistic-modeling-2026-11.md).

## 2026 weather pilot

Capture a slate with `python scripts/research/capture_weather_pilot.py capture
--week 13 --output <new-evidence-directory>`. The script uses `CFBD_API_KEY`
from the environment or dotenv. An isolated worktree can point
`CFB_WEATHER_ENV_FILE` at the existing project dotenv. The output directory
holds a receipt and raw NWS response bodies.

Once the initial weekly revision is available, run
`python scripts/research/capture_weather_pilot.py report <receipt.json> <revision.json>`
to classify forecast coverage at its certified cutoff. See the
[model preparation contract](../../docs/plans/2026-11-19/model-head-start.md)
for the two capture dates and the archive check.

## Phase F (amendment 25)

One command, `phase_f_cli`, always started through `scripts/ops/run_scoped.py`:

```bash
# declare and score (not authorized today)
LAKE=(uv run python scripts/ops/run_scoped.py --scope lake-read -- uv run python -m scripts.research.phase_f_cli)
# verify and readout
OFFLINE=(uv run python scripts/ops/run_scoped.py --scope offline -- uv run python -m scripts.research.phase_f_cli)
$OFFLINE verify --help
```

| Subcommand | Scope | What it does |
|---|---|---|
| `declare` | `lake-read` | Reads the nine weekly schedule pins and writes the declaration to commit |
| `score` | `lake-read` | The one scoring: reads finals and the final-close schedule, spends ledger look 14 |
| `verify` | `offline` | Checks the committed declaration, or a completed run against its receipt |
| `readout` | `offline` | Writes the five amendment 20 descriptive tables from the stored results |

`declare` and `score` each need their own exact authorization text and are **not authorized** today. A refusal or failure is never retried automatically; see the [contract](../../docs/plans/2026-12-27/v6-amendment-25-offline-implementation.md) for the states. The one-time guard lives in the laboratory directory, so never score a copied or restored laboratory.

Forecasts are built separately by `phase_f_forecasts.py forecast` and are frozen. `uv run python scripts/ops/run_scoped.py --scope offline -- uv run python -m scripts.research.phase_f_rehearsal` rehearses the command end to end on synthetic data.
