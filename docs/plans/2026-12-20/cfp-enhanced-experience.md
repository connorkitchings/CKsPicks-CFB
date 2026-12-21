# 2026 CFP Enhanced Experience & Interactive Bracket

- **Status:** Implemented
- **Created:** 2026-12-20
- **Planner:** Sol
- **Approval source:** Owner explicitly approved the plan, all four recommended design/implementation decisions, and additional guidance on 2026-12-20.
- **Implementation log:** `session_logs/2026-12-20/13-cfp-enhanced-experience-implementation.md` (intended)
- **Commit policy:** Separate plan commit in `.worktrees/cfp-bracket-experience` (`cfp/bracket-experience`); implementation commits follow on that branch. No push, deployment, or production change.

## Goal and acceptance

Upgrade the 2026 College Football Playoff experience inside the existing Games tab (`/`) into a polished, interactive postseason companion featuring:

1. **Enhanced CFP Games view** with uncluttered `2×2` desktop cards prioritizing teams, projected scores, actual scores, and market comparisons; clear distinction between outright model-vs-market winner disagreements and ordinary spread leans (without implying confidence from edge magnitude); separate Prospective and Retrospective CFP records; zero-edge grading parity; and preserved access to the regular-season archive (`/?week=15`).
2. **Centerpiece interactive 12-team CFP Bracket** behind a `Games | Bracket` segmented control (exclusive to CFP mode), with a cohesive horizontal desktop tree (`>= 1024px`) featuring polished SVG connectors, spacing, first-round bye context, championship destination card, and interactive championship-path highlighting, plus a purpose-built mobile snap-scroll round carousel (`< 1024px`).
3. **In-page Matchup Comparison Drawer / `BottomSheet`** accessible from both Games and Bracket views, housing verified Week 15 ratings/ranks, 1-decimal projected scores, full model-vs-market comparison, previous-round results, bye/rest context, venue/bowl details, and `/teams/[team]` links.
4. **Extensibility by design** via a canonical 11-slot bracket graph separating static topology from results/selections so future user brackets, hypothetical matchups, or full model-predicted brackets plug in cleanly without refactoring layout or connectors.

### Observable success criteria (Definition of Done)

- All 4 existing Round 1 retrospective forecasts/lines and all 4 Round 2 prospective forecasts/lines in `web/src/data/cfp-2026.json` remain numerically identical; zero postseason rating updates occur.
- Server-side Week 15 ratings explicitly verify the rating snapshot is from the Week 15 cutoff (`week === 15` / pinned Week 15 post-week cutoff); if another period or missing data is encountered, fail closed to `null` (never silently substitute another rating period).
- Full floating-point forecast precision is preserved for outright winner selection, lean direction, and grading; rounding occurs only at display time (integers on cards/bracket, 1 decimal in the Matchup Drawer).
- Exact zero-edge parity: `predictedSpread + homeTeamSpreadLine === 0` resolves to `away` and `predictedTotal === totalLine` resolves to `under` in both Python `_grade()` and TypeScript `cfpGameView()`, matching `src/cks_picks_cfb/models/market_grading.py` and `docs/modeling/record_methodology.md`.
- Outright model-vs-market winner disagreements (model favorite ≠ market favorite, both non-zero) are visually distinguished from ordinary spread leans; edge magnitude never implies confidence.
- CFP records cleanly separate **Prospective** (`0–0–0` pending) and **Retrospective** (`1–3–0` spread, `3–1–0` total) and remain separate from the official 2026 regular-season V5 record.
- `publicationMode === "market"` hides projected scores, ratings, ranks, model spreads/totals, leans, predicted winners, winner-disagreement badges, retrospective badges, and records across Games, Bracket, and Matchup Drawer.
- URL state (`/?cfp=<1-4>`, `/?cfp=<1-4>&view=bracket`, `/?week=15`) is shareable and bookmarkable.
- Keyboard navigation (`Enter`/`Space` to open matchup drawer, team button to trace path, `Escape` to clear path or close drawer), `aria-current`/`aria-pressed`, `prefers-reduced-motion`, and zero horizontal overflow at `1440px`, `1280px`, `390px`, and `320px` (light and dark modes).
- Visual verification screenshots reviewed at desktop and mobile widths (light + dark); all focused tests, `make check`, `make web-e2e`, and `git diff --check` pass in `.worktrees/cfp-bracket-experience`.

## Baseline and constraints

