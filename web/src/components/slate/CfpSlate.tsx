import Link from "next/link";
import clsx from "clsx";
import { Header, Footer } from "@/components/Header";
import { Card } from "@/components/ui/Card";
import { Notice } from "@/components/ui/Notice";
import { TeamPair } from "./TeamPair";
import { AwaitingTag } from "./AwaitingTag";
import { ResultBadge } from "./ResultBadge";
import { cfpGameView, cfpRecord, CFP_ROUNDS, CFP_ROUND_LABELS, type CfpProjection, type CfpRound } from "@/lib/cfp";
import { marketSpreadView, modelSpreadView, spreadLabel } from "@/lib/betting-format";
import { etDateTime, etWeekdayDateKickoff } from "@/lib/time-et";
import { leanFor } from "@/lib/slate";
import { PHONE_PAGE_RHYTHM } from "@/lib/page-width";
import type { Game } from "@/lib/queries";

function GameBet({ game, kind }: { game: Game; kind: "spread" | "total" }) {
  const spread = kind === "spread";
  const market = spread
    ? spreadLabel(marketSpreadView(game.homeTeam, game.awayTeam, game.homeTeamSpreadLine))
    : game.totalLine?.toFixed(1) ?? "—";
  const model = game.publicationMode === "predictions"
    ? spread
      ? spreadLabel(modelSpreadView(game.homeTeam, game.awayTeam, game.predictedSpread))
      : game.predictedTotal?.toFixed(1) ?? "—"
    : null;
  const lean = leanFor(game, kind);
  const grade = spread ? game.spreadResult : game.totalResult;
  return (
    <div className="min-w-0 space-y-1 px-3 py-2.5 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-1 text-xs font-medium uppercase tracking-wide text-ink-muted">
        <span>{kind}</span>{grade && <ResultBadge grade={grade} />}
      </div>
      {model !== null && <p className="text-ink-muted">Model <span className="font-semibold tabular-nums text-ink">{model}</span></p>}
      <p className="text-ink-muted">Market <span className="font-semibold tabular-nums text-ink">{market}</span></p>
      {lean && <p className="font-semibold text-accent-ink">{lean.pick} <span className="text-xs font-normal text-ink-muted">· {lean.edge.toFixed(1)} pts</span></p>}
      {!lean && model !== null && <p className="text-xs text-ink-muted">{model === "—" ? "No pregame forecast" : market === "—" ? "No market line" : "No lean"}</p>}
    </div>
  );
}

export function CfpSlate({ projection, round, mode, now, roundHref, regularHref, allowedSeasons }: {
  projection: CfpProjection;
  round: CfpRound;
  mode: "predictions" | "market";
  now: Date;
  roundHref: (round: CfpRound) => string;
  regularHref: string;
  allowedSeasons: readonly number[];
}) {
  const updatedAt = new Date(projection.updatedAt);
  const games = projection.games.filter((game) => game.round === round)
    .sort((a, b) => a.startDate.localeCompare(b.startDate))
    .map((game) => ({ raw: game, view: cfpGameView(game, projection, mode) }));
  const hasRetrospective = projection.games.some((game) => game.retrospective === true);
  return (
    <div className="flex min-h-screen flex-col">
      <Header season={projection.season} systemName={mode === "predictions" ? "Blitzkrieg" : null} updatedAt={null} menuUpdatedAt={updatedAt} publicationMode={mode} allowedSeasons={allowedSeasons} width="slate" />
      <main id="main-content" tabIndex={-1} className={`mx-auto w-full max-w-[1200px] flex-1 px-4 sm:px-6 sm:space-y-6 sm:py-8 ${PHONE_PAGE_RHYTHM}`}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h1 className="text-2xl font-semibold tracking-tight text-ink sm:text-3xl">College Football Playoff</h1>
          <Link href={regularHref} className="inline-flex min-h-11 items-center text-sm font-semibold text-accent-ink hover:underline">Regular season →</Link>
        </div>
        <nav aria-label="CFP rounds" className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {CFP_ROUNDS.map((item) => <Link key={item} href={roundHref(item)} aria-current={item === round ? "page" : undefined} className={clsx("flex min-h-11 items-center justify-center rounded-lg border px-3 py-2 text-center text-sm font-semibold focus-visible:outline-2 focus-visible:outline-accent", item === round ? "border-accent-line bg-accent-soft text-accent-ink" : "border-line bg-surface-card text-ink hover:border-accent-line")}>{CFP_ROUND_LABELS[item]}</Link>)}
        </nav>
        {mode === "predictions" && <>
          <Notice tone="info">CFP forecasts use final regular-season V5 ratings and the existing V5 home/away convention, including at neutral sites.{hasRetrospective ? " First-round picks are backfilled retrospectively from the pre-kickoff Week 15 state and CFBD lines." : ""} CFP grades form a separate record.</Notice>
          <Card as="section" aria-label="CFP record">
            <h2 className="mb-2 font-semibold text-ink">CFP record</h2>
            <div className="grid grid-cols-2 gap-3">
              {(["spread", "total"] as const).map((kind) => {
                const record = cfpRecord(projection.games, kind);
                return <div key={kind} className="rounded-lg border border-line bg-surface-inset p-2"><p className="text-xs font-medium uppercase text-ink-muted">{kind}</p><p data-testid={`cfp-record-${kind}`} className="font-mono text-lg font-semibold tabular-nums text-ink">{record.win}–{record.loss}–{record.push}</p></div>;
              })}
            </div>
          </Card>
        </>}
        <section aria-label={`${CFP_ROUND_LABELS[round]} games`}>
          <h2 className="text-xl font-semibold text-ink">{CFP_ROUND_LABELS[round]}</h2>
          <p className="mb-3 mt-1 text-xs text-ink-muted">Data published {etDateTime(updatedAt)}. Schedules, lines and results reflect published data.</p>
          {games.length === 0 ? <Notice tone="empty">Matchups will appear after they are confirmed.</Notice> : <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {games.map(({ raw, view: game }) => {
              const final = game.homePoints !== null && game.awayPoints !== null;
              const winner = final ? (game.homePoints! > game.awayPoints! ? "home" : "away") : null;
              return <Card key={game.gameId} as="li" padding="none" className="overflow-hidden">
                <div className="space-y-2 p-3">
                  <div className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
                    <span>{etWeekdayDateKickoff(game.startDate)}</span>
                    {game.neutralSite && <span>Neutral site</span>}
                    {mode === "predictions" && raw.retrospective && <span className="rounded bg-surface-inset px-1.5 py-0.5 text-[11px] font-medium text-ink-muted ring-1 ring-inset ring-line">Retrospective</span>}
                    {final && <span className="font-semibold">Final</span>}
                    <AwaitingTag game={game} now={now} />
                  </div>
                  <TeamPair game={game} winner={winner} />
                </div>
                <div className="grid grid-cols-2 divide-x divide-line border-t border-line bg-surface-inset/50"><GameBet game={game} kind="spread" /><GameBet game={game} kind="total" /></div>
              </Card>;
            })}
          </ul>}
        </section>
      </main>
      <Footer publicationMode={mode} width="slate" />
    </div>
  );
}
