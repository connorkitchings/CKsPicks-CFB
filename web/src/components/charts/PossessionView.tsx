"use client";

import { useChartMetric } from "./useChartMetric";

import { useMemo } from "react";
import { describePossessionPoint, possessionConfig, possessionMetricText, possessionPopulation } from "@/lib/chart-config";
import { possessionPoints, type PossessionMetric, type PossessionRow } from "@/lib/charts";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import type { SharedChartProps } from "./ChartFrame";
import { ScatterView } from "./ScatterView";

const METRICS: readonly PossessionMetric[] = ["ppp", "epa_per_possession"];

/** Opponent-adjusted possession offense against defense allowed, with averages and corner labels. */
export function PossessionView({ shared, rows, initialMetric }: { shared: SharedChartProps; rows: PossessionRow[]; initialMetric: PossessionMetric }) {
  const [metric, setMetric] = useChartMetric<PossessionMetric>(initialMetric, METRICS);
  const { source } = shared;
  const options = METRICS.map((value) => ({ value, label: possessionMetricText(value, source).label, testId: `possession-metric-${value.replaceAll("_", "-")}` }));
  const scatter = useMemo(() => possessionPoints(shared.roster, rows, metric), [shared.roster, rows, metric]);
  return (
    <ScatterView
      shared={shared}
      kind="possession"
      side="offense"
      data={scatter}
      config={possessionConfig(metric, source)}
      population={possessionPopulation(metric, source)}
      describe={(point) => describePossessionPoint(point, scatter, metric, source)}
      exportMetric={possessionMetricText(metric, source).slug}
      controls={<SegmentedControl size="sm" label="Possession measurement" options={options} value={metric} onChange={setMetric} testId="possession-metric-switcher" />}
    />
  );
}
