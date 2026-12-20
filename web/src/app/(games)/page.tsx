import type { Metadata } from "next";
import { pageMetadata } from "@/lib/metadata";
import {
  getAvailableWeeks,
  getBiggestEdgesRecord,
  getCurrentWeek,
  getUnderdogRecord,
} from "@/lib/queries";
import { CfpSlate } from "@/components/slate/CfpSlate";
import {
  CFP_ROUND_LABELS,
  cfpRound,
  cfpView,
  sanitizeCfpProjection,
  showCfp,
  verifyWeek15Ratings,
  type CfpProjection,
  type CfpTeamRating,
} from "@/lib/cfp";
import { getCurrentRatings } from "@/lib/v5";
import cfpData from "@/data/cfp-2026.json";
import { SlateView } from "@/components/slate/SlateView";
import { isRegularSeasonComplete, isRetrospective, topLeansRecord, underdogRecord, type Tally } from "@/lib/slate";
import { publicationScope } from "@/lib/publication";
import {
  isUiTestMode,
  loadSlateData,
  pageNow,
  slateSort,
  slatePublicationMode,
  slateSeason,
  slateUpdatedAt,
  type SlateSearchParams,
} from "@/lib/slate-page";

// Revalidate every 5 minutes (ISR).
export const revalidate = 300;

/**
 * Resolve the target season and week from URL params and publication scope.
 * Every available week is browsable, plus the active week; the default is the
 * requested week, else the active week.
 */
async function resolveTarget(
  searchParams: SlateSearchParams,
): Promise<{
  season: number;
  week: number;
  weeks: number[];
  activeSeason: number | null;
  activeWeek: number | null;
  currentUpdatedAt: Date | null;
  /** Set only by the UI test fixtures; production uses the library constant. */
  finalWeek?: number;
}> {
  const params = await searchParams;
  if (isUiTestMode()) {
    const requestedWeek = Number(params.week);
    // The final-state fixture: the scored fixture week is the final, active and only published week.
    if (params.finalWeek === "4") {
      return {
        season: 2026,
        week: 4,
        weeks: [4],
        activeSeason: 2026,
        activeWeek: 4,
        currentUpdatedAt: new Date("2026-08-29T19:30:00.000Z"),
        finalWeek: 4,
      };
    }
    // Market fixtures keep their own week list; prediction fixtures cover a final,
    // an upcoming and a partly graded week.
    const market = slatePublicationMode(params) === "market";
    const weeks = market ? [0, 1, 2] : [4, 5, 6];
    const activeWeek = market ? 0 : 5;
    return {
      season: 2026,
      week: weeks.includes(requestedWeek) ? requestedWeek : activeWeek,
      weeks,
      activeSeason: 2026,
      activeWeek,
      currentUpdatedAt: new Date("2026-08-29T19:30:00.000Z"),
    };
  }
  const current = await getCurrentWeek();
  const activeSeason = current?.season === publicationScope.season
    ? current.season
    : null;
  const activeWeek = activeSeason !== null
    && current !== null
    && publicationScope.weeks.includes(current.week)
    ? current.week
    : null;

  const season = slateSeason(params);
  const availableWeeks = await getAvailableWeeks(season);
  const weeks = activeWeek !== null && !availableWeeks.includes(activeWeek)
    ? [...availableWeeks, activeWeek].sort((a, b) => a - b)
    : availableWeeks;

  const parsedWeek = params.week === undefined ? null : Number(params.week);
  const requestedWeek = parsedWeek !== null
    && Number.isInteger(parsedWeek)
    && parsedWeek >= 0
    && publicationScope.weeks.includes(parsedWeek)
    ? parsedWeek
    : null;

  const week = requestedWeek
    ?? activeWeek
    ?? weeks[weeks.length - 1]
    ?? (season !== publicationScope.season ? weeks[0] : publicationScope.weeks[0]);

  return {
    season: season ?? 0,
    week,
    weeks,
    activeSeason,
    activeWeek,
    currentUpdatedAt: activeWeek !== null ? current?.updatedAt ?? null : null,
  };
}

async function playoffProjection(params: Awaited<SlateSearchParams>): Promise<CfpProjection> {
  if (isUiTestMode()) {
    return params.fixture === "cfp" ? (await import("@/test/fixtures/cfp")).cfpFixture : { season: 2026, updatedAt: "2026-12-20T00:00:00Z", games: [] };
  }
  return cfpData as CfpProjection;
}

function gamesHref(
  params: Awaited<SlateSearchParams>,
  selection: { cfp: string; view?: string } | { week: string },
): string {
  const query = new URLSearchParams();
  for (const [k, v] of Object.entries(selection)) {
    if (v !== undefined) query.set(k, v);
  }
  if (params.season) query.set("season", params.season);
  if (isUiTestMode()) {
    for (const key of ["fixture", "mode", "now", "finalWeek"] as const) {
      if (params[key]) query.set(key, params[key]);
    }
  }
  return `/?${query}`;
}

