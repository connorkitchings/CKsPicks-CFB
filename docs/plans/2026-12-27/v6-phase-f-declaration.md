# V6 Phase F declaration (Decision E)

- **Status:** Approved (Stage A1 only, 2026-12-27); A1 implemented, accepted by Codex after independent review and approved for local integration (2026-12-27). The push has not happened; steps 2 to 4 are not authorized.
- **Scope:** create, check and commit the one real Phase F declaration under protocol amendment 25. It does not score. Scoring (Decision F) is separate and unauthorized.
- **Changes:** this contract, [`check.py`](v6-phase-f-declaration/check.py), its [tests](v6-phase-f-declaration/test_check.py). No change to `src/`, `scripts/`, `conf/`, `tests/`, the protocol or evidence.

## Workflow

| Step | Work | Authority |
|---|---|---|
| 1. Implement and synchronize | A1: these files, reviewed. Then commit and push `dev` once under `AGENTS.md` "Pushing `dev`". Stop on a conflict, a CI failure, or an incoming change to Phase F code or protocol material | A1 and its local integration approved; the push needs the owner's go-ahead |
| 2. Preflight and declare | Fresh restricted research session, below | Not authorized |
| 3. Review | Reviewer reads the committed declaration, the retrieval and journal records and the command output, with no laboratory access. Then synchronize `dev`; if the rebase brings changes, rerun offline `verify` | Not authorized |
| 4. Scoring | Decision F | Not authorized |

Frozen material, credential isolation, the restricted-access rules of `AGENTS.md`, the one-time evaluation rules and the registered protocol apply unchanged.

## What `check.py` adds

`before` runs the existing clean-tree check and the declaration's own derivation (`machinery._derive`: input hashes, evidence, ledger chain, pin resolution), and prints the commit, ledger head and nine pins. It reads no pin. `after` runs `machinery.check_declaration`, which has no reader. Only these checks are new:

| Check | Failure it prevents | Gap in the existing code |
|---|---|---|
| Phase F folder holds nothing but `lock` (`before`) | A second read of the pins after an earlier attempt | `declare` looks only for started or completed scoring |
| Ledger folder holds exactly entries 1 to 13 | A stray or out-of-sequence file going unnoticed | The chain reader stops at the first missing number; a normal 14th entry is already refused |
| One successful intent and receipt per declared pin, one attempt, journal hash equals the file (`after`) | Committing a declaration whose reads or bytes differ from the record | Nothing reads these records back |
| Team rows hold only the identity fields (`after`) | An edited declaration carrying, for example, `home_points` | The frame checks ignore extra columns |

## Expected pins

```text
pin 7 lake/silver/dataset=games/version=cf1fcc2f3a5ff4d14c8b774b/data.parquet 3a4c37b834fc725b51428fc6863fb7439633c422815fb0011b93899bf4d2c670
pin 8 lake/silver/dataset=games/version=33f7accd9440f6fe727fecf9/data.parquet f07beb5dcc70801799505233a4c103d89e5d062941d797330428e130e080e411
pin 9 lake/silver/dataset=games/version=49c4d98e087199ab372f7c39/data.parquet d746575b2086b6d0496f9e94158ea8419bbc816e48536f4a460758993d9928a7
pin 10 lake/silver/dataset=games/version=94a74eff4dfd1b9bcf728dea/data.parquet d5ef35b3ba1fffa73f720b2e1e26b8de6970362819c9e1d539d0b0805afc8d81
pin 11 lake/silver/dataset=games/version=4e8caffb6fe1a906ca70d75d/data.parquet db7a09f1e5faff45fc8a8add141e02541c11dbf852175ab6b9407295b87f913c
pin 12 lake/silver/dataset=games/version=9d9c3625e1f9f567d477c0e7/data.parquet 664f0907fcb3f53c8b8c34e2cf23e8a600e8c878617d38c1013e4a7d2859abc0
pin 13 lake/silver/dataset=games/version=be865e9e5ff0bae9b9606928/data.parquet 77c54b21217ef9f4986e059be44037485cf6c746eca22eed65b6d242631078b5
pin 14 lake/silver/dataset=games/version=7ca5a8ecb76d931475571a7c/data.parquet 5fa36946d547c9aaaea3905cb000816b1e9e54354dbdeed8f69a6e1c7b8c064e
pin 15 lake/silver/dataset=games/version=2bacbda2730e80e7d6dec2bc/data.parquet 8e9a80ced79b289256d079ef8d041d454c23a7289c1a8d3b3fae64736f1a28ee
```

