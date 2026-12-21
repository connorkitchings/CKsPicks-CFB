"use client";

import { useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import { Header, Footer } from "@/components/Header";
import { Card } from "@/components/ui/Card";
import { Notice } from "@/components/ui/Notice";
import { segmentedGroupClass, segmentedItemClass } from "@/components/ui/SegmentedControl";
import { CfpGameCard } from "./CfpGameCard";
import { CfpBracket } from "./CfpBracket";
import { CfpMatchupSheet } from "@/components/matchup/CfpMatchupSheet";
import {
  CFP_ROUNDS,
  CFP_ROUND_LABELS,
  cfpRecord,
  type CfpProjection,
  type CfpRound,
  type CfpTeamRating,
  type CfpView,
} from "@/lib/cfp";
import { etDateTime } from "@/lib/time-et";
import { PHONE_PAGE_RHYTHM } from "@/lib/page-width";

function formatRecord(r: { win: number; loss: number; push: number }): string {
  return `${r.win}–${r.loss}–${r.push}`;
}

export function CfpSlate({
  projection,
  round,
  view,
  mode,
  now,
  ratings,
  roundHrefs,
  viewHrefs,
  regularHref,
  allowedSeasons,
}: {
  projection: CfpProjection;
  round: CfpRound;
  view: CfpView;
  mode: "predictions" | "market";
  now: Date;
  ratings: Record<string, CfpTeamRating> | null;
  roundHrefs: Record<CfpRound, string>;
  viewHrefs: Record<CfpView, string>;
  regularHref: string;
  allowedSeasons: readonly number[];
}) {
  const [selectedGameId, setSelectedGameId] = useState<number | null>(null);
  const updatedAt = new Date(projection.updatedAt);
  const roundGames = projection.games
    .filter((game) => game.round === round)
    .sort((a, b) => a.startDate.localeCompare(b.startDate));
  const selectedGame = selectedGameId !== null
    ? projection.games.find((g) => g.gameId === selectedGameId) ?? null
    : null;

  const spreadRecord = cfpRecord(projection.games, "spread");
  const totalRecord = cfpRecord(projection.games, "total");

  const isBracket = view === "bracket";

  return (
    <div className="flex min-h-screen flex-col">
      <Header
        season={projection.season}
        systemName={mode === "predictions" ? "Blitzkrieg" : null}
        updatedAt={null}
        menuUpdatedAt={updatedAt}
        publicationMode={mode}
        allowedSeasons={allowedSeasons}
        width="slate"
      />
      <main
        id="main-content"
        tabIndex={-1}
        className={clsx(
          "mx-auto w-full flex-1 px-4 sm:px-6 sm:space-y-6 sm:py-8",
          isBracket ? "max-w-[1360px]" : "max-w-[1200px]",
          PHONE_PAGE_RHYTHM,
        )}
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h1 className="text-2xl font-semibold tracking-tight text-ink sm:text-3xl">
            College Football Playoff
          </h1>
          <div className="flex flex-wrap items-center gap-3">
            <nav aria-label="CFP view" data-testid="cfp-view-toggle" className={segmentedGroupClass("md")}>
              {(["games", "bracket"] as const).map((item) => (
                <Link
                  key={item}
                  href={viewHrefs[item]}
                  aria-current={view === item ? "page" : undefined}
                  data-testid={`cfp-view-${item}`}
                  className={segmentedItemClass(view === item, "md")}
                >
                  {item === "games" ? "Games" : "Bracket"}
                </Link>
              ))}
            </nav>
            <Link
              href={regularHref}
              className="inline-flex min-h-11 items-center text-sm font-semibold text-accent-ink hover:underline"
            >
              Regular season →
            </Link>
          </div>
        </div>

        {!isBracket && (
          <nav aria-label="CFP rounds" className="grid grid-cols-2 gap-1.5 sm:grid-cols-4 sm:gap-2">
            {CFP_ROUNDS.map((item) => (
              <Link
                key={item}
                href={roundHrefs[item]}
                aria-current={item === round ? "page" : undefined}
                className={clsx(
                  "flex min-h-10 items-center justify-center rounded-lg border px-2.5 py-1.5 text-center text-xs font-semibold focus-visible:outline-2 focus-visible:outline-accent sm:min-h-11 sm:px-3 sm:py-2 sm:text-sm",
                  item === round
                    ? "border-accent-line bg-accent-soft text-accent-ink"
                    : "border-line bg-surface-card text-ink hover:border-accent-line",
                )}
              >
                {CFP_ROUND_LABELS[item]}
              </Link>
            ))}
          </nav>
        )}

        {mode === "predictions" && !isBracket && (
          <Card as="section" aria-label="CFP record" padding="sm" className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="font-semibold text-ink">CFP record</h2>
              <p className="hidden text-xs text-ink-muted sm:block">Separate from regular season (Weeks 0–15)</p>
            </div>
            <div className="flex flex-wrap gap-x-5 gap-y-2 sm:gap-x-12">
              <div>
                <p className="text-[11px] uppercase text-ink-muted">Spread</p>
                <p data-testid="cfp-record-spread" className="font-mono text-sm font-semibold tabular-nums text-ink sm:text-lg">
                  {formatRecord(spreadRecord)}
                </p>
              </div>
              <div>
                <p className="text-[11px] uppercase text-ink-muted">Total</p>
                <p data-testid="cfp-record-total" className="font-mono text-sm font-semibold tabular-nums text-ink sm:text-lg">
                  {formatRecord(totalRecord)}
                </p>
              </div>
            </div>
          </Card>
        )}

        {isBracket ? (
          <CfpBracket
            projection={projection}
            initialRound={round}
            mode={mode}
            onInspectGame={(id) => setSelectedGameId(id)}
          />
        ) : (
          <section aria-label={`${CFP_ROUND_LABELS[round]} games`}>
            <h2 className="text-xl font-semibold text-ink">{CFP_ROUND_LABELS[round]}</h2>
            <p className="mb-3 mt-1 text-xs text-ink-muted">
              Data published {etDateTime(updatedAt)}. Schedules, lines and results reflect published data.
            </p>
            {roundGames.length === 0 ? (
              <Notice tone="empty">Matchups will appear after they are confirmed.</Notice>
            ) : (
              <ul className="grid gap-3.5 sm:grid-cols-2">
                {roundGames.map((raw) => (
                  <CfpGameCard
                    key={raw.gameId}
                    raw={raw}
                    projection={projection}
                    mode={mode}
                    now={now}
                    onInspect={(id) => setSelectedGameId(id)}
                  />
                ))}
              </ul>
            )}
          </section>
        )}
      </main>
      <Footer publicationMode={mode} width="slate" />

      <CfpMatchupSheet
        game={selectedGame}
        projection={projection}
        ratings={ratings}
        mode={mode}
        onClose={() => setSelectedGameId(null)}
      />
    </div>
  );
}
