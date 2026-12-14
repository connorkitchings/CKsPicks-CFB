import clsx from "clsx";
import { Fragment } from "react";
import TeamLogo from "@/components/TeamLogo";
import { Card } from "@/components/ui/Card";
import { teamAbbr } from "@/lib/team-logos";
import { RankChip } from "@/components/ui/RankChip";
import { Eyebrow } from "@/components/ui/SectionHeading";
import {
  groupUnitRows,
  metricExposureLabel,
  sampleSizeText,
  rankLabel,
  rankTitle,
  type MetricSection,
  type UnitMatchupRow,
} from "@/lib/team-stats";

/** Fixed heights keep the two side-by-side tables' rows aligned. */
const ROW_H = "h-14 sm:h-11";
const SECTION_H = "h-8";

/** Label with a break opportunity after each slash, so "Points/possession" wraps instead of clipping. */
function Label({ text }: { text: string }) {
  return (
    <>
      {text.split("/").map((part, i) => (
        <Fragment key={i}>
          {i > 0 && (
            <>
              /<wbr />
            </>
          )}
          {part}
        </Fragment>
      ))}
    </>
  );
}

function RankBadge({
  rank,
  cohort,
  tied,
}: {
  rank: number | null;
  cohort: number | null;
  tied: boolean;
}) {
  return (
    <RankChip
      rank={rank}
      total={cohort ?? undefined}
      label={rankLabel(rank, tied)}
      title={rankTitle(rank, tied, cohort)}
    />
  );
}

/** Model ranks wrap in narrow team headers without clipping. */
function RankLine({
  label,
  rank,
  testId,
}: {
  label: string;
  rank: number | null | undefined;
  testId: string;
}) {
  if (rank === undefined) return null;
  return (
    <div
      data-testid={testId}
      className="mt-0.5 text-center text-xs leading-snug text-ink-muted max-sm:mt-0"
    >
      {/* Phones show the chip alone, inline in the header; the label stays for assistive tech and the chip's tooltip. */}
      <span className="max-sm:sr-only">{label}</span> <RankChip rank={rank} title={label} />
    </div>
  );
}

/** The team name; phones show its abbreviation (the full name stays in the tooltip and as screen-reader text). */
function TeamName({ name }: { name: string }) {
  return (
    <h3 className="break-words text-sm font-bold leading-tight tracking-tight text-ink">
      <bdi className="max-sm:hidden">{name}</bdi>
      <abbr title={name} aria-hidden className="no-underline sm:hidden">{teamAbbr(name)}</abbr>
      <bdi className="sr-only sm:hidden">{name}</bdi>
    </h3>
  );
}

/**
 * One team's offense against the other team's defense, with national ranks in
 * the shared rank color scale. (Per-row edge calculation lives in team-stats.ts but is not
 * drawn for now.)
 */