Weeks 9 to 12 are sealed pins. Each week except 12 has one schedule pin across its committed revision manifests. **Week 12 is expected, not confirmed:** `w12_v1` and `w12_v2` name different pins; the inputs builder takes the last manifest for a week, and the committed Week 14 parity audit names `w12_v2`. The authoritative record is the inputs manifest in the laboratory, which `before` reads. If its output differs from the block above in any line, stop before any retrieval and obtain approval for the exact pins.

## Step 2 procedure

The owner supplies `$LAB` (laboratory), `$FC` (forecast folder), `$IN` (inputs folder), `$SHA` (reviewed commit) and `$EVID` (new private folder outside the repository and laboratory). Do not search for them. First `uv sync --frozen --offline`; change no package afterwards until Decision F.

```zsh
set -euo pipefail
set -o noclobber
CHECK=docs/plans/2026-12-27/v6-phase-f-declaration/check.py
OUT=docs/plans/2026-12-27/evidence/phase-f-declaration.json
ARGS=(--lab-root "$LAB" --forecast-dir "$FC" --inputs-dir "$IN")
offline=(uv run --frozen python scripts/ops/run_scoped.py --scope offline --)

[[ $(git rev-parse HEAD) == "$SHA" && $(git branch --show-current) == dev ]]
$offline uv run --frozen python $CHECK before $ARGS > "$EVID/before.out"
# expected-pins.txt: the nine lines quoted in the approval
grep '^pin ' "$EVID/before.out" | diff "$EVID/expected-pins.txt" -

mkdir -p "${OUT:h}"
uv run --frozen python scripts/ops/run_scoped.py --scope lake-read -- \
  env AWS_MAX_ATTEMPTS=1 AWS_CONFIG_FILE=/dev/null AWS_SHARED_CREDENTIALS_FILE=/dev/null \
  uv run --frozen python -m scripts.research.phase_f_cli declare $ARGS --output "$OUT" \
  --bucket-var CFB_R2_PREVIEW_BUCKET \
  --authorization "Authorized: read Phase F schedule pins." > "$EVID/declare.out"

$offline uv run --frozen python $CHECK after $ARGS --declaration "$OUT" > "$EVID/after.out"
[[ $(git status --porcelain --untracked-files=all) == "?? $OUT" ]]
git add "$OUT"
git commit -m "docs: record the Phase F declaration"
$offline uv run --frozen python -m scripts.research.phase_f_cli verify $ARGS \
  --declaration "$OUT" > "$EVID/verify.out"
cp -R "$LAB/output/ratings-lab/v1/phase-f/retrievals" "$LAB/output/ratings-lab/v1/phase-f/journal" "$EVID/"
```

- **One read per pin.** The environment variables disable botocore's automatic retries (checked offline with botocore 1.42.48). The receipts show nine application reads, not the number of network requests.
- **The declaration is an outcome retrieval.** The pins hold earlier scores of population games; only identity columns are decoded.
- **Any failure stops.** No retry, no edit or deletion of the declaration or records, no further pin read, and no opening a pin to investigate. An interrupted read counts as retrieved. Another attempt needs new authorization.

## Approval wording for step 2