export async function generateMetadata({ searchParams }: { searchParams: SlateSearchParams }): Promise<Metadata> {
  const params = await searchParams;
  const playoff = await playoffProjection(params);
  if (showCfp(playoff, params, slateSeason(params))) {
    const round = cfpRound(playoff.games, params.cfp, pageNow(params));
    const view = cfpView(params.view);
    if (view === "bracket") {
      return pageMetadata("CFP Bracket", "2026 College Football Playoff interactive 12-team bracket and forecasts.", `/?cfp=${round}&view=bracket`);
    }
    return pageMetadata(`CFP ${CFP_ROUND_LABELS[round]}`, "College Football Playoff forecasts and results.", `/?cfp=${round}`);
  }
  // `getCurrentWeek` and `getAvailableWeeks` are request- and release-cached, so this adds no extra reads.
  const week = await resolveTarget(searchParams).then((t) => t.week).catch(() => null);
  return week === null
    ? pageMetadata("Games", "Weekly college football forecasts: model picks, betting edges and results.", "/")
    : pageMetadata(`Week ${week} Games`, `Week ${week} college football forecasts: model picks, betting edges and results.`, `/?week=${week}`);
}

export default async function Home({
  searchParams,
}: {
  searchParams: SlateSearchParams;
}) {
  const params = await searchParams;
  const publicationMode = slatePublicationMode(params);
  const playoff = await playoffProjection(params);
  const hasPlayoff = playoff.season === slateSeason(params) && playoff.games.length > 0;
  if (showCfp(playoff, params, slateSeason(params))) {
    const now = pageNow(params);
    const activeRound = cfpRound(playoff.games, params.cfp, now);
    const activeView = cfpView(params.view);
    let ratings: Record<string, CfpTeamRating> | null = null;
    if (publicationMode === "predictions") {
      if (isUiTestMode()) {
        ratings = (await import("@/test/fixtures/cfp")).cfpFixtureRatings;
      } else {
        const rawRatings = await getCurrentRatings(playoff.season).catch(() => []);
        ratings = verifyWeek15Ratings(rawRatings);
      }
    }
    const safeProjection = sanitizeCfpProjection(playoff, publicationMode);
    return (
      <CfpSlate
        projection={safeProjection}
        round={activeRound}
        view={activeView}
        mode={publicationMode}
        now={now}
        ratings={ratings}
        roundHrefs={{
          1: gamesHref(params, { cfp: "1" }),
          2: gamesHref(params, { cfp: "2" }),
          3: gamesHref(params, { cfp: "3" }),
          4: gamesHref(params, { cfp: "4" }),
        }}
        viewHrefs={{
          games: gamesHref(params, { cfp: String(activeRound) }),
          bracket: gamesHref(params, { cfp: String(activeRound), view: "bracket" }),
        }}
        regularHref={gamesHref(params, { week: isUiTestMode() ? "4" : "15" })}
        allowedSeasons={publicationScope.allowedSeasons}
      />
    );
  }

  let targetError = false;
  let target: Awaited<ReturnType<typeof resolveTarget>>;
  try {
    target = await resolveTarget(Promise.resolve(params));
  } catch (error) {
    console.error("Weekly target query failed", error);
    targetError = true;
    const requested = Number(params.week);
    target = {
      season: publicationScope.season,
      week: Number.isInteger(requested) && publicationScope.weeks.includes(requested)
        ? requested : publicationScope.weeks[0],
      weeks: [], activeSeason: null, activeWeek: null, currentUpdatedAt: null,
    };
  }
  const { season } = target;

  const data = await loadSlateData({
    season,
    week: target.week,
    publicationMode,
    fixture: params.fixture,
    dbError: targetError ? "Weekly data is temporarily unavailable." : null,
  });
  const week = data.fixtureWeek?.week ?? target.week;
  const weeks = data.fixtureWeek?.weeks ?? target.weeks;
  const { games } = data;

  let biggestEdges: Tally | null = null;
  let underdogs: Tally | null = null;
  if (publicationMode === "predictions" && !data.dbError) {
    if (isUiTestMode()) {
      const fx = await import("@/test/fixtures/slate");
      biggestEdges = topLeansRecord([fx.slateResults().games]);
      underdogs = underdogRecord([fx.slateResults().games]);
    } else if (season > 0) {
      // Only after the slate loaded: during an outage this would add a doomed query.
      [biggestEdges, underdogs] = await Promise.all([
        getBiggestEdgesRecord(season).catch((err) => {
          console.error("Biggest edges record query failed", err);
          return null;
        }),
        getUnderdogRecord(season).catch((err) => {
          console.error("Underdog picks record query failed", err);
          return null;
        }),
      ]);
    }
  }

  const firstPrediction = games.find((g) => g.publicationMode === "predictions");
  const regularSeasonComplete = publicationMode === "predictions"
    && !data.dbError
    && isRegularSeasonComplete({
      week,
      activeWeek: target.activeWeek,
      weeks: target.weeks,
      games,
      finalWeek: target.finalWeek,
    });

  return (
    <SlateView
      season={season}
      week={week}
      weeks={weeks}
      basePath="/"
      games={games}
      roster={data.roster}
      performance={data.performance}
      weekPerformance={data.weekPerformance}
      topLeansRecord={biggestEdges}
      underdogRecord={underdogs}
      systemName={data.systemName}
      runState={firstPrediction?.runState ?? null}
      retrospective={isRetrospective(data.retrospectiveRepair, firstPrediction)}
      updatedAt={publicationMode === "predictions" ? slateUpdatedAt(games, null) : null}
      activatedAt={data.activatedAt}
      publicationMode={publicationMode}
      allowedSeasons={publicationScope.allowedSeasons}
      dbError={data.dbError}
      retrospectiveRepair={data.retrospectiveRepair}
      displayOnlyNotice={data.displayOnlyText}
      regularSeasonComplete={regularSeasonComplete}
      cfpHref={hasPlayoff ? gamesHref(params, { cfp: "upcoming" }) : undefined}
      initialSort={slateSort(params)}
      now={pageNow(params)}
    />
  );
}
