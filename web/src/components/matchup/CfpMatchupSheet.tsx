"use client";

import { useEffect, useId, useRef } from "react";
import Link from "next/link";
import clsx from "clsx";
import TeamLogo from "@/components/TeamLogo";
import { RankChip } from "@/components/ui/RankChip";
import { ResultBadge } from "@/components/slate/ResultBadge";
import {
  CFP_ROUND_LABELS,
  cfpGameView,
  marketFavorite,
  outrightDisagreement,
  predictedWinner,
  previousCfpResult,
  projectedScores,
  type CfpGame,
  type CfpProjection,
  type CfpTeamRating,
} from "@/lib/cfp";
import { marketSpreadView, modelSpreadView, spreadLabel } from "@/lib/betting-format";
import { etWeekdayDateKickoff } from "@/lib/time-et";
import { leanFor } from "@/lib/slate";
import { teamHref } from "@/lib/team-routes";

function formatRating(val: number): string {
  return val >= 0 ? `+${val.toFixed(2)}` : val.toFixed(2);
}

function formatPrevGame(prev: CfpGame | null, team: string, hasBye: boolean | null | undefined): string {
  if (hasBye) return "First-round bye";
  if (!prev || prev.homePoints === null || prev.awayPoints === null) return "—";
  const isHome = prev.homeTeam === team;
  const opp = isHome ? prev.awayTeam : prev.homeTeam;
  const teamPts = isHome ? prev.homePoints : prev.awayPoints;
  const oppPts = isHome ? prev.awayPoints : prev.homePoints;
  const verb = teamPts > oppPts ? "def." : "lost to";
  return `R${prev.round}: ${verb} ${opp} ${teamPts}–${oppPts}`;
}

