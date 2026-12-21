"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import clsx from "clsx";
import TeamLogo from "@/components/TeamLogo";
import {
  CFP_ROUNDS,
  CFP_ROUND_LABELS,
  CFP_ROUND_SHORT,
  outrightDisagreement,
  predictedWinner,
  previousCfpResult,
  projectedScores,
  teamBracketPath,
  type CfpBracketSlot,
  type CfpGame,
  type CfpProjection,
  type CfpRound,
} from "@/lib/cfp";
import { etWeekdayDateKickoff } from "@/lib/time-et";

/** Short bowl label for compact bracket headers. */
function shortBowl(name: string): string {
  return name
    .replace(/^Chick-fil-A\s+/i, "")
    .replace(/^Goodyear\s+/i, "")
    .replace(/^Vrbo\s+/i, "")
    .replace(/^Capital One\s+/i, "")
    .replace(/^Allstate\s+/i, "")
    .replace(/\s+Game$/i, "")
    .replace(/\s+Classic$/i, "");
}

function TrophyIcon({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.75} className={className} aria-hidden="true">
      <path strokeLinecap="round" strokeLinejoin="round" d="M8 21h8m-4-4v4m-5-17h10v5a5 5 0 0 1-10 0V4Zm0 2H4v2a3 3 0 0 0 3 3m10-5h3v2a3 3 0 0 1-3 3" />
    </svg>
  );
}

function BracketTeamRow({
  team,
  seed,
  score,
  projected,
  isWinner,
  isBye,
  isModelFav,
  isSelected,
  showModel,
  onSelectTeam,
}: {
  team: string | null;
  seed: number | null;
  score: number | null;
  projected: number | null;
  isWinner: boolean;
  isBye: boolean;
  isModelFav: boolean;
  isSelected: boolean;
  showModel: boolean;
  onSelectTeam: (team: string) => void;
}) {
  if (!team) {
    return (
      <div className="flex min-h-8 items-center justify-between gap-2 px-2.5 py-1 text-xs italic text-ink-faint">
        <span>TBD</span>
      </div>
    );
  }
  const roundedProj = projected !== null ? Math.round(projected) : null;
  return (
    <button
      type="button"
      onClick={(e) => {
        e.stopPropagation();
        onSelectTeam(team);
      }}
      aria-pressed={isSelected}
      className={clsx(
        "flex w-full min-h-8 items-center gap-2 px-2.5 py-1 text-left text-xs transition-colors motion-reduce:transition-none focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent",
        isSelected ? "bg-accent-soft text-accent-ink" : "hover:bg-surface-inset/70",
      )}
    >
      <TeamLogo name={team} px={18} />
      {seed !== null && (
        <span className="w-4 shrink-0 font-mono text-[11px] font-semibold tabular-nums text-ink-muted">
          {seed}
        </span>
      )}
      <span
        className={clsx(
          "min-w-0 flex-1 truncate",
          isWinner ? "font-bold text-ink" : "font-medium text-ink",
          isSelected && "font-bold text-accent-ink",
        )}
      >
        {team}
      </span>
      {isBye && (
        <span className="shrink-0 rounded bg-surface-inset px-1 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-ink-muted ring-1 ring-inset ring-line">
          Bye
        </span>
      )}
      {showModel && isModelFav && score === null && (
        <span
          className="h-1.5 w-1.5 shrink-0 rounded-full bg-accent"
          title="Model favorite"
          aria-label="Model favorite"
        />
      )}
      <span className="ml-auto shrink-0 font-mono tabular-nums">
        {score !== null ? (
          <span className={clsx("text-xs", isWinner ? "font-bold text-ink" : "text-ink-muted")}>
            {score}
          </span>
        ) : showModel && roundedProj !== null ? (
          <span className="text-[11px] font-semibold text-ink-muted" title={`Projected score (${projected!.toFixed(1)})`}>
            <span className="mr-0.5 text-[10px] font-normal text-ink-faint">Proj</span>
            {roundedProj}
          </span>
        ) : null}
      </span>
    </button>
  );
}

