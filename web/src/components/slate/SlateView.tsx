import Link from "next/link";
import { Chevron } from "./Chevron";
import { isMatchupEnabled } from "@/lib/matchup-gate";
import { etDateTime } from "@/lib/time-et";
import { Card } from "@/components/ui/Card";
import { Notice } from "@/components/ui/Notice";
import { Header, Footer } from "@/components/Header";
import { ModelRecord } from "@/components/slate/ModelRecord";
import { RegularSeasonComplete } from "@/components/slate/RegularSeasonComplete";
import { SlateStatusRow } from "@/components/slate/SlateStatusRow";
import { FeaturedGames } from "@/components/slate/FeaturedGames";
import { ResultHighlights } from "@/components/slate/ResultHighlights";
import { SlateList } from "@/components/slate/SlateList";
import { WeekNav } from "@/components/WeekNav";
import { hasGradedPick, weekPhase, weekRecord, weekStatus, type SlateSort, type Tally, type WeekStatus } from "@/lib/slate";
import type { RosterRow } from "@/lib/conferences";
import type { Game } from "@/lib/queries";
import type { Performance } from "@/lib/v5";
import { PHONE_PAGE_RHYTHM } from "@/lib/page-width";

export interface SlateViewProps {
  season: number;
  week: number;
  weeks: number[];
  basePath?: string;
  games: Game[];
  roster?: RosterRow[];
  /** Season record before the week. */
  performance?: Performance[];
  /** The week's own record and accuracy; empty until a game is graded. */
  weekPerformance?: Performance[];
  /** Season track record over each scored week's top leans. */
  topLeansRecord?: Tally | null;
  /** Season straight-up record over every underdog pick in each scored week. */
  underdogRecord?: Tally | null;
  systemName?: string | null;
  runState?: string | null;
  retrospective?: boolean;
  updatedAt?: Date | null;
  activatedAt?: Date | null;
  publicationMode: "predictions" | "market";
  allowedSeasons: readonly number[];
  dbError?: string | null;
  retrospectiveRepair?: boolean;
  /** Notice for a display-only run; null when the run is an ordinary one. */
  displayOnlyNotice?: string | null;
  /** The final regular-season close is live: show the season-complete notice with the final record. */
  regularSeasonComplete?: boolean;
  cfpHref?: string;
  initialSort?: SlateSort;
  emptyMessage?: string;
  /** The clock for awaiting-result states; passed down so server and browser render the same text. */
  now: Date;
}

const STATUS_LABEL: Record<WeekStatus, string> = {
  upcoming: "Upcoming",
  "in-progress": "In progress",
  awaiting: "Awaiting results",
  final: "Final",
};

/**
 * Layout shell for the Games week view (`/`). One view covers every phase of a
 * week: leans before kickoff, graded picks after, both while a week is in
 * progress. Standardizes header, model record, status line, week navigation and
 * the slate, with the fail-closed market-mode card path for games without
 * predictions.
 */