export function CfpMatchupSheet({
  game,
  projection,
  ratings,
  mode,
  onClose,
}: {
  game: CfpGame | null;
  projection: CfpProjection;
  ratings: Record<string, CfpTeamRating> | null;
  mode: "predictions" | "market";
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (game) {
      if (!dialog.open) dialog.showModal();
      dialog.querySelector<HTMLElement>(`[id="${CSS.escape(titleId)}"]`)?.focus({ preventScroll: true });
    } else if (dialog.open) {
      dialog.close();
    }
  }, [game, titleId]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    const handleClose = () => onClose();
    dialog.addEventListener("close", handleClose);
    return () => dialog.removeEventListener("close", handleClose);
  }, [onClose]);

  if (!game) {
    return <dialog ref={dialogRef} aria-hidden="true" className="hidden" />;
  }

  const showModel = mode === "predictions";
  const view = cfpGameView(game, projection, mode);
  const final = game.homePoints !== null && game.awayPoints !== null;
  const proj = showModel ? projectedScores(game.predictedSpread, game.predictedTotal) : null;
  const modelWinSide = showModel ? predictedWinner(game) : null;
  const marketFavSide = showModel ? marketFavorite(game) : null;
  const hasWinnerDisagreement = showModel && outrightDisagreement(game);
  const modelWinTeam = modelWinSide === "home" ? game.homeTeam : modelWinSide === "away" ? game.awayTeam : null;
  const marketFavTeam = marketFavSide === "home" ? game.homeTeam : marketFavSide === "away" ? game.awayTeam : null;

  const spreadLean = leanFor(view, "spread");
  const totalLean = leanFor(view, "total");
  const awayRating = showModel && ratings ? ratings[game.awayTeam] ?? null : null;
  const homeRating = showModel && ratings ? ratings[game.homeTeam] ?? null : null;
  const awayPrev = previousCfpResult(projection.games, game.awayTeam, game.round);
  const homePrev = previousCfpResult(projection.games, game.homeTeam, game.round);

  const venueParts = [game.venue, game.location].filter(Boolean);
  const spreadEdge = view.publicationMode === "predictions" ? view.edgeSpread : null;
  const totalEdge = view.publicationMode === "predictions" ? view.edgeTotal : null;

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      data-testid="cfp-matchup-sheet"
      onClick={(e) => {
        if (e.target === dialogRef.current) onClose();
      }}
      className="fixed inset-0 m-0 h-dvh max-h-none w-full max-w-none border-0 bg-surface-card p-0 text-ink backdrop:bg-black/50 md:inset-y-0 md:left-auto md:right-0 md:max-w-lg md:border-l md:border-line"
    >
      <div className="flex h-full min-h-0 flex-col overscroll-contain">
        <header className="flex shrink-0 items-start justify-between gap-3 border-b border-line px-4 py-3.5 sm:px-5">
          <div className="min-w-0">
            <p className="text-xs font-semibold uppercase tracking-wide text-ink-muted">
              {game.bowlName && game.bowlName !== "First Round" ? game.bowlName : CFP_ROUND_LABELS[game.round]}
            </p>
            <h2 id={titleId} tabIndex={-1} className="mt-0.5 text-lg font-bold tracking-tight text-ink outline-none">
              {game.awayTeam} vs {game.homeTeam}
            </h2>
            <p className="mt-0.5 text-xs text-ink-muted">
              {etWeekdayDateKickoff(new Date(game.startDate))}
              {venueParts.length > 0 ? ` · ${venueParts.join(" · ")}` : ""}
              {game.neutralSite ? " · Neutral site" : ""}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            data-testid="cfp-matchup-close"
            className="min-h-10 shrink-0 rounded-lg border border-line px-3 text-sm font-semibold text-ink hover:border-accent hover:text-accent-ink focus-visible:outline-2 focus-visible:outline-accent"
          >
            Close
          </button>
        </header>

        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto overscroll-contain px-4 py-4 sm:px-5">
          {/* Scoreboard & Projected Score */}
          <section aria-label="Score and projection" className="rounded-xl border border-line bg-surface-inset/50 p-3.5">
            <div className="grid grid-cols-2 gap-3">
              {[
                {
                  side: "away" as const,
                  team: game.awayTeam,
                  seed: game.awaySeed,
                  actual: game.awayPoints,
                  projected: proj?.away ?? null,
                },
                {
                  side: "home" as const,
                  team: game.homeTeam,
                  seed: game.homeSeed,
                  actual: game.homePoints,
                  projected: proj?.home ?? null,
                },
              ].map((entry) => (
                <div key={entry.side} className="flex flex-col items-center gap-1.5 rounded-lg border border-line bg-surface-card p-3 text-center">
                  <TeamLogo name={entry.team} px={40} />
                  <div className="flex items-center gap-1 text-sm font-semibold text-ink">
                    {entry.seed != null && (
                      <span className="font-mono text-xs text-ink-muted">#{entry.seed}</span>
                    )}
                    <Link href={teamHref(entry.team)} className="hover:underline">
                      {entry.team}
                    </Link>
                  </div>
                  <p className="text-[11px] uppercase tracking-wide text-ink-muted">
                    {entry.side === "away" ? "Away" : "Home"}
                  </p>
                  {final && entry.actual !== null && (
                    <p className="font-mono text-2xl font-bold tabular-nums text-ink">{entry.actual}</p>
                  )}
                  {showModel && entry.projected !== null && (
                    <p className="font-mono text-xs tabular-nums text-ink-muted">
                      Proj <strong className="font-semibold text-ink">{entry.projected.toFixed(1)}</strong>
                    </p>
                  )}
                </div>
              ))}
            </div>

            {showModel && modelWinTeam && (
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-line pt-2.5 text-xs">
                <span className="text-ink-muted">
                  Model outright winner: <strong className="font-semibold text-ink">{modelWinTeam}</strong>
                </span>
                {game.retrospective && (
                  <span className="rounded bg-surface-card px-1.5 py-0.5 font-medium text-ink-muted ring-1 ring-inset ring-line">
                    Retrospective backfill
                  </span>
                )}
              </div>
            )}

            {hasWinnerDisagreement && modelWinTeam && marketFavTeam && (
              <p className="mt-2 rounded-md border border-accent-line bg-accent-soft/70 px-2.5 py-1.5 text-xs text-ink">
                <strong className="font-semibold text-accent-ink">Outright winner disagreement:</strong>{" "}
                Model favors {modelWinTeam}, while the market favors {marketFavTeam}.
              </p>
            )}
          </section>

          {/* Model vs Market */}
          <section aria-label="Market and forecast comparison" className="space-y-2">
            <h3 className="text-sm font-semibold text-ink">Spread &amp; total</h3>
            <div className="grid grid-cols-2 gap-2.5">
              {(["spread", "total"] as const).map((kind) => {
                const isSpread = kind === "spread";
                const lean = isSpread ? spreadLean : totalLean;
                const edge = isSpread ? spreadEdge : totalEdge;
                const grade = isSpread ? view.spreadResult : view.totalResult;
                const marketText = isSpread
                  ? spreadLabel(marketSpreadView(game.homeTeam, game.awayTeam, game.homeTeamSpreadLine))
                  : game.totalLine?.toFixed(1) ?? "—";
                const modelText = showModel
                  ? isSpread
                    ? spreadLabel(modelSpreadView(game.homeTeam, game.awayTeam, game.predictedSpread))
                    : game.predictedTotal?.toFixed(1) ?? "—"
                  : null;
                return (
                  <div key={kind} className="space-y-1 rounded-lg border border-line bg-surface-card p-3 text-xs">
                    <div className="flex items-center justify-between gap-1 font-semibold uppercase tracking-wide text-ink-muted">
                      <span>{kind}</span>
                      {grade && <ResultBadge grade={grade} />}
                    </div>
                    {modelText !== null && (
                      <p className="flex justify-between gap-2 text-ink-muted">
                        <span>Model</span>
                        <span className="font-semibold tabular-nums text-ink">{modelText}</span>
                      </p>
                    )}
                    <p className="flex justify-between gap-2 text-ink-muted">
                      <span>Market</span>
                      <span className="font-semibold tabular-nums text-ink">{marketText}</span>
                    </p>
                    {lean && (
                      <p className="pt-1 font-semibold text-accent-ink">
                        {lean.pick}
                        <span className="block font-normal text-ink-muted">
                          {edge === 0 ? "0.0 pts (tie-break: away/under)" : `${lean.edge.toFixed(1)} pts difference`}
                        </span>
                      </p>
                    )}
                  </div>
                );
              })}
            </div>
          </section>

          {/* Verified Week 15 Final Ratings */}
          {showModel && (awayRating || homeRating) && (
            <section aria-label="Week 15 final ratings" className="space-y-2">
              <div className="flex items-baseline justify-between gap-2">
                <h3 className="text-sm font-semibold text-ink">Week 15 V5 ratings</h3>
                <span className="text-[11px] text-ink-muted">Frozen regular-season snapshot</span>
              </div>
              <div className="overflow-hidden rounded-lg border border-line">
                <table className="w-full text-xs">
                  <thead className="bg-surface-inset/70 text-ink-muted">
                    <tr>
                      <th className="px-3 py-2 text-left font-medium">Metric</th>
                      <th className="px-3 py-2 text-right font-medium">{game.awayTeam}</th>
                      <th className="px-3 py-2 text-right font-medium">{game.homeTeam}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {[
                      { label: "Overall", awayVal: awayRating?.overallRating, awayRank: awayRating?.overallRank, homeVal: homeRating?.overallRating, homeRank: homeRating?.overallRank },
                      { label: "Offense", awayVal: awayRating?.offenseRating, awayRank: awayRating?.offenseRank, homeVal: homeRating?.offenseRating, homeRank: homeRating?.offenseRank },
                      { label: "Defense", awayVal: awayRating?.defenseRating, awayRank: awayRating?.defenseRank, homeVal: homeRating?.defenseRating, homeRank: homeRating?.defenseRank },
                    ].map((row) => (
                      <tr key={row.label}>
                        <td className="px-3 py-2 font-medium text-ink">{row.label}</td>
                        <td className="px-3 py-2 text-right font-mono tabular-nums">
                          {row.awayVal !== undefined ? (
                            <span className="inline-flex items-center gap-1.5">
                              <span>{formatRating(row.awayVal)}</span>
                              <RankChip rank={row.awayRank} total={awayRating?.cohortSize} />
                            </span>
                          ) : "—"}
                        </td>
                        <td className="px-3 py-2 text-right font-mono tabular-nums">
                          {row.homeVal !== undefined ? (
                            <span className="inline-flex items-center gap-1.5">
                              <span>{formatRating(row.homeVal)}</span>
                              <RankChip rank={row.homeRank} total={homeRating?.cohortSize} />
                            </span>
                          ) : "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {/* Postseason & Rest Context */}
          <section aria-label="Postseason context" className="space-y-2">
            <h3 className="text-sm font-semibold text-ink">Postseason &amp; rest context</h3>
            <div className="grid grid-cols-2 gap-2.5 text-xs">
              {[
                {
                  team: game.awayTeam,
                  seed: game.awaySeed,
                  bye: game.awayBye,
                  restDays: game.awayRestDays,
                  prev: awayPrev,
                },
                {
                  team: game.homeTeam,
                  seed: game.homeSeed,
                  bye: game.homeBye,
                  restDays: game.homeRestDays,
                  prev: homePrev,
                },
              ].map((entry) => (
                <div key={entry.team} className="space-y-1 rounded-lg border border-line bg-surface-card p-3">
                  <p className="font-semibold text-ink">
                    {entry.seed != null ? `#${entry.seed} ` : ""}{entry.team}
                  </p>
                  <p className="text-ink-muted">{formatPrevGame(entry.prev, entry.team, entry.bye)}</p>
                  <p className={clsx("font-mono tabular-nums text-ink-muted")}>
                    {entry.restDays != null ? `${entry.restDays} days rest` : "Rest days unavailable"}
                  </p>
                </div>
              ))}
            </div>
          </section>

          {/* Team page links */}
          <div className="flex flex-wrap gap-2 pt-1">
            {[game.awayTeam, game.homeTeam].map((team) => (
              <Link
                key={team}
                href={teamHref(team)}
                className="inline-flex min-h-10 items-center rounded-lg border border-line bg-surface-elevated px-3 text-xs font-semibold text-ink hover:border-accent hover:text-accent-ink"
              >
                {team} team page →
              </Link>
            ))}
          </div>

          {showModel && (
            <p className="border-t border-line pt-3 text-[11px] leading-relaxed text-ink-muted">
              Forecasts use frozen Week 15 V5 ratings and the existing V5 home/away convention, including at neutral sites. Postseason games do not update team ratings.
            </p>
          )}
        </div>
      </div>
    </dialog>
  );
}