function BracketSlotCard({
  slot,
  game,
  seeds,
  feeders,
  mode,
  selectedTeam,
  pathState,
  isDimmed,
  onSelectTeam,
  onInspectGame,
  isChampionship = false,
}: {
  slot: CfpBracketSlot;
  game: CfpGame | null;
  seeds: Record<string, number>;
  feeders: CfpBracketSlot[];
  mode: "predictions" | "market";
  selectedTeam: string | null;
  pathState: "completed" | "future" | null;
  isDimmed: boolean;
  onSelectTeam: (team: string) => void;
  onInspectGame: (gameId: number) => void;
  isChampionship?: boolean;
}) {
  const showModel = mode === "predictions";
  const final = game !== null && game.homePoints !== null && game.awayPoints !== null;
  const winner = final ? (game!.homePoints! > game!.awayPoints! ? "home" : "away") : null;
  const proj = showModel && game ? projectedScores(game.predictedSpread, game.predictedTotal) : null;
  const modelWin = showModel && game ? predictedWinner(game) : null;
  const hasDisagreement = showModel && game ? outrightDisagreement(game) : false;

  const topPlaceholder = feeders[0] ? `Winner ${shortBowl(feeders[0].bowlName)}` : "TBD";
  const bottomPlaceholder = feeders[1] ? `Winner ${shortBowl(feeders[1].bowlName)}` : "TBD";

  return (
    <div
      data-slot-id={slot.id}
      data-highlighted={pathState !== null ? "true" : undefined}
      data-path-state={pathState ?? undefined}
      className={clsx(
        "relative flex flex-col overflow-hidden rounded-xl border bg-surface-card transition-all motion-reduce:transition-none",
        pathState === "completed"
          ? "border-accent ring-2 ring-accent/30 shadow-xs"
          : pathState === "future"
            ? "border-accent/80 border-dashed ring-1 ring-accent/20"
            : isChampionship
              ? "border-accent-line shadow-xs"
              : "border-line hover:border-line-strong",
        isDimmed && "opacity-45",
      )}
    >
      <div
        className={clsx(
          "flex items-center justify-between gap-2 border-b px-2.5 py-1.5 text-[11px]",
          isChampionship
            ? "border-accent-line bg-accent-soft/75 text-accent-ink"
            : "border-line bg-surface-inset/60 text-ink-muted",
        )}
      >
        <div className="flex min-w-0 items-center gap-1.5">
          {isChampionship && <TrophyIcon className="h-3.5 w-3.5 shrink-0" />}
          <span className="truncate font-semibold">{shortBowl(slot.bowlName)}</span>
        </div>
        {game ? (
          <button
            type="button"
            onClick={() => onInspectGame(game.gameId)}
            aria-label={`Inspect ${game.awayTeam} vs ${game.homeTeam}`}
            className="shrink-0 rounded px-1.5 py-0.5 text-[11px] font-semibold text-accent-ink hover:bg-accent-soft focus-visible:outline-2 focus-visible:outline-accent"
          >
            Details
          </button>
        ) : (
          <span className="shrink-0 tabular-nums">{slot.location ?? ""}</span>
        )}
      </div>

      {game ? (
        <div className="divide-y divide-line">
          <BracketTeamRow
            team={game.awayTeam}
            seed={game.awaySeed ?? seeds[game.awayTeam] ?? null}
            score={game.awayPoints}
            projected={proj?.away ?? null}
            isWinner={winner === "away"}
            isBye={Boolean(game.awayBye)}
            isModelFav={modelWin === "away"}
            isSelected={selectedTeam === game.awayTeam}
            showModel={showModel}
            onSelectTeam={onSelectTeam}
          />
          <BracketTeamRow
            team={game.homeTeam}
            seed={game.homeSeed ?? seeds[game.homeTeam] ?? null}
            score={game.homePoints}
            projected={proj?.home ?? null}
            isWinner={winner === "home"}
            isBye={Boolean(game.homeBye)}
            isModelFav={modelWin === "home"}
            isSelected={selectedTeam === game.homeTeam}
            showModel={showModel}
            onSelectTeam={onSelectTeam}
          />
        </div>
      ) : (
        <div className="divide-y divide-line">
          <div className="flex min-h-8 items-center px-2.5 py-1 text-xs text-ink-faint">
            {slot.byeTeam ? (
              <span className="font-medium text-ink">{slot.byeTeam}</span>
            ) : (
              <span className="italic">{topPlaceholder}</span>
            )}
          </div>
          <div className="flex min-h-8 items-center px-2.5 py-1 text-xs italic text-ink-faint">
            {bottomPlaceholder}
          </div>
        </div>
      )}

      <div className="flex items-center justify-between gap-2 border-t border-line bg-surface-inset/30 px-2.5 py-1 text-[10px] text-ink-muted">
        <span className="truncate tabular-nums">
          {etWeekdayDateKickoff(new Date(game?.startDate ?? slot.startDate))}
        </span>
        {final ? (
          <span className="shrink-0 font-semibold text-ink">Final</span>
        ) : hasDisagreement ? (
          <span
            className="shrink-0 font-semibold text-accent-ink"
            title="Model and market pick different outright winners"
            aria-label="Model and market pick different outright winners"
          >
            Model ≠ Market
          </span>
        ) : slot.venue ? (
          <span className="truncate">{slot.venue}</span>
        ) : null}
      </div>
    </div>
  );
}

