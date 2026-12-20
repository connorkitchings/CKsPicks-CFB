"use client";

import clsx from "clsx";
import { Card } from "@/components/ui/Card";
import TeamLogo from "@/components/TeamLogo";
import { AwaitingTag } from "./AwaitingTag";
import { ResultBadge } from "./ResultBadge";
import {
  cfpGameView,
  marketFavorite,
  outrightDisagreement,
  predictedWinner,
  projectedScores,
  type CfpGame,
  type CfpProjection,
} from "@/lib/cfp";
import { marketSpreadView, modelSpreadView, spreadLabel } from "@/lib/betting-format";
import { etWeekdayDateKickoff } from "@/lib/time-et";
import { leanFor } from "@/lib/slate";
import type { Game } from "@/lib/queries";

function BetBandCell({ game, kind }: { game: Game; kind: "spread" | "total" }) {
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
  const edge = game.publicationMode === "predictions" ? (spread ? game.edgeSpread : game.edgeTotal) : null;
  const isZeroEdgeTie = lean !== null && edge === 0;

  return (
    <div className="min-w-0 space-y-1 px-3.5 py-2.5 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-1 text-xs font-medium uppercase tracking-wide text-ink-muted">
        <span>{kind}</span>
        {grade && <ResultBadge grade={grade} />}
      </div>
      {model !== null && (
        <p className="flex items-baseline justify-between gap-2 text-ink-muted">
          <span>Model</span>
          <span className="truncate font-semibold tabular-nums text-ink">{model}</span>
        </p>
      )}
      <p className="flex items-baseline justify-between gap-2 text-ink-muted">
        <span>Market</span>
        <span className="truncate font-semibold tabular-nums text-ink">{market}</span>
      </p>
      {lean && (
        <p className="pt-0.5 text-xs font-semibold text-accent-ink">
          {lean.pick}{" "}
          <span className="font-normal text-ink-muted">
            {isZeroEdgeTie ? "· 0.0 pts (tie-break)" : `· ${lean.edge.toFixed(1)} pts`}
          </span>
        </p>
      )}
      {!lean && model !== null && (
        <p className="pt-0.5 text-xs text-ink-muted">
          {model === "—" ? "No pregame forecast" : market === "—" ? "No market line" : "No lean"}
        </p>
      )}
    </div>
  );
}

function TeamRow({
  team,
  seed,
  actual,
  projected,
  isActualWinner,
  isModelFavorite,
  showModel,
}: {
  team: string;
  seed: number | null | undefined;
  actual: number | null;
  projected: number | null;
  isActualWinner: boolean;
  isModelFavorite: boolean;
  showModel: boolean;
}) {
  const roundedProj = projected !== null ? Math.round(projected) : null;
  return (
    <div className="flex items-center gap-2.5">
      <TeamLogo name={team} px={28} />
      <div className="flex min-w-0 flex-1 items-baseline gap-1.5">
        {seed != null && (
          <span className="shrink-0 font-mono text-xs font-semibold tabular-nums text-ink-muted">
            #{seed}
          </span>
        )}
        <span
          className={clsx(
            "truncate text-sm",
            isActualWinner ? "font-semibold text-accent-ink" : "font-medium text-ink",
          )}
        >
          {team}
        </span>
        {showModel && isModelFavorite && actual === null && (
          <span
            className="shrink-0 rounded bg-accent-soft px-1.5 py-0.5 text-[11px] font-medium text-accent-ink"
            title="Model outright winner"
          >
            Fav
          </span>
        )}
      </div>
      <div className="ml-auto flex shrink-0 items-baseline gap-2.5 font-mono tabular-nums">
        {showModel && roundedProj !== null && (
          <span
            className={clsx(
              "text-xs text-ink-muted",
              actual === null && "text-sm font-semibold text-ink",
            )}
            title={`Projected score (${projected!.toFixed(1)})`}
          >
            {actual !== null ? `Proj ${roundedProj}` : roundedProj}
          </span>
        )}
        {actual !== null && (
          <span
            className={clsx(
              "min-w-[2ch] text-right text-base font-bold",
              isActualWinner ? "text-ink" : "text-ink-muted",
            )}
          >
            {actual}
          </span>
        )}
      </div>
    </div>
  );
}