export function UnitMatchupTable({
  offenseTeam,
  defenseTeam,
  rows,
  offenseRank,
  defenseRank,
  collapsedSections,
  onToggleSection,
}: {
  offenseTeam: string;
  defenseTeam: string;
  rows: UnitMatchupRow[];
  /** The offense team's model offense rank (null when unranked; omit to hide the line). */
  offenseRank?: number | null;
  /** The defense team's model defense rank. */
  defenseRank?: number | null;
  collapsedSections?: ReadonlySet<MetricSection>;
  onToggleSection?: (section: MetricSection) => void;
}) {
  return (
    <Card padding="sm" className="min-w-0 sm:p-4">
      <div className="grid grid-cols-[1fr_auto_1fr] items-start gap-3 border-b border-line/60 pb-3 max-sm:items-center max-sm:gap-2 max-sm:pb-2">
        <div className="flex min-w-0 flex-col items-center gap-1 text-center max-sm:flex-row max-sm:flex-wrap max-sm:justify-center max-sm:gap-x-1 max-sm:gap-y-0">
          <div className="hidden lg:block"><TeamLogo name={offenseTeam} px={44} /></div>
          <TeamName name={offenseTeam} />
          <span className="text-xs font-semibold uppercase tracking-wider text-accent-ink">Offense</span>
          <RankLine label="Model Offense Rank" rank={offenseRank} testId="unit-offense-rank" />
        </div>
        <span className="mt-4 shrink-0 rounded-full max-sm:mt-0 border border-line/60 bg-surface-inset px-2 py-0.5 text-xs font-bold uppercase tracking-wider text-ink-muted">
          vs
        </span>
        <div className="flex min-w-0 flex-col items-center gap-1 text-center max-sm:flex-row max-sm:flex-wrap max-sm:justify-center max-sm:gap-x-1 max-sm:gap-y-0">
          <div className="hidden lg:block"><TeamLogo name={defenseTeam} px={44} /></div>
          <TeamName name={defenseTeam} />
          <Eyebrow as="span">Defense</Eyebrow>
          <RankLine label="Model Defense Rank" rank={defenseRank} testId="unit-defense-rank" />
        </div>
      </div>

      <table
        className="mt-2 w-full table-fixed text-xs"
        aria-label={`${offenseTeam} Offense vs ${defenseTeam} Defense`}
      >
        <colgroup>
          <col className="w-[33%] sm:w-[37%]" />
          <col className="w-[34%] sm:w-[26%]" />
          <col className="w-[33%] sm:w-[37%]" />
        </colgroup>
        <thead>
          <tr className="border-b border-line text-xs font-semibold text-ink-muted">
            <th scope="col" className="py-2 text-left font-medium sm:pl-2">
              <span className="flex items-center justify-between gap-1">
                <span>Offense<span className="sr-only"> ({offenseTeam}), value and rank</span></span>
                <span aria-hidden className="hidden sm:inline">Rank</span>
              </span>
            </th>
            <th scope="col" className="py-2 text-center font-semibold">Metric</th>
            <th scope="col" className="py-2 text-right font-medium sm:pr-2">
              <span className="flex items-center justify-between gap-1 max-sm:justify-end">
                <span aria-hidden className="hidden sm:inline">Rank</span>
                <span>Defense<span className="sr-only"> ({defenseTeam}), value and rank</span></span>
              </span>
            </th>
          </tr>
        </thead>
        {groupUnitRows(rows).map((group) => {
          const collapsible = group.section !== "possession" && Boolean(onToggleSection);
          const isCollapsed = collapsible && Boolean(collapsedSections?.has(group.section));
          return (
            <tbody key={group.section} className="divide-y divide-line/60">
              <tr className={SECTION_H}>
                <th
                  scope="rowgroup"
                  colSpan={3}
                  className="pt-3 text-center align-bottom text-xs font-semibold uppercase tracking-wider text-ink-muted"
                >
                  {collapsible ? (
                    <button
                      type="button"
                      aria-expanded={!isCollapsed}
                      onClick={() => onToggleSection?.(group.section)}
                      className="inline-flex items-center justify-center gap-1 min-h-11 rounded px-3 py-1.5 pointer-fine:min-h-0 pointer-fine:px-1.5 pointer-fine:py-0.5 text-xs font-semibold uppercase tracking-wider text-ink-muted hover:bg-surface-inset hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                    >
                      <span>{group.label}</span>
                      <span aria-hidden="true" className="text-[11px] leading-none">{isCollapsed ? "▸" : "▾"}</span>
                    </button>
                  ) : (
                    group.label
                  )}
                </th>
              </tr>
              {!isCollapsed && group.rows.map((row) => (
                <tr key={row.key} className={clsx(ROW_H, "transition-colors hover:bg-surface-inset/50")}>
                  <td className="sm:pl-2">
                    <div className="flex flex-col items-start justify-between gap-1 sm:flex-row sm:items-center">
                      <span data-value="offense" className="font-mono text-sm font-medium tabular-nums text-ink">{row.offenseValue}</span>
                      <RankBadge rank={row.offenseRank} cohort={row.offenseCohort} tied={row.offenseTied} />
                    </div>
                    {row.offenseN != null && <p className="pb-2 text-[11px] text-ink-muted">{sampleSizeText(row.offenseN, row.exposure ?? metricExposureLabel(row.key), row.offenseGames, row.offenseIncomplete)}</p>}
                  </td>
                  <td className="break-words px-1 text-center text-sm font-medium leading-tight text-ink">
                    <Label text={row.name} />
                  </td>
                  <td className="sm:pr-2">
                    <div className="flex flex-col items-end justify-between gap-1 sm:flex-row-reverse sm:items-center">
                      <span data-value="defense" className="font-mono text-sm font-medium tabular-nums text-ink">{row.defenseValue}</span>
                      <RankBadge rank={row.defenseRank} cohort={row.defenseCohort} tied={row.defenseTied} />
                    </div>
                    {row.defenseN != null && <p className="pb-2 text-right text-[11px] text-ink-muted">{sampleSizeText(row.defenseN, row.exposure ?? metricExposureLabel(row.key), row.defenseGames, row.defenseIncomplete)}</p>}
                  </td>
                </tr>
              ))}
            </tbody>
          );
        })}
      </table>
    </Card>
  );
}