- **Worktree & base:** `.worktrees/cfp-bracket-experience`, branch `cfp/bracket-experience`, branched from local `dev` at `1799d5c3` (contains CFP backfill `af36672f`, 102 commits ahead of `origin/dev`).
- **Isolation:** Do not modify any V6 research worktrees, Neon archive worktrees, `contracts/`, Neon schemas/migrations, active regular-season release state, or top-level navigation. No push or deployment.
- **Model & data boundaries:**
  - V5 ratings, bridge, and offsets remain frozen at Week 15 (`model_manifest_v1.json`, `revision_manifest_w16_epa_v2.json`).
  - No neutral-site, rest, injury, or arbitrary model adjustments.
  - Never fabricate seeds, bowl names, venues, rest days, or bracket relationships.
  - Verified 2026–27 non-reseeding 12-team bracket:
    - **Seeds & Byes:** `#1 Georgia` (bye), `#2 Utah` (bye), `#3 Notre Dame` (bye), `#4 Wake Forest` (bye), `#5 Texas`, `#6 Tennessee`, `#7 Miami`, `#8 BYU`, `#9 Indiana`, `#10 Texas Tech`, `#11 Iowa`, `#12 Boise State`.
    - **Upper Half → Capital One Orange Bowl (2027-01-14, 7:30 PM ET · Miami Gardens, FL):**
      - Chick-fil-A Peach Bowl QF (2027-01-01, 4:00 PM ET · Atlanta, GA): `#1 Georgia` vs `#8 BYU` (def. `#9 Indiana`, 31–21)
      - Rose Bowl Game QF (2027-01-01, 8:00 PM ET · Pasadena, CA): `#4 Wake Forest` vs `#5 Texas` (def. `#12 Boise State`, 44–18)
    - **Lower Half → Allstate Sugar Bowl (2027-01-15, 7:30 PM ET · New Orleans, LA):**
      - Vrbo Fiesta Bowl QF (2026-12-30, 7:30 PM ET · Glendale, AZ): `#2 Utah` vs `#7 Miami` (def. `#10 Texas Tech`, 35–33)
      - Goodyear Cotton Bowl Classic QF (2027-01-01, 12:00 PM ET · Arlington, TX): `#3 Notre Dame` vs `#11 Iowa` (def. `#6 Tennessee`, 25–24)
    - **CFP National Championship (2027-01-25 · Las Vegas, NV · Allegiant Stadium):** Orange Bowl winner vs Sugar Bowl winner.
- **Design system:** Consume only existing semantic CSS tokens in `web/src/app/globals.css` (`--surface-*`, `--line*`, `--ink*`, `--accent*`, `--win*`, `--loss*`, `--warn*`, `rank-chip`). Zero new runtime npm dependencies. Reuse `TeamLogo`, `RankChip`, `SegmentedControl`, `Card`, `Notice`, `BottomSheet`, `ResultBadge`, and `teamHref`.

## Ordered changes

### Task 1: Enrich CFP bracket metadata & R2 projection (Pipeline/Data)