/** Deterministic SVG connector between two columns of slots. */
function ConnectorColumn({
  edges,
  completedEdges,
  futureEdges,
}: {
  edges: { key: string; y1: number; y2: number }[];
  completedEdges: Set<string>;
  futureEdges: Set<string>;
}) {
  return (
    <svg
      viewBox="0 0 36 100"
      preserveAspectRatio="none"
      className="h-full w-full overflow-visible"
      aria-hidden="true"
    >
      {edges.map((edge) => {
        const isCompleted = completedEdges.has(edge.key);
        const isFuture = !isCompleted && futureEdges.has(edge.key);
        return (
          <path
            key={edge.key}
            d={`M 0 ${edge.y1} H 18 V ${edge.y2} H 36`}
            fill="none"
            vectorEffect="non-scaling-stroke"
            strokeDasharray={isFuture ? "5 4" : undefined}
            className={clsx(
              "transition-colors motion-reduce:transition-none",
              isCompleted || isFuture ? "stroke-accent" : "stroke-line-strong",
            )}
            strokeWidth={isCompleted ? 2.5 : isFuture ? 2 : 1.5}
          />
        );
      })}
    </svg>
  );
}

export function CfpBracket({
  projection,
  initialRound,
  mode,
  onInspectGame,
}: {
  projection: CfpProjection;
  initialRound: CfpRound;
  mode: "predictions" | "market";
  onInspectGame: (gameId: number) => void;
}) {
  const [selectedTeam, setSelectedTeam] = useState<string | null>(null);
  const [mobileRound, setMobileRound] = useState<CfpRound>(initialRound);
  const carouselRef = useRef<HTMLDivElement>(null);

  const bracket = projection.bracket;
  const gameById = useMemo(
    () => new Map(projection.games.map((g) => [g.gameId, g])),
    [projection.games],
  );

  const path = useMemo(
    () => teamBracketPath(bracket, projection.games, selectedTeam),
    [bracket, projection.games, selectedTeam],
  );
  const completedSlots = useMemo(() => new Set(path.completedSlotIds), [path.completedSlotIds]);
  const futureSlots = useMemo(() => new Set(path.futureSlotIds), [path.futureSlotIds]);
  const completedEdges = useMemo(() => new Set(path.completedEdgeKeys), [path.completedEdgeKeys]);
  const futureEdges = useMemo(() => new Set(path.futureEdgeKeys), [path.futureEdgeKeys]);
  const slotPathState = (slotId: string): "completed" | "future" | null =>
    completedSlots.has(slotId) ? "completed" : futureSlots.has(slotId) ? "future" : null;

  // Escape clears selected team path.
  useEffect(() => {
    if (!selectedTeam) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSelectedTeam(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selectedTeam]);

  // Scroll mobile carousel to initialRound on mount.
  useEffect(() => {
    const el = carouselRef.current;
    if (!el) return;
    const slide = el.querySelector<HTMLElement>(`[data-mobile-round="${initialRound}"]`);
    if (slide) {
      el.scrollTo({ left: slide.offsetLeft, behavior: "instant" });
    }
  }, [initialRound]);

  if (!bracket || bracket.slots.length === 0) {
    return (
      <div className="rounded-xl border border-line bg-surface-card p-6 text-center text-sm text-ink-muted">
        Bracket topology is not yet published.
      </div>
    );
  }

  const toggleTeam = (team: string) => {
    setSelectedTeam((prev) => (prev === team ? null : team));
  };

  const scrollToMobileRound = (target: CfpRound) => {
    setMobileRound(target);
    const el = carouselRef.current;
    if (!el) return;
    const slide = el.querySelector<HTMLElement>(`[data-mobile-round="${target}"]`);
    if (!slide) return;
    const prefersReduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    el.scrollTo({ left: slide.offsetLeft, behavior: prefersReduced ? "instant" : "smooth" });
  };

  const slotsByRound = (round: CfpRound) => bracket.slots.filter((s) => s.round === round);
  const feedersFor = (slotId: string) => bracket.slots.filter((s) => s.feedsInto === slotId);
  const slotById = new Map(bracket.slots.map((s) => [s.id, s]));

  const r1Slots = slotsByRound(1);
  const qfSlots = slotsByRound(2);
  const sfSlots = slotsByRound(3);
  const ncgSlots = slotsByRound(4);

  // Y centers (0..100) for 4-row R1/QF, 2-row SF, 1-row NCG.
  const yForIndex = (idx: number, total: number) => ((idx + 0.5) / Math.max(total, 1)) * 100;
  const r1ToQfEdges = r1Slots
    .map((s, i) => {
      const targetIdx = qfSlots.findIndex((q) => q.id === s.feedsInto);
      if (targetIdx < 0) return null;
      return { key: `${s.id}->${s.feedsInto}`, y1: yForIndex(i, r1Slots.length), y2: yForIndex(targetIdx, qfSlots.length) };
    })
    .filter((e): e is NonNullable<typeof e> => e !== null);

  const qfToSfEdges = qfSlots
    .map((s, i) => {
      const targetIdx = sfSlots.findIndex((sf) => sf.id === s.feedsInto);
      if (targetIdx < 0) return null;
      return { key: `${s.id}->${s.feedsInto}`, y1: yForIndex(i, qfSlots.length), y2: yForIndex(targetIdx, sfSlots.length) };
    })
    .filter((e): e is NonNullable<typeof e> => e !== null);

  const sfToNcgEdges = sfSlots
    .map((s, i) => {
      const targetIdx = ncgSlots.findIndex((n) => n.id === s.feedsInto);
      if (targetIdx < 0) return null;
      return { key: `${s.id}->${s.feedsInto}`, y1: yForIndex(i, sfSlots.length), y2: yForIndex(targetIdx, ncgSlots.length) };
    })
    .filter((e): e is NonNullable<typeof e> => e !== null);

  return (
    <section aria-label="College Football Playoff bracket" data-testid="cfp-bracket" className="space-y-4">
      {/* Interactive path status bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-muted">
        <p>
          Select any team to trace its championship path, or open <strong className="font-semibold text-ink">Details</strong> for full matchup context.
        </p>
        {selectedTeam && (
          <div
            data-testid="cfp-path-pill"
            className="inline-flex flex-wrap items-center gap-2 rounded-full border border-accent-line bg-accent-soft px-3 py-1 text-xs font-semibold text-accent-ink"
          >
            <span>
              Path: {selectedTeam}
              {path.eliminated && path.eliminatedRound
                ? ` · Eliminated in ${CFP_ROUND_SHORT[path.eliminatedRound]}`
                : path.completedSlotIds.length > 0 && path.futureSlotIds.length > 0
                  ? " · Solid = advanced, dashed = potential"
                  : path.futureSlotIds.length > 0
                    ? " · Dashed = potential path"
                    : ""}
            </span>
            <button
              type="button"
              onClick={() => setSelectedTeam(null)}
              className="rounded-full px-1 hover:bg-accent/15 focus-visible:outline-2 focus-visible:outline-accent"
            >
              Clear
            </button>
          </div>
        )}
      </div>

      {/* Desktop horizontal 12-team bracket (>= 1024px) */}
      <div className="hidden lg:block">
        <div className="grid grid-cols-[1fr_28px_1fr_28px_1fr_28px_1.05fr] items-stretch gap-y-3">
          {/* Column headers */}
          {CFP_ROUNDS.map((r, idx) => (
            <div
              key={r}
              style={{ gridColumn: idx * 2 + 1 }}
              className="pb-1 text-center text-xs font-semibold uppercase tracking-wider text-ink-muted"
            >
              {CFP_ROUND_LABELS[r]}
            </div>
          ))}

          {/* R1 column */}
          <div className="col-start-1 flex flex-col justify-around gap-4 py-1">
            {r1Slots.map((slot) => (
              <BracketSlotCard
                key={slot.id}
                slot={slot}
                game={slot.gameId !== null ? gameById.get(slot.gameId) ?? null : null}
                seeds={bracket.seeds}
                feeders={feedersFor(slot.id)}
                mode={mode}
                selectedTeam={selectedTeam}
                pathState={slotPathState(slot.id)}
                isDimmed={selectedTeam !== null && slotPathState(slot.id) === null}
                onSelectTeam={toggleTeam}
                onInspectGame={onInspectGame}
              />
            ))}
          </div>

          {/* R1 -> QF connectors */}
          <div className="col-start-2">
            <ConnectorColumn edges={r1ToQfEdges} completedEdges={completedEdges} futureEdges={futureEdges} />
          </div>

          {/* QF column */}
          <div className="col-start-3 flex flex-col justify-around gap-4 py-1">
            {qfSlots.map((slot) => (
              <BracketSlotCard
                key={slot.id}
                slot={slot}
                game={slot.gameId !== null ? gameById.get(slot.gameId) ?? null : null}
                seeds={bracket.seeds}
                feeders={feedersFor(slot.id)}
                mode={mode}
                selectedTeam={selectedTeam}
                pathState={slotPathState(slot.id)}
                isDimmed={selectedTeam !== null && slotPathState(slot.id) === null}
                onSelectTeam={toggleTeam}
                onInspectGame={onInspectGame}
              />
            ))}
          </div>

          {/* QF -> SF connectors */}
          <div className="col-start-4">
            <ConnectorColumn edges={qfToSfEdges} completedEdges={completedEdges} futureEdges={futureEdges} />
          </div>

          {/* SF column */}
          <div className="col-start-5 flex flex-col justify-around gap-6 py-1">
            {sfSlots.map((slot) => (
              <BracketSlotCard
                key={slot.id}
                slot={slot}
                game={slot.gameId !== null ? gameById.get(slot.gameId) ?? null : null}
                seeds={bracket.seeds}
                feeders={feedersFor(slot.id)}
                mode={mode}
                selectedTeam={selectedTeam}
                pathState={slotPathState(slot.id)}
                isDimmed={selectedTeam !== null && slotPathState(slot.id) === null}
                onSelectTeam={toggleTeam}
                onInspectGame={onInspectGame}
              />
            ))}
          </div>

          {/* SF -> NCG connectors */}
          <div className="col-start-6">
            <ConnectorColumn edges={sfToNcgEdges} completedEdges={completedEdges} futureEdges={futureEdges} />
          </div>

          {/* Championship destination */}
          <div className="col-start-7 flex flex-col justify-center py-1">
            {ncgSlots.map((slot) => (
              <BracketSlotCard
                key={slot.id}
                slot={slot}
                game={slot.gameId !== null ? gameById.get(slot.gameId) ?? null : null}
                seeds={bracket.seeds}
                feeders={feedersFor(slot.id)}
                mode={mode}
                selectedTeam={selectedTeam}
                pathState={slotPathState(slot.id)}
                isDimmed={selectedTeam !== null && slotPathState(slot.id) === null}
                onSelectTeam={toggleTeam}
                onInspectGame={onInspectGame}
                isChampionship
              />
            ))}
          </div>
        </div>
      </div>

      {/* Mobile & tablet purpose-built snap carousel (< 1024px) */}
      <div className="space-y-3 lg:hidden" data-testid="cfp-bracket-mobile">
        <div className="flex items-center justify-between gap-2">
          <div role="tablist" aria-label="Bracket rounds" className="grid flex-1 grid-cols-4 gap-1 rounded-lg border border-line bg-surface-inset p-0.5">
            {CFP_ROUNDS.map((r) => (
              <button
                key={r}
                type="button"
                role="tab"
                aria-selected={mobileRound === r}
                onClick={() => scrollToMobileRound(r)}
                className={clsx(
                  "min-h-10 rounded-md px-2 text-xs font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-accent",
                  mobileRound === r ? "bg-surface-card text-ink shadow-2xs" : "text-ink-muted hover:text-ink",
                )}
              >
                {CFP_ROUND_SHORT[r]}
              </button>
            ))}
          </div>
        </div>

        <div
          ref={carouselRef}
          className="flex snap-x snap-mandatory overflow-x-auto pb-2"
          onScroll={(e) => {
            const container = e.currentTarget;
            const center = container.scrollLeft + container.clientWidth / 2;
            for (const r of CFP_ROUNDS) {
              const slide = container.querySelector<HTMLElement>(`[data-mobile-round="${r}"]`);
              if (slide && center >= slide.offsetLeft && center <= slide.offsetLeft + slide.offsetWidth) {
                if (mobileRound !== r) setMobileRound(r);
                break;
              }
            }
          }}
        >
          {CFP_ROUNDS.map((r) => {
            const roundSlots = slotsByRound(r);
            return (
              <div
                key={r}
                data-mobile-round={r}
                className="w-full shrink-0 snap-start space-y-2.5 px-0.5"
              >
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-ink">{CFP_ROUND_LABELS[r]}</h3>
                  <div className="flex items-center gap-2 text-xs">
                    {r > 1 && (
                      <button
                        type="button"
                        onClick={() => scrollToMobileRound((r - 1) as CfpRound)}
                        className="font-medium text-accent-ink hover:underline"
                      >
                        ← {CFP_ROUND_SHORT[(r - 1) as CfpRound]}
                      </button>
                    )}
                    {r < 4 && (
                      <button
                        type="button"
                        onClick={() => scrollToMobileRound((r + 1) as CfpRound)}
                        className="font-medium text-accent-ink hover:underline"
                      >
                        {CFP_ROUND_SHORT[(r + 1) as CfpRound]} →
                      </button>
                    )}
                  </div>
                </div>
                <div className="space-y-3">
                  {roundSlots.map((slot) => {
                    const game = slot.gameId !== null ? gameById.get(slot.gameId) ?? null : null;
                    const nextSlot = slot.feedsInto ? slotById.get(slot.feedsInto) : null;
                    const awayPrev = game ? previousCfpResult(projection.games, game.awayTeam, game.round) : null;
                    return (
                      <div key={slot.id} className="space-y-1">
                        {awayPrev && awayPrev.homePoints !== null && awayPrev.awayPoints !== null && (
                          <p className="px-1 text-[11px] text-ink-muted">
                            {game!.awayTeam} def.{" "}
                            {awayPrev.homeTeam === game!.awayTeam ? awayPrev.awayTeam : awayPrev.homeTeam}{" "}
                            {Math.max(awayPrev.homePoints, awayPrev.awayPoints)}–{Math.min(awayPrev.homePoints, awayPrev.awayPoints)}
                          </p>
                        )}
                        <BracketSlotCard
                          slot={slot}
                          game={game}
                          seeds={bracket.seeds}
                          feeders={feedersFor(slot.id)}
                          mode={mode}
                          selectedTeam={selectedTeam}
                          pathState={slotPathState(slot.id)}
                          isDimmed={selectedTeam !== null && slotPathState(slot.id) === null}
                          onSelectTeam={toggleTeam}
                          onInspectGame={onInspectGame}
                          isChampionship={r === 4}
                        />
                        {nextSlot && (
                          <button
                            type="button"
                            onClick={() => scrollToMobileRound(nextSlot.round)}
                            className="px-1 text-[11px] font-medium text-accent-ink hover:underline"
                          >
                            Advances to {shortBowl(nextSlot.bowlName)} →
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