> Approved: Decision E only, at commit `<SHA>`, using laboratory `<LAB>`, forecasts `<FC>`, inputs `<IN>` and evidence folder `<EVID>`, in a fresh restricted session. Run `check.py before`. Only if its pins equal the nine lines below, retrieve each once from Preview R2 with the read-only lake credentials, retries disabled, including sealed Weeks 9 to 12: [the nine lines]. Authorization text: "Authorized: read Phase F schedule pins." Run `check.py after`, commit only the declaration locally and verify it offline. Stop on any failure; no retries. No finals or final-close schedule, no scoring, no ledger entry, no push. Decision F is not authorized.

## Optional backup

A separate choice, needing its own approval; nothing above depends on it. It copies 49 named files to another device. It shows the copy equals today's content, not that the files were never altered, and it is never unpacked to score. `$DEST` is outside the repository and laboratory, `$INPUTS_REL` is `$IN` relative to `$LAB/output`, and all paths are absolute.

```zsh
set -euo pipefail
set -o noclobber
export COPYFILE_DISABLE=1
L=ratings-lab/v1
files=(
  $L/ledger/offseason_2027_v1/0000{01..13}.json
  $L/frozen-fits/phase-f-a1f91bb95156/{manifest,stack,f3a,blend,b_scale,anchors}.json
  $L/frozen-fits/phase-f-controls-1a7636a9a9ef/{manifest,p_a,blend_pa_v5,add_plc,b_perm,point_in_time,strata_2026,anchors}.json
  phase-f-task5b-forecasts-2026-12-20/rerun-a/{manifest.json,team_forecasts.parquet,game_forecasts.parquet}
  $INPUTS_REL/manifest.json
  $INPUTS_REL/{inputs,placebo_p_a}_week{07..15}.parquet
)
ARCHIVE="$DEST/phase-f-frozen-backup.tar"; HASHES="$EVID/backup.sha256"
[[ ${#files} -eq 49 && ! -e $ARCHIVE && ! -e $HASHES ]]
[[ $(stat -f %d "$DEST") != $(stat -f %d "$LAB") ]]
(cd "$LAB/output" && shasum -a 256 $files) > "$HASHES"
tar -cf "$ARCHIVE" -C "$LAB/output" $files
[[ $(tar -tf "$ARCHIVE" | wc -l) -eq 49 ]]
for f in $files; do tar -xOf "$ARCHIVE" $f | shasum -a 256 | sed "s|-\$|$f|"; done | diff "$HASHES" -
```

A silent exit 0 means every member matches. After a failure, use a new `$EVID` and `$DEST`.

## Access deviation

In the earlier closeout session, which was not a restricted research session, text searches displayed three line fragments from `docs/status.md`: the deferred-backlog heading, a data-quality backlog line, and a regular-season end-state line cut off after the Week 15 matchup and date. No score or record value appeared. The page has not been reopened to confirm. Step 2 runs in a fresh restricted session.

## Stage A1 record

- Baseline `a643b2d7`. No laboratory, credential, remote or retrieval access.
- `test_check.py` on the synthetic public rehearsal world: 8 passed. It is outside `tests/`, so `make test` and CI do not run it:

```zsh
uv run python scripts/ops/run_scoped.py --scope offline -- \
  uv run pytest docs/plans/2026-12-27/v6-phase-f-declaration/test_check.py
```

- The 8 tests also passed with network access and the real laboratory paths denied by `sandbox-exec`. Ruff, `mkdocs build --strict`, `git diff --check` and the two documentation and repository boundary test files (30 tests) passed. `make check` was not run.
- The backup commands were tried on 49 synthetic files: they verify, refuse a second run and stop on a missing file. The different-device line was not run.
- Codex independent review: accepted with one correction. The staging and commit commands in step 2 were joined with `&&`, so under `set -e` a failed `git add` did not stop the script; they are now separate commands.
- Not run: the step 2 command chain, including `lake-read`. Its first run is in step 2.