- **Files:** `conf/season/2026/cfp_bracket.json`, `src/cks_picks_cfb/season/cfp.py`, `scripts/pipeline/publish_cfp.py`, `tests/test_cfp_projection.py`, `web/src/data/cfp-2026.json`.
- **Changes:**
  - Add verified `seeds` (`1`–`12`), per-game `bowlName`/`location` where verified, and canonical 11-slot `bracket` topology (`id`, `round`, `bowlName`, `location`, `startDate`, `feedsInto`, `feedsSide`, `byeTeam?`, `gameId?`) to `conf/season/2026/cfp_bracket.json`.
  - Extend `src/cks_picks_cfb/season/cfp.py` to project optional backward-compatible metadata fields onto each game (`bowlName`, `venue`, `location`, `homeSeed`, `awaySeed`, `homeBye`, `awayBye`, `homeRestDays`, `awayRestDays`, `previousRound?`) using `cfbdGames` and `inputs.schedule` (exact days since each team's prior completed game; `null` if unavailable), plus top-level `bracket` topology.
  - Support a metadata-only refresh path in `scripts/pipeline/publish_cfp.py` (`--no-odds` carrying forward existing frozen forecasts, market lines, and retrospective flags without recomputing or mutating any forecast or quote).
  - Run the metadata refresh with Preview R2 credentials (`scripts/ops/with_preview_env.sh`) so the updated `web/src/data/cfp-2026.json` is hash-pinned and read back from R2.
- **Acceptance:** `publish_cfp.py validate` passes; all 8 existing `predictedSpread`, `predictedTotal`, `homeTeamSpreadLine`, `totalLine`, `forecastAt`, `spreadResult`, `totalResult`, and `retrospective` values match the prior projection identically; `uv run pytest tests/test_cfp_projection.py` covers zero-edge parity, rest-day calculation, bye flags, topology validation, and frozen-forecast preservation.

### Task 2: Core CFP TypeScript helpers & zero-edge parity (Web Core)

- **Files:** `web/src/lib/cfp.ts`, `web/src/lib/cfp.test.ts`.
- **Changes:**
  - Extend `CfpGame` and `CfpProjection` types with optional metadata (`bowlName`, `venue`, `location`, `homeSeed`, `awaySeed`, `homeBye`, `awayBye`, `homeRestDays`, `awayRestDays`, `bracket` topology) and a `CfpTeamRating` type for verified Week 15 server-side ratings.
  - Add pure helpers:
    - `projectedScores(predictedSpread, predictedTotal)`: derives full-precision `{ home, away }` from `(total + spread) / 2` and `(total - spread) / 2`; display rounding happens in components only (integers on cards/bracket, 1 decimal in drawer).
    - `predictedWinner(game)`: uses full-precision `predictedSpread` (`> 0` home, `< 0` away, `=== 0` null).
    - `outrightDisagreement(game)`: true when both full-precision model margin (`predictedSpread`) and market-implied home margin (`-homeTeamSpreadLine`) are non-zero and have opposite signs — strictly distinct from ordinary spread leans and never tied to edge magnitude.
    - `cfpRecordByProvenance(games, kind, scope: "prospective" | "retrospective" | "all")`.
    - `teamBracketPath(bracket, team)`: returns the set of slot IDs and connector edges along a team's path to the championship.
    - `verifyWeek15Ratings(ratings)`: validates that loaded ratings come strictly from the Week 15 cutoff (`week === 15`); returns a `Map<string, CfpTeamRating>` with computed overall/offense/defense national ranks (`1..N`) or `null` if the snapshot is not verified Week 15 (never silently substitutes another period).
  - Fix zero-edge parity in `cfpGameView()`: pass `spread.lean` (`away` on exact 0) and `total.lean` (`under` on exact 0) through to match Python `pick_direction()` and `docs/modeling/record_methodology.md`, preserving `edge === 0` so UI can note `(tie-break)` without implying a lean gap.
- **Acceptance:** `npm --prefix web run test:publication` passes with dedicated unit tests for projected score math, full-precision winner/disagreement detection, zero-edge parity (`away`/`under`), provenance-split records, strict Week 15 rating verification (including negative test rejecting Week 14 or mixed-week snapshots), bracket path traversal, and market-mode stripping.

### Task 3: Enhanced CFP Games view (`CfpSlate` & `CfpGameCard`)

- **Files:** `web/src/components/slate/CfpSlate.tsx`, `web/src/components/slate/CfpGameCard.tsx` (new).
- **Changes:**
  - Add a `Games | Bracket` `SegmentedControl` in the CFP header beside `Regular season →`, wired to `?view=games` (default) / `?view=bracket` while preserving `cfp` round and test query params.
  - Split the `CFP record` card into **Prospective** (`0–0–0`, pending quarterfinals) and **Retrospective** (Round 1 backfill: `1–3–0` spread, `3–1–0` total), clearly noted as separate from the official 2026 regular-season V5 record.
  - Update the Games grid to a balanced `sm:grid-cols-2` (`2×2` for 4-game rounds) to eliminate the orphan card and awkward bet-cell wrapping.
  - Build uncluttered `CfpGameCard`:
    - **Header:** Bowl name (or round label) + kickoff ET + compact pills (`Retrospective` in predictions mode, `Final`, `Details →` button opening the matchup drawer).
    - **Teams & scores:** Away top, home bottom; seed (`#5`), `TeamLogo`, clickable team link (`/teams/[team]`), bold actual score for finals, and clearly labeled rounded-integer projected score (`Proj 29` / `Proj 27`) distinctly separated from actuals.
    - **Winner vs. market callout:** Subtle outright winner indicator; when `outrightDisagreement(game)` is true (e.g., Utah over Miami, Wake Forest over Texas), render a distinct neutral/accent `Winner disagreement` pill (e.g., `Model winner: Utah · Market: Miami`) — never implying confidence from edge magnitude.
    - **Betting band:** Clean 2-column Spread & Total cells (`Market`, `Model`, lean, `ResultBadge`). Move full ratings, ranks, rest days, bye tags, and venue/city details into the Matchup Drawer so cards stay scannable.
    - In `market` mode, omit all model outputs, projected scores, winner pills, retrospective badges, and records.
- **Acceptance:** Cards are clean and uncluttered at desktop and phone widths; no orphan card on 4-game rounds; no awkward 3-line bet wraps; market mode leaks zero forecast data.

### Task 4: Centerpiece Interactive 12-Team Bracket (`CfpBracket`)

- **Files:** `web/src/components/slate/CfpBracket.tsx` (new).
- **Changes:**
  - **Desktop (`>= 1024px`):** Cohesive full-width horizontal 4-column bracket (`First Round` → `Quarterfinals` → `Semifinals` → `National Championship`) using a deterministic CSS Grid + crisp SVG orthogonal connector layer (`--line-strong` default, `--accent` `2px` when highlighted).
    - Top-4 bye teams display an integrated `BYE` tag with a subtle dashed lead-in so the 12-team structure reads immediately.
    - Each matchup node shows bowl/kickoff header, seed + `TeamLogo` + team name, final score (bold winner) or rounded-integer projected score + model favorite indicator (predictions mode only), and clear placeholders (`Winner Peach Bowl`, `Winner Orange Bowl`) for unconfirmed slots.
    - Championship card is visually anchored as the centerpiece destination (subtle `--accent-soft` header tint, inline SVG trophy/star mark, Allegiant Stadium · Las Vegas, Jan 25, 2027).
  - **Mobile (`< 1024px`):** Purpose-built horizontal snap-scroll round carousel (`snap-x snap-mandatory overflow-x-auto`) opening on the active round (`?cfp=2` → Quarterfinals), with a sticky round pill strip (`R1`, `QF`, `SF`, `Final`), peek of the adjacent round, accessible `Prev`/`Next` controls, and inline upstream/downstream advancement links (`def. #9 Indiana 31–21`, `Advances to Orange Bowl →`).
  - **Interactions & accessibility:**
    - Selecting a team (click or keyboard) highlights its full championship path (nodes + SVG connectors) and dims unrelated nodes, with a clear `Escape` / `Clear path` reset.
    - Selecting a matchup opens `CfpMatchupSheet`.
    - Honors `prefers-reduced-motion` and preserves `pb-24 sm:pb-8` bottom clearance for the mobile nav bar.
    - Designed around the canonical `BracketSlot` graph so future user picks / model-predicted brackets layer cleanly onto the same layout.
- **Acceptance:** Complete 12-team bracket reads comfortably without horizontal scrollbar at `1280px+`; zero horizontal page overflow on mobile `320px–390px`; keyboard navigation and path highlighting work cleanly in light & dark mode; `market` mode strips all model projections/favorites.

### Task 5: In-page Matchup Comparison Drawer (`CfpMatchupSheet`) & Route Wiring

- **Files:** `web/src/components/slate/CfpMatchupSheet.tsx` (new), `web/src/app/(games)/page.tsx`.
- **Changes:**
  - Build `CfpMatchupSheet`: desktop right-hand slide-over dialog (`>= 768px`) and existing `BottomSheet` on mobile (`< 768px`), displaying:
    - Bowl name, venue, city/state, kickoff ET, neutral-site note.
    - 1-decimal projected score (`Georgia 36.6 – BYU 18.3`) vs actual final score (if completed), full-precision predicted winner, and outright model-vs-market winner disagreement note when applicable.
    - Model vs. Market table (Spread, Total, Lean, Difference in pts, exact zero-edge `(tie-break)` note when `edge === 0`, `Retrospective` badge, `ResultBadge`).
    - Verified Week 15 final ratings comparison (`Overall`, `Offense`, `Defense` values + `RankChip`, hidden if unverified/null or in `market` mode).
    - Postseason & rest context (seed, first-round bye vs Round 1 score/opponent, verified days of rest).
    - Direct links to both `/teams/[team]` pages and concise limitation footnote (V5 ratings frozen at Week 15; existing home/away convention applies at neutral sites).
  - Update `web/src/app/(games)/page.tsx`:
    - Parse `view` (`"bracket"` | `"games"`) and pass through `gamesHref` and `generateMetadata`.
    - In `predictions` mode only (and non-fixture mode, with fixture ratings supplied in UI test mode), load `getCurrentRatings(2026)` server-side and pass through `verifyWeek15Ratings()` before passing to `CfpSlate`. Never query ratings in `market` mode; never silently fall back to another week.
- **Acceptance:** Opening any confirmed matchup from Games or Bracket shows verified Week 15 ratings (or gracefully omits the ratings section if unavailable), 1-decimal projected scores, rest/bye context, and working `/teams/[team]` links; `Escape` and close button dismiss cleanly.

### Task 6: Fixtures, Automated Tests & Visual Verification

- **Files:** `web/src/test/fixtures/cfp.ts`, `web/e2e/cfp.spec.ts`.
- **Changes:**
  - Enrich `cfpFixture` with the 11-slot bracket topology, seeds, bowl names, rest days, a winner-disagreement game, a zero-edge game, and fixture Week 15 ratings.
  - Expand `web/e2e/cfp.spec.ts` to verify:
    - `Games | Bracket` toggle and shareable `?view=bracket&cfp=2` URL round-trip.
    - Split Prospective and Retrospective CFP records.
    - Uncluttered Games cards with projected vs actual scores and winner disagreement badge.
    - Desktop bracket connectors, bye labels, championship card, team path highlighting + clear, and Matchup Drawer open/close + team page links.
    - Mobile (`390×844` and `320×800`) snap carousel opening on active round with zero page overflow.
    - `mode=market` hiding all model data across Games, Bracket, and Matchup Drawer.
    - Regular-season `/?week=15` archive link preserved.
  - Visually inspect rendered screenshots of the real `cfp-2026.json` at `1440×900`, `1280×800`, and `390×844` (light & dark) across Games (R1 + R2), Bracket (default + path highlighted), Matchup Drawer, and market mode.

## Validation

Run and pass every check in `.worktrees/cfp-bracket-experience`:

1. `PYTHONPATH=src:. uv run python scripts/pipeline/publish_cfp.py validate --projection web/src/data/cfp-2026.json`
2. `uv run pytest tests/test_cfp_projection.py`
3. `uv run ruff check . && uv run ruff format --check .`
4. `npm --prefix web run lint && npm --prefix web run typecheck && npm --prefix web run test:publication`
5. `make check` (full Python suite, contracts, quality registry, `mkdocs --strict`, web lint/typecheck/tests/build)
6. `make web-e2e` (full Playwright browser suite)
7. Visual screenshot inspection on real data (desktop `1440×900`, `1280×800`, phone `390×844`, light & dark)
8. `git diff --check`
9. Record completed work and validation evidence in `session_logs/2026-12-20/13-cfp-enhanced-experience-implementation.md` and update contract `Status` to `Implemented` when all checks pass.

## Handoff/amendments

- **Approval & resume gate:** Approved by owner on 2026-12-20 for local implementation in `.worktrees/cfp-bracket-experience` (`cfp/bracket-experience`). Push, Preview deployment, and Production release remain separately gated and are **not** authorized by this contract.
- **Commit policy:** Plan persisted in its own commit on `cfp/bracket-experience`; implementation commits follow cleanly on the same branch.
- **Amendments:** A mechanical amendment may proceed only if architecture, interfaces, scope, and acceptance criteria remain intact. Any material conflict (such as missing Week 15 rating verification, unexpected R2 lineage mismatch, or scope expansion into hypothetical forecasting) must stop and return to Sol for review.
  - *Mechanical amendment (2026-12-20):* Moved `CfpMatchupSheet.tsx` from `web/src/components/slate/` to `web/src/components/matchup/` and kept `CfpGameCard.tsx` free of `/teams/[team]` links so the repository's dense-slate card guard (`web/src/lib/matchup-gate.test.ts`) remains satisfied; team page links remain in `CfpMatchupSheet`. Passed plain serializable `roundHrefs`/`viewHrefs` maps from `page.tsx` to the client `CfpSlate` component.

## Implementation evidence

Implemented on 2026-12-20 in `.worktrees/cfp-bracket-experience` (`cfp/bracket-experience`, commits `2743a8ab` and refinement pass `ec684779`) and integrated into local `dev` via merge commit `4c3083a4`. Metadata-only R2 refresh produced `lake/cfp/season=2026/projections/sha256=5cfa82580dc999e8332e94dc96e7ffd121729488ee2f4d000cb03b0b6cb22e2a.json` with all 8 existing forecasts, market lines, grades, and retrospective flags verified numerically identical to `af36672f`. Full validation passed on integrated `dev`: `make check` (712 files formatted, ruff, contracts, 32 quality checks, full pytest suite, `mkdocs --strict`, web lint/typecheck/586 unit tests/production build, 14 noon-dispatch tests), `make web-e2e` (561 passed, 10 skipped), `git diff --check`, and visual screenshot review across `1440×900`, `1280×800`, and `390×844` (light & dark) with zero horizontal overflow. Worktree `.worktrees/cfp-bracket-experience` and branch `cfp/bracket-experience` cleaned up after validation. No push or deployment performed.

## Owner amendment (2026-12-21)

The Games view displays one combined CFP record with spread and total results across all graded playoff games, including first-round backfills. The record is inline with the round heading on desktop and wraps underneath it on mobile. Remove the methodology banner and the mobile methodology disclosure from Games and Bracket. Keep the first-round provenance in the projection, card labels and matchup details. The CFP record remains separate from the regular-season record.