export function SlateView({
  season,
  week,
  weeks,
  basePath = "/",
  games,
  roster = [],
  performance = [],
  weekPerformance = [],
  topLeansRecord = null,
  underdogRecord = null,
  systemName = null,
  runState = null,
  retrospective = false,
  updatedAt = null,
  activatedAt = null,
  publicationMode,
  allowedSeasons,
  dbError = null,
  displayOnlyNotice = null,
  regularSeasonComplete = false,
  cfpHref,
  initialSort = "kickoff",
  emptyMessage,
  now,
}: SlateViewProps) {
  const predictionsVisible = games.some((g) => g.publicationMode === "predictions");
  const phase = weekPhase(games);
  const status = weekStatus(games, now);
  const graded = hasGradedPick(games);
  const showRecord = publicationMode === "predictions" && (performance.length > 0 || graded);

  return (
    <div className="flex min-h-screen flex-col">
      <Header
        season={season > 0 ? season : null}
        systemName={systemName}
        updatedAt={null}
        menuUpdatedAt={updatedAt}
        updatedLabel="Forecast updated"
        phoneStatus={retrospective}
        publicationMode={publicationMode}
        allowedSeasons={allowedSeasons}
        width="slate"
        status={
          <SlateStatusRow
            runState={runState}
            retrospective={retrospective}
            publishedAt={updatedAt}
          />
        }
      />

      <main id="main-content" tabIndex={-1} className={`mx-auto w-full max-w-[1200px] flex-1 px-4 sm:px-6 sm:space-y-6 sm:py-8 ${PHONE_PAGE_RHYTHM}`}>
        {dbError && (
          <Notice tone="warn">{dbError}</Notice>
        )}

        {!dbError && season <= 0 && (
          <Notice tone="empty">
            {emptyMessage ??
              "No active week has been published yet. Complete the Week 0 publication workflow to load the approved schedule and market data."}
          </Notice>
        )}

        {!dbError && season > 0 && (
          <>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="min-w-0">
                {/* Phones: the heading is read aloud only; the summary line below is the visible label. */}
                <h1 className="text-2xl font-semibold tracking-tight text-ink sm:text-3xl">{`Week ${week} games`}</h1>
                {/* With the record card, phones read this line inside the card's summary instead. */}
                <p className="mt-2 text-sm text-ink-muted">
                  <span className="sm:hidden">Week {week} · </span>
                  <span
                    data-testid="week-phase"
                    data-phase={phase}
                    data-status={status}
                    className="font-semibold sm:inline-flex sm:items-center sm:rounded-full sm:border sm:border-line sm:bg-surface-inset sm:px-2 sm:py-0.5 sm:text-xs"
                  >
                    {STATUS_LABEL[status]}
                  </span>
                  <span className="sm:hidden"> · {games.length} {games.length === 1 ? "game" : "games"}</span>
                </p>
              </div>
              {weeks.length > 1 && <WeekNav season={season} week={week} weeks={weeks} basePath={basePath} compact className="max-sm:hidden" />}
            </div>
            {cfpHref && <Link href={cfpHref} className="inline-flex min-h-11 items-center font-semibold text-sm text-accent-ink hover:underline">College Football Playoff →</Link>}
            {regularSeasonComplete && (
              <RegularSeasonComplete performance={performance} games={games} cfpAvailable={Boolean(cfpHref)} />
            )}
            <p className="max-w-3xl text-sm leading-relaxed text-ink-muted max-sm:hidden">Explore the week’s games, compare football forecasts with market lines, and revisit published results.</p>
            <p className="text-xs text-ink-muted">{activatedAt ? `Data published ${etDateTime(activatedAt)}. ` : ""}Schedules, lines and results reflect published data; no live score feed.</p>

            {displayOnlyNotice && (
              <p
                role="note"
                data-card=""
                data-testid="display-only-notice"
                className="rounded-xl border border-line bg-surface-card px-4 py-3 text-sm text-ink-muted"
              >
                {displayOnlyNotice}
              </p>
            )}

            {games.length === 0 ? (
              <Card padding="none" className="p-8 text-center sm:p-12">
                <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl border border-accent-line/40 bg-accent-soft text-accent-ink shadow-2xs">
                  <svg className="h-7 w-7" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.75} aria-hidden="true">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M12 6v6h4.5m4.5 0a9 9 0 11-18 0 9 9 0 0118 0z" />
                  </svg>
                </div>
                <h2 className="mt-5 text-xl font-bold tracking-tight text-ink sm:text-2xl">
                  Week {week} Games Dropping Soon
                </h2>
                <p className="mx-auto mt-2.5 max-w-lg text-sm text-ink-muted leading-relaxed sm:text-base">
                  {emptyMessage ?? "Blitzkrieg V5 model predictions and top leans will be posted as betting lines open across sportsbooks ahead of kickoff."}
                </p>
                <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
                  {week > 0 && (
                    <Link
                      href={`/?week=${week - 1}`}
                      className="inline-flex items-center gap-2 rounded-xl bg-accent-solid px-4 py-2.5 text-xs font-semibold text-on-accent-solid shadow-xs transition hover:opacity-90 active:scale-[0.98]"
                    >
                      View Week {week - 1} games →
                    </Link>
                  )}
                  <Link
                    href="/model"
                    className="inline-flex items-center gap-2 rounded-xl border border-line bg-surface-inset px-4 py-2.5 text-xs font-semibold text-ink transition hover:bg-surface-card active:scale-[0.98]"
                  >
                    Model record
                  </Link>
                </div>
              </Card>
            ) : (
              <SlateList
                games={games}
                matchupEnabled={isMatchupEnabled()}
                roster={roster}
                initialSort={initialSort}
                now={now}
                weekNav={weeks.length > 1 ? <WeekNav season={season} week={week} weeks={weeks} basePath={basePath} compact selectId="week-select-phone" /> : undefined}
                extras={predictionsVisible ? (
                  <div className="space-y-2 sm:space-y-4">
                    {phase !== "final" && <FeaturedGames games={games} edgesRecord={topLeansRecord} underdogRecord={underdogRecord} season={season} />}
                    {phase !== "upcoming" && <ResultHighlights games={games} />}
                  </div>
                ) : undefined}
              />
            )}
            {showRecord && <details className="border-t border-line py-3"><summary className="flex min-h-11 cursor-pointer items-center justify-between gap-2 text-sm font-semibold [&::-webkit-details-marker]:hidden">Season and weekly model record<Chevron /></summary><div className="mt-3"><ModelRecord performance={performance} weekNumber={week} week={graded ? weekRecord(games) : undefined} weekPerformance={graded ? weekPerformance : undefined} /></div></details>}
          </>
        )}
      </main>

      <Footer publicationMode={publicationMode} width="slate" />
    </div>
  );
}