export function CfpGameCard({
  raw,
  projection,
  mode,
  now,
  onInspect,
}: {
  raw: CfpGame;
  projection: CfpProjection;
  mode: "predictions" | "market";
  now: Date;
  onInspect: (gameId: number) => void;
}) {
  const game = cfpGameView(raw, projection, mode);
  const showModel = mode === "predictions";
  const final = raw.homePoints !== null && raw.awayPoints !== null;
  const actualWinner = final ? (raw.homePoints! > raw.awayPoints! ? "home" : "away") : null;
  const proj = showModel ? projectedScores(raw.predictedSpread, raw.predictedTotal) : null;
  const modelWinSide = showModel ? predictedWinner(raw) : null;
  const marketFavSide = showModel ? marketFavorite(raw) : null;
  const hasWinnerDisagreement = showModel && outrightDisagreement(raw);
  const modelWinTeam = modelWinSide === "home" ? raw.homeTeam : modelWinSide === "away" ? raw.awayTeam : null;
  const marketFavTeam = marketFavSide === "home" ? raw.homeTeam : marketFavSide === "away" ? raw.awayTeam : null;

  return (
    <Card as="li" padding="none" className="flex flex-col overflow-hidden">
      <div className="space-y-2.5 p-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-muted">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            {raw.bowlName && raw.bowlName !== "First Round" && (
              <span className="font-semibold text-ink">{raw.bowlName}</span>
            )}
            <span className="tabular-nums">{etWeekdayDateKickoff(game.startDate)}</span>
            {showModel && raw.retrospective && (
              <span className="rounded bg-surface-inset px-1.5 py-0.5 text-[11px] font-medium text-ink-muted ring-1 ring-inset ring-line">
                Retrospective
              </span>
            )}
            {final && (
              <span className="rounded bg-surface-inset px-1.5 py-0.5 text-[11px] font-semibold text-ink">
                Final
              </span>
            )}
            <AwaitingTag game={game} now={now} />
          </div>
          <button
            type="button"
            onClick={() => onInspect(raw.gameId)}
            data-testid={`cfp-details-${raw.gameId}`}
            className="inline-flex min-h-8 items-center rounded-md border border-line bg-surface-elevated px-2.5 py-1 text-xs font-semibold text-ink transition-colors hover:border-accent hover:text-accent-ink focus-visible:outline-2 focus-visible:outline-accent"
          >
            Matchup →
          </button>
        </div>

        <div className="space-y-2">
          {showModel && proj !== null && !final && (
            <div className="flex justify-end text-[11px] font-medium uppercase tracking-wide text-ink-muted">
              Proj
            </div>
          )}
          <TeamRow
            team={raw.awayTeam}
            seed={raw.awaySeed}
            actual={raw.awayPoints}
            projected={proj?.away ?? null}
            isActualWinner={actualWinner === "away"}
            isModelFavorite={modelWinSide === "away"}
            showModel={showModel}
          />
          <TeamRow
            team={raw.homeTeam}
            seed={raw.homeSeed}
            actual={raw.homePoints}
            projected={proj?.home ?? null}
            isActualWinner={actualWinner === "home"}
            isModelFavorite={modelWinSide === "home"}
            showModel={showModel}
          />
        </div>

        {hasWinnerDisagreement && modelWinTeam && marketFavTeam && (
          <div
            data-testid={`cfp-winner-disagreement-${raw.gameId}`}
            className="flex flex-wrap items-center gap-1.5 rounded-md border border-accent-line bg-accent-soft/70 px-2.5 py-1.5 text-xs text-ink"
          >
            <span className="font-semibold text-accent-ink">Winner disagreement:</span>
            <span>
              Model picks <strong className="font-semibold">{modelWinTeam}</strong> · Market favors{" "}
              <strong className="font-semibold">{marketFavTeam}</strong>
            </span>
          </div>
        )}
      </div>

      <div className="mt-auto grid grid-cols-2 divide-x divide-line border-t border-line bg-surface-inset/50">
        <BetBandCell game={game} kind="spread" />
        <BetBandCell game={game} kind="total" />
      </div>
    </Card>
  );
}
